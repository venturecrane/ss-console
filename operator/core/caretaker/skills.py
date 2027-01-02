"""Root install of a skills release into ``/var/lib/smd-skills/<version>/``.

    pointer → manifest (sha-verified) → objects (sha + size verified, capped)
            → staged root-owned → capability check → VERSION → rename → repoint

INSTALLED LAYOUT::

    /var/lib/smd-skills/
      current -> <version>          (symlink; the commit point, swapped atomically)
      <version>/
        skills/<skill>/...          (0755 dirs, 0644 or 0755 files, root-owned)
        manifest.json               (the verified manifest bytes)
        retired.txt                 (manifest.retired, one name per line)
        REFUSED.json                (skills held at their previous version, and why)
        VERSION                     (written last inside the version dir)

FAIL-STATIC. A pointer, manifest, or object that does not verify installs
NOTHING: the staging dir is removed and ``current`` still names what it named.
A seat keeps the skills it had; a bad publish costs it the update, never its
skills.

THE CAPABILITY GATE. Each skill may declare what it needs from the image
(``needs``). A skill whose needs this image cannot meet is not installed at the
new version: its previous files are carried into the new version dir instead
(from ``current``, else from the image's baked ``/app/skills``) and it is named
in ``REFUSED.json``. The rest of the release goes ahead, so one skill written
ahead of the image never holds back every other skill.

WHY ROOT. The install tree must not be writable by the hermes uid, for the same
reason ``spec_applier``'s is not: a skill body is read into the agent's prompt,
and an agent-writable copy of it would be a self-authored injection channel
that survives restarts. The copy onto the agent's volume is a separate step,
run as hermes (:mod:`skills_applier.sync`).
"""

from __future__ import annotations

import enum
import json
import logging
import os
import secrets
import shutil
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from core.caretaker.disk import (
    CURRENT,
    DIR_MODE,
    MODE_FILE,
    VERSION_FILE,
    copy_tree,
    current_version,
    harden,
    mkdirs,
    put_in_place,
    read_nofollow,
    remove,
    write_new,
)
from core.caretaker.fetch import (
    MAX_POINTER_BYTES,
    Fault,
    Missing,
    Refused,
    get,
    get_manifest,
    problem,
)
from core.caretaker.skills_manifest import (
    MAX_MANIFEST_BYTES,
    Manifest,
    Needs,
    object_key,
    parse_manifest,
    parse_skills_pointer,
    pointer_key,
)
from core.recorder.ids import iso_utc

logger = logging.getLogger("skills_applier")

DEFAULT_ROOT = "/var/lib/smd-skills"
DEFAULT_IMAGE_SKILLS = "/app/skills"
DEFAULT_CAPABILITIES = "/app/image-capabilities.json"

SKILLS_SUBDIR = "skills"
MANIFEST_FILE = "manifest.json"
RETIRED_FILE = "retired.txt"
REFUSED_FILE = "REFUSED.json"


class Outcome(str, enum.Enum):
    APPLIED = "applied"
    REJECTED = "rejected"
    UNCHANGED = "unchanged"


@dataclass(frozen=True)
class SkillsApplyResult:
    outcome: Outcome
    version: str | None = None
    previous: str | None = None
    reasons: tuple[str, ...] = ()
    refused: dict[str, Any] = field(default_factory=dict)
    unchecked: tuple[str, ...] = ()
    retired: tuple[str, ...] = ()
    path: Path | None = None


# ---------------------------------------------------------------------------
# Capability gate
# ---------------------------------------------------------------------------


def load_capabilities(path: str | Path) -> dict[str, set[str]] | None:
    """The image capability file, or None when this image ships none.

    ``action_classes`` may be a list or a map (class -> anything); membership is
    by name either way.
    """
    data = read_nofollow(Path(path), 8 * 1024 * 1024)
    if data is None:
        return None
    try:
        doc = json.loads(data.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError):
        logger.warning("skills_applier: %s is not valid JSON; treating as absent", path)
        return None
    if not isinstance(doc, dict):
        return None
    caps: dict[str, set[str]] = {}
    for kind in ("tools", "verbs", "action_classes"):
        raw = doc.get(kind)
        if isinstance(raw, dict):
            caps[kind] = {str(k) for k in raw}
        elif isinstance(raw, list):
            caps[kind] = {str(v) for v in raw}
        else:
            caps[kind] = set()
    return caps


def check_needs(
    needs: Needs,
    capabilities: dict[str, set[str]] | None,
    path_exists: Callable[[str], bool] = os.path.exists,
) -> tuple[dict[str, list[str]], list[str]]:
    """``(missing, unchecked)``: what this image lacks, and what it cannot judge.

    Paths are always checked against the running image. Without a capability
    file the other three kinds cannot be judged; they are recorded as
    unchecked rather than assumed present or absent.
    """
    missing: dict[str, list[str]] = {}
    gone = [p for p in needs.paths if not path_exists(p)]
    if gone:
        missing["paths"] = gone
    unchecked: list[str] = []
    for kind in ("tools", "verbs", "action_classes"):
        wanted = getattr(needs, kind)
        if not wanted:
            continue
        if capabilities is None:
            unchecked.extend(f"{kind}:{name}" for name in wanted)
            continue
        lacking = [name for name in wanted if name not in capabilities.get(kind, set())]
        if lacking:
            missing[kind] = lacking
    return missing, unchecked


# ---------------------------------------------------------------------------
# Staging
# ---------------------------------------------------------------------------


def _local_body(candidates: list[Path], rel: str, sha: str, size: int) -> bytes | None:
    """A body already on this box with the right digest (skips the download)."""
    for base in candidates:
        data = read_nofollow(base / rel, size)
        if data is not None and problem(data, sha256_hex=sha, size=size) is None:
            return data
    return None


def _download_all(
    s3_client: Any,
    bucket: str,
    manifest: Manifest,
    skills_dir: Path,
    candidates: list[Path],
) -> list[str]:
    """Lay down every file; return integrity failures (non-empty = refuse all)."""
    failures: list[str] = []
    fetched: dict[str, bytes] = {}
    for rel, entry in sorted(manifest.files.items()):
        data = fetched.get(entry.sha256) or _local_body(candidates, rel, entry.sha256, entry.size)
        if data is None:
            try:
                data = get(s3_client, bucket, object_key(entry.sha256), cap=entry.size)
            except Missing:
                failures.append(f"{rel}: object {entry.sha256} is missing")
                continue
            except Refused:
                failures.append(f"{rel}: object is larger than its declared {entry.size} bytes")
                continue
        wrong = problem(data, sha256_hex=entry.sha256, size=entry.size)
        if wrong == "size":
            failures.append(f"{rel}: {len(data)} bytes, manifest says {entry.size}")
            continue
        if wrong:
            failures.append(f"{rel}: content does not match its sha256")
            continue
        fetched[entry.sha256] = data
        parent, _, name = rel.rpartition("/")
        write_new(mkdirs(skills_dir, parent) / name, data, entry.mode)
    return failures


def _hold_back(
    manifest: Manifest,
    skills_dir: Path,
    previous_dirs: list[Path],
    capabilities: dict[str, set[str]] | None,
    path_exists: Callable[[str], bool],
) -> tuple[dict[str, Any], list[str]]:
    """Apply the capability gate; replace each refused skill with its previous copy."""
    refused: dict[str, Any] = {}
    unchecked_all: list[str] = []
    for skill, needs in sorted(manifest.needs.items()):
        missing, unchecked = check_needs(needs, capabilities, path_exists)
        unchecked_all.extend(f"{skill}:{item}" for item in unchecked)
        if not missing:
            continue
        shutil.rmtree(skills_dir / skill)
        kept_from = None
        for base in previous_dirs:
            if os.path.lexists(base / skill):
                copy_tree(base / skill, skills_dir / skill)
                kept_from = str(base)
                break
        refused[skill] = {"missing": missing, "kept_previous_from": kept_from}
        logger.warning(
            "skills_applier: %s needs what this image lacks (%s); kept %s",
            skill,
            missing,
            kept_from or "no previous copy",
        )
    return refused, unchecked_all


def stage(
    *,
    s3_client: Any,
    bucket: str,
    slug: str,
    root: str | Path = DEFAULT_ROOT,
    image_skills: str | Path = DEFAULT_IMAGE_SKILLS,
    capabilities_path: str | Path = DEFAULT_CAPABILITIES,
    path_exists: Callable[[str], bool] = os.path.exists,
) -> SkillsApplyResult:
    """Verify and install the pointed-at release into ``root/<version>``.

    Does NOT repoint ``current`` — call :func:`commit` for that, after the
    volume copy has succeeded. Returns UNCHANGED when ``current`` already names
    the pointed-at version, REJECTED (nothing installed) when anything fails to
    verify, APPLIED with ``path`` set when the version dir is complete.
    """
    root = Path(root)
    current = current_version(root)
    try:
        pointer = parse_skills_pointer(get(s3_client, bucket, pointer_key(slug), cap=MAX_POINTER_BYTES))
    except Refused as exc:
        return _rejected(None, current, list(exc.reasons))
    if current == pointer.version:
        return SkillsApplyResult(Outcome.UNCHANGED, version=current, previous=current)
    try:
        raw = get_manifest(s3_client, bucket, pointer, cap=MAX_MANIFEST_BYTES)
        manifest = parse_manifest(raw, expected_version=pointer.version)
    except Missing:
        return _rejected(pointer.version, current, [f"manifest {pointer.manifest_key} is missing"])
    except Refused as exc:
        return _rejected(pointer.version, current, list(exc.reasons))

    root.mkdir(parents=True, exist_ok=True)
    harden(root, DIR_MODE)
    staging = root / f".staging-{pointer.version}-{secrets.token_hex(4)}"
    final = root / pointer.version
    current_skills = root / CURRENT / SKILLS_SUBDIR
    candidates = [final / SKILLS_SUBDIR, current_skills, Path(image_skills)]
    try:
        os.mkdir(staging, DIR_MODE)
        harden(staging, DIR_MODE)
        skills_dir = mkdirs(staging, SKILLS_SUBDIR)
        failures = _download_all(s3_client, bucket, manifest, skills_dir, candidates)
        if failures:
            remove(staging)
            return _rejected(pointer.version, current, failures)
        refused, unchecked = _hold_back(
            manifest,
            skills_dir,
            [current_skills, Path(image_skills)],
            load_capabilities(capabilities_path),
            path_exists,
        )
        write_new(staging / MANIFEST_FILE, raw, MODE_FILE)
        write_new(
            staging / RETIRED_FILE,
            "".join(f"{name}\n" for name in manifest.retired).encode(),
            MODE_FILE,
        )
        report = {
            "version": pointer.version,
            "installed_at": iso_utc(),
            "refused": refused,
            "unchecked": unchecked,
        }
        write_new(
            staging / REFUSED_FILE,
            json.dumps(report, indent=2, sort_keys=True).encode() + b"\n",
            MODE_FILE,
        )
        # VERSION last: a version dir without it is incomplete by definition.
        write_new(staging / VERSION_FILE, f"{pointer.version}\n".encode(), MODE_FILE)
        put_in_place(root, staging, pointer.version)
    except (OSError, Fault) as exc:
        try:
            remove(staging)
        except OSError:
            logger.warning("skills_applier: could not remove staging dir %s", staging)
        raise Fault(f"installing {pointer.version} failed: {exc}") from exc
    return SkillsApplyResult(
        Outcome.APPLIED,
        version=pointer.version,
        previous=current,
        refused=refused,
        unchecked=tuple(unchecked),
        retired=manifest.retired,
        path=final,
    )


def _rejected(version: str | None, previous: str | None, reasons: list[str]) -> SkillsApplyResult:
    return SkillsApplyResult(Outcome.REJECTED, version=version, previous=previous, reasons=tuple(reasons))


# ---------------------------------------------------------------------------
# Audit
# ---------------------------------------------------------------------------


def emit_skills_write(*, audit_client: Any, slug: str, result: SkillsApplyResult) -> bool:
    """One CONFIG_WRITE row per committed skills release, best-effort.

    CONFIG_WRITE (not a new type) because it is already in both repos' accepted
    vocabularies; ``skills_apply`` in the metadata tells the two apart.
    """
    from core.recorder.contract import agent_event_params
    from core.recorder.table import INSERT_SQL

    metadata = {
        "skills_apply": True,
        "customer": slug,
        "version": result.version,
        "previous": result.previous,
        "refused": sorted(result.refused)[:64],
        "retired": list(result.retired[:64]),
    }
    params = agent_event_params(action_type="CONFIG_WRITE", metadata=metadata)
    # The root skills applier, not the agent (agent_event_params' default).
    params[3] = "skills-applier"
    params[4] = "operator"
    try:
        # Root poller: the generic append admits only the gateway (see
        # core/caretaker/settings.py _emit_config_write).
        write = getattr(audit_client, "execute_config_write", None) or audit_client.execute
        write(INSERT_SQL, *params)
        return True
    except Exception as exc:  # noqa: BLE001 — audit never undoes an install
        logger.warning("skills_applier: CONFIG_WRITE audit emission failed (%s)", exc)
        return False
