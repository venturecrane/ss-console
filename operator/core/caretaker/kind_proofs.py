"""The seat's authored kind proofs, adopted live from the vault (2026-12-09).

WHAT IT IS FOR. ``kind-proofs.yaml`` says which kinds of task this seat's own
route runs and which it hands to the firm's workspace (a ``revoked`` entry with
``taken_by: workrunner``). The kind proof gate (``tasks/work_kind_proof.py``) reads
it from the seat's tasks tree on every claim. Until this module the file reached a
seat only when someone ran the provisioner AND the seat booted, so a merged
revocation could sit in git while the seat kept running that kind on its old
route (PR #4475, six revocations, 2026-12-09). Now it travels the way
``customer.yaml`` does: the merge-time publisher
(``scripts/ci-publish-customer-configs.sh``) validates it with ``python -m
tasks.work_kind_proof`` and writes ``vaults/<slug>/kind-proofs.yaml``, the signed
seat spec names its sha256, and this step, run on every tick of the root
config applier's poll loop (``core.caretaker.settings_loop.PollLoop``), adopts a
changed object within a poll interval.

WHAT IT WRITES. ``kind-proofs.yaml`` in the tasks tree only, root-owned 0644 by
an atomic rename in the same directory, so the gate never reads a half-written
file and no other uid can write it (an agent that could would prove its own
kinds of work). It never touches ``kind-proofs.runtime.json``: those events are the
seat's own record (``jobs lane-proof accept|revoke``) and survive by design.

FAIL-STATIC. A missing object, an R2 fault, or bytes the gate could not read
(``shared.work_kind_proofs.authored_problems``) leave the installed copy exactly as
it was. A kind of work is un-proven by a revocation, never by a deleted or torn file.
A refused object (unreadable, or over ``MAX_BYTES``) is not retried until its
ETag changes; a fault is retried next tick.

``python -m config_applier.work_kind_proofs --once`` is the boot fetch
(``operator/templates/entrypoint-work-kind-proofs.sh``): one step, always exit 0.
"""

from __future__ import annotations

import enum
import logging
import sys
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from core.caretaker import loop as root
from core.caretaker.disk import chown_root, replace_file
from core.caretaker.fetch import Fault, Missing, Refused, get, head_etag
from shared import work_kind_proofs

WHO = "config_applier.work_kind_proofs"
logger = logging.getLogger(WHO)

#: A kind proofs file is a short list of keys, dates and evidence ids. The
#: publisher refuses a file over the same cap (LANE_PROOFS_MAX_BYTES in
#: scripts/lib/kind-proofs-publish.sh), so the vault never holds one the seat
#: would refuse.
MAX_BYTES = 256 * 1024


class Outcome(enum.Enum):
    APPLIED = "applied"
    UNCHANGED = "unchanged"
    REJECTED = "rejected"
    ABSENT = "absent"
    RETRY = "retry"


def object_key(slug: str) -> str:
    """``vaults/<slug>/kind-proofs.yaml``, the key the publisher writes."""
    if not isinstance(slug, str) or not slug.strip():
        raise ValueError("lane_proofs.object_key: customer slug is required")
    return f"vaults/{slug.strip()}/{work_kind_proofs.AUTHORED_NAME}"


def target_path(directory: str | None = None) -> Path:
    """Where the gate reads the authored file (``shared.work_kind_proofs.proofs_dir``):
    the tasks run dir, a bind mount of the tasks tree, so writing here is
    writing the seat's tasks tree."""
    return work_kind_proofs.proofs_dir(directory) / work_kind_proofs.AUTHORED_NAME


@dataclass
class WorkKindProofsAdopter:
    """One step per poll tick: HEAD the vault object, adopt it when its ETag moved."""

    s3_client: Any
    bucket: str
    slug: str
    target: Path
    chown: Callable[[Path], None] = field(default=chown_root)
    _etag: str | None = None

    def _head(self) -> tuple[Outcome | None, str | None]:
        try:
            etag = head_etag(self.s3_client, self.bucket, object_key(self.slug))
        except Missing:
            if self._etag != "absent":
                logger.info(
                    "lane_proofs: no %s in the vault; keeping the installed copy",
                    object_key(self.slug),
                )
                self._etag = "absent"
            return Outcome.ABSENT, None
        except Fault as exc:
            logger.warning("lane_proofs: HEAD failed (%s); keeping the installed copy", exc)
            return Outcome.RETRY, None
        return None, etag

    def step(self) -> Outcome:
        """Adopt a changed object; every other path leaves the installed copy alone."""
        early, etag = self._head()
        if early is not None:
            return early
        if etag is not None and etag == self._etag:
            return Outcome.UNCHANGED
        if not self.target.parent.is_dir():
            logger.warning("lane_proofs: %s does not exist yet; retrying", self.target.parent)
            return Outcome.RETRY
        try:
            data = get(self.s3_client, self.bucket, object_key(self.slug), cap=MAX_BYTES)
        except Missing:
            return Outcome.ABSENT
        except Refused as exc:
            # Over MAX_BYTES: these bytes are refused like an unreadable body,
            # once per ETag, not fetched again every tick.
            logger.error(
                "lane_proofs: refused %s (%s); keeping the installed copy",
                object_key(self.slug),
                exc,
            )
            self._etag = etag
            return Outcome.REJECTED
        except Fault as exc:
            logger.warning("lane_proofs: fetch failed (%s); keeping the installed copy", exc)
            return Outcome.RETRY
        return self._adopt(data, etag)

    def _adopt(self, data: bytes, etag: str | None) -> Outcome:
        problems = work_kind_proofs.authored_problems(data)
        if problems:
            logger.error(
                "lane_proofs: refused %s (%s); keeping the installed copy",
                object_key(self.slug),
                "; ".join(problems),
            )
            self._etag = etag
            return Outcome.REJECTED
        try:
            current = self.target.read_bytes() if self.target.is_file() else None
        except OSError:
            current = None
        if current == data:
            self._etag = etag
            return Outcome.UNCHANGED
        try:
            replace_file(self.target, data, mode=0o644, own=self.chown)
        except OSError as exc:
            logger.error("lane_proofs: cannot write %s (%s); retrying", self.target, exc)
            return Outcome.RETRY
        self._etag = etag
        logger.info("lane_proofs: adopted %s (etag %s)", object_key(self.slug), etag)
        return Outcome.APPLIED


def build_adopter(s3_client: Any, bucket: str, slug: str) -> WorkKindProofsAdopter:
    """The adopter the poll loop and the boot fetch run, wired from env."""
    return WorkKindProofsAdopter(s3_client=s3_client, bucket=bucket, slug=slug, target=target_path())


def main(argv: list[str] | None = None) -> int:
    """``--once``: the boot fetch. Always 0: a boot never fails on it (fail-static)."""
    logging.basicConfig(level="INFO", format=root.LOG_FORMAT)
    try:
        slug, bucket = root.slug_and_bucket(WHO)
        outcome = build_adopter(root.vault_client(WHO), bucket, slug).step()
    except (Exception, SystemExit):
        logger.exception("lane_proofs: boot fetch failed; keeping the installed copy")
        return 0
    logger.info("lane_proofs: boot fetch %s", outcome.value)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
