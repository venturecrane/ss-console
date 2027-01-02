"""Root skills-applier entry point (ss seat fleet scaling).

Launched by the Machine entrypoint as ROOT, the only principal that may write
``/var/lib/smd-skills``. Two modes:

* ``python -m skills_applier --once`` — the BOOT fetch, before the privilege
  drop. Installs and commits the pointed-at release with no volume copy;
  bootstrap.sh then runs ``python -m skills_applier.sync`` from ``current`` as
  hermes. Always exits 0: an un-adoptable release must not brick a boot, and
  the seat comes up on the skills it already had.
* ``python -m skills_applier`` — the poll loop (every ``SMD_SKILLS_POLL_SECONDS``,
  default 15). Per tick: HEAD the seat's own pointer; on a changed ETag stage
  the release, copy it onto the volume as hermes, and only then commit
  ``current``. Committing after the copy keeps ``current/VERSION`` (what the
  heartbeat reports as ``skills_version``) honest about what the agent can
  actually read: a copy that fails leaves ``current`` where it was, so a
  rollout's read-back sees the old version and rolls back. The ETag is cached
  only once a tick has finished with it, so a fault retries next tick.

SIGTERM / SIGINT exit 130, never 0, so the entrypoint's respawn loop can tell
"the Machine is stopping" from "the applier crashed".
"""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from core.caretaker import loop as root
from core.caretaker.disk import commit, prune
from core.caretaker.fetch import Fault, Missing, head_etag
from core.caretaker.skills import (
    DEFAULT_CAPABILITIES,
    DEFAULT_IMAGE_SKILLS,
    DEFAULT_ROOT,
    RETIRED_FILE,
    SKILLS_SUBDIR,
    Outcome,
    SkillsApplyResult,
    emit_skills_write,
    stage,
)
from core.caretaker.skills_manifest import pointer_key
from shared import seat_layout

WHO = "skills_applier"
logger = root.logger_for(WHO, __name__)

_DEFAULT_POLL_SECONDS = 15.0
_DEFAULT_HERMES_HOME = "/opt/data"
_DEFAULT_CUSTOMER_YAML = seat_layout.CUSTOMER_YAML
_IMAGE_RETIRED = "/app/retired-skills.txt"
_SYNC_TIMEOUT_SECONDS = 600
#: The only env the hermes-uid sync child sees. Never the R2 credentials.
_SYNC_ENV_KEYS = ("PATH", "LANG", "LC_ALL", "TZ", "HERMES_HOME", "SMD_SPEC_DIR")

SyncRunner = Callable[[list[str]], int]


def sync_args(*, version_dir: Path, hermes_home: str, customer_yaml: str) -> list[str]:
    """The ``skills_volume`` argv for one staged release."""
    args = [
        "--source",
        str(version_dir / SKILLS_SUBDIR),
        "--dest",
        str(Path(hermes_home) / "skills"),
        "--retired-file",
        str(version_dir / RETIRED_FILE),
    ]
    if os.path.exists(_IMAGE_RETIRED):
        args += ["--retired-file", _IMAGE_RETIRED]
    args += ["--enabled-skills-from", customer_yaml, "--refresh-profiles", hermes_home]
    return args


def run_sync_as_hermes(args: list[str]) -> int:
    """Run the sync as the hermes uid with a scrubbed env; returns its exit code."""
    user = os.environ.get("SMD_SKILLS_SYNC_USER") or "hermes"
    setpriv = shutil.which("setpriv") or "/usr/bin/setpriv"
    cmd = [
        setpriv,
        f"--reuid={user}",
        f"--regid={user}",
        "--init-groups",
        "--",
        sys.executable,
        "-m",
        "skills_applier.sync",
        *args,
    ]
    env = {k: os.environ[k] for k in _SYNC_ENV_KEYS if os.environ.get(k)}
    env["PYTHONDONTWRITEBYTECODE"] = "1"
    try:
        return subprocess.run(  # noqa: S603 — fixed argv, no shell
            # nosemgrep: python.lang.security.audit.dangerous-subprocess-use-tainted-env-args.dangerous-subprocess-use-tainted-env-args - fixed argv and no shell; the one env-derived token, SMD_SKILLS_SYNC_USER, is set by the root entrypoint in the image, never by a client or the model
            cmd,
            env=env,
            cwd="/",
            timeout=_SYNC_TIMEOUT_SECONDS,
            check=False,
        ).returncode
    except (OSError, subprocess.TimeoutExpired) as exc:
        logger.error("skills_applier: sync child failed to run: %s", exc)
        return 1


@dataclass
class SkillsPollLoop:
    s3_client: Any
    bucket: str
    slug: str
    root: Path
    hermes_home: str
    customer_yaml: str
    image_skills: Path
    capabilities_path: Path
    sync_runner: SyncRunner
    audit_client: Any = None
    poll_seconds: float = _DEFAULT_POLL_SECONDS
    _last_etag: str | None = None
    _logged_missing: bool = False

    def _head_etag(self) -> str | None:
        try:
            etag = head_etag(self.s3_client, self.bucket, pointer_key(self.slug))
        except Fault as exc:  # absent or unreachable: skip this tick
            if not self._logged_missing:
                self._logged_missing = True
                logger.info("skills_applier: no readable skills pointer (%s)", exc)
            return None
        self._logged_missing = False
        return etag

    def _stage(self) -> SkillsApplyResult:
        return stage(
            s3_client=self.s3_client,
            bucket=self.bucket,
            slug=self.slug,
            root=self.root,
            image_skills=self.image_skills,
            capabilities_path=self.capabilities_path,
        )

    def run_once(self) -> Outcome | None:
        etag = self._head_etag()
        if etag is None or etag == self._last_etag:
            return None
        try:
            result = self._stage()
        except Missing:
            return None
        except Fault as exc:
            logger.error("skills_applier: stage failed (%s); retrying next tick", exc)
            return None
        if result.outcome is Outcome.REJECTED:
            logger.warning(
                "skills_applier: release %s REJECTED (%s); keeping %s",
                result.version,
                "; ".join(result.reasons),
                result.previous,
            )
        elif result.outcome is Outcome.APPLIED:
            if not self._finish(result):
                return None
        self._last_etag = etag
        return result.outcome

    def _finish(self, result: SkillsApplyResult) -> bool:
        """Copy onto the volume as hermes, then commit. False = retry next tick."""
        assert result.path is not None and result.version is not None
        args = sync_args(
            version_dir=result.path,
            hermes_home=self.hermes_home,
            customer_yaml=self.customer_yaml,
        )
        code = self.sync_runner(args)
        if code != 0:
            logger.error(
                "skills_applier: volume sync for %s exited %s; current stays %s",
                result.version,
                code,
                result.previous,
            )
            return False
        try:
            commit(self.root, result.version)
        except (OSError, Fault) as exc:
            logger.error("skills_applier: commit of %s failed: %s", result.version, exc)
            return False
        prune(self.root, {result.version, result.previous or result.version})
        logger.info(
            "skills_applier: APPLIED %s (previous %s, refused %s, retired %s)",
            result.version,
            result.previous,
            sorted(result.refused),
            list(result.retired),
        )
        if self.audit_client is not None:
            emit_skills_write(audit_client=self.audit_client, slug=self.slug, result=result)
        return True

    def run_forever(self, stop: Callable[[], bool]) -> None:
        logger.info(
            "skills_applier: poll loop started (slug=%s root=%s interval=%ss)",
            self.slug,
            self.root,
            self.poll_seconds,
        )
        root.run_forever(self.run_once, seconds=self.poll_seconds, stop=stop, log=logger, who=WHO)


def run_boot_once(loop: SkillsPollLoop) -> int:
    """Stage and commit with no volume copy (bootstrap copies from current)."""
    try:
        result = loop._stage()
    except Missing:
        logger.info("skills_applier: no skills pointer for %s; image skills stand", loop.slug)
        return 0
    except Fault as exc:
        logger.error("skills_applier: boot fetch failed (%s); keeping current", exc)
        return 0
    if result.outcome is Outcome.APPLIED and result.version:
        try:
            commit(loop.root, result.version)
            prune(loop.root, {result.version, result.previous or result.version})
        except (OSError, Fault) as exc:
            logger.error("skills_applier: boot commit failed (%s); keeping current", exc)
            return 0
    logger.info(
        "skills_applier: boot fetch %s (version %s%s)",
        result.outcome.value,
        result.version,
        f"; {'; '.join(result.reasons)}" if result.reasons else "",
    )
    return 0


def build_loop(*, with_audit: bool) -> SkillsPollLoop:
    slug, bucket = root.slug_and_bucket(WHO)
    return SkillsPollLoop(
        s3_client=root.vault_client(WHO),
        bucket=bucket,
        slug=slug,
        root=Path(os.environ.get("SMD_SKILLS_ROOT") or DEFAULT_ROOT),
        hermes_home=os.environ.get("HERMES_HOME") or _DEFAULT_HERMES_HOME,
        customer_yaml=os.environ.get("SMD_CUSTOMER_YAML_PATH") or _DEFAULT_CUSTOMER_YAML,
        image_skills=Path(DEFAULT_IMAGE_SKILLS),
        capabilities_path=Path(DEFAULT_CAPABILITIES),
        sync_runner=run_sync_as_hermes,
        audit_client=root.recorder_client(slug) if with_audit else None,
        poll_seconds=root.poll_seconds("SMD_SKILLS_POLL_SECONDS", _DEFAULT_POLL_SECONDS),
    )


def main(argv: list[str] | None = None, *, loop_factory=build_loop) -> int:
    once = root.wants_once(argv, who=WHO)
    return root.serve(
        lambda: loop_factory(with_audit=not once),
        who=WHO,
        level_var="SMD_SKILLS_LOG_LEVEL",
        log=logger,
        once=run_boot_once if once else None,
        # A boot goes on without the vault: the skills in the image stand.
        once_not_started=0,
    )


if __name__ == "__main__":
    sys.exit(main())
