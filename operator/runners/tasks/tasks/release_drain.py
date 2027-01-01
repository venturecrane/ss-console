"""A release that pauses a running task instead of waiting for it to end.

THE MARKER. The release tool writes the seat's quiesce file (``quiesce.py``)
with one more key, ``drain: {"<kind>": "<fingerprint>"}``: the fingerprint
that kind of work will have once the release lands. While the marker is live and its
entry for this task's kind of work equals this seat's own fingerprint for the kind of work
(``work_kind_fingerprint.own``), the running task is asked to pause: the daemon
drops the same ``.stop-request`` a Machine stop drops, the child checkpoints at
its next safe point and exits 76, and the task stays claimed. A kind of work pauses only
if it says it can (``DRAINS_FOR_RELEASE``): its checkpoints keep everything
paid for, and none sits between a document filed and its delivery recorded.

WHY THE FINGERPRINTS MUST MATCH. A paused task resumes on the released code and
skips the stages it finished. Equal fingerprints mean the kind of work runs a task the
same way before and after, so that is safe; any other answer (a different
fingerprint, a seat whose bundle has none) and the task runs on while the
release waits, as before.

NOTHING HERE IS A FAILURE. The pause writes no ledger row: the task stays
``running`` on the ledger and claimed on the seat, is not counted as a requeue,
and resumes when the marker goes (the daemon resumes nothing while quiesced,
``daemon._in_progress``) or at the next boot. Until then the task's
``daemon.json`` carries ``paused_for_release`` and the kind heartbeat lists it,
so the release tool counts the seat idle only for a target whose fingerprint
for that kind of work is the one the task paused under. The next attempt clears it
(``resume.start_run``).

THE TRIGGER IS NOT THE MACHINE STOP'S. ``child.run_child`` keeps the two
apart: a pause request starts no terminate timer, and a Machine stop arriving
after one is handled from its own moment, exactly as without a release. A drain
entry that goes away before the child took the request withdraws it, so a task
is never stopped later for a release that is gone.
"""

from __future__ import annotations

import logging
from typing import Any

from . import work_kind_fingerprint, quiesce, stop_request

logger = logging.getLogger("tasks.daemon")

FIELD = "paused_for_release"
#: The stage a pause notes on the ledger row of a kind of work with progress notes
#: (``_note_paused``): the hourly triage measures a running task from its last
#: move, so the pause moves it once and the resume's running record again.
PAUSED_STAGE = "paused_for_release"


def wanted(d: Any) -> str | None:
    """The fingerprint a live release names for this kind of work, when it equals this
    seat's own and the kind of work can pause; None (run on) otherwise."""
    if not getattr(d, "DRAINS_FOR_RELEASE", False):
        return None
    doc = quiesce.read(d)
    drain = doc.get("drain") if doc is not None else None
    fp = drain.get(d.WORK_KIND) if isinstance(drain, dict) else None
    if not isinstance(fp, str) or not fp:
        return None
    own = work_kind_fingerprint.own(d.WORK_KIND)
    return fp if own is not None and own == fp else None


def note(d: Any, task_id: str, fp: str) -> None:
    """The request is out: remember the fingerprint for when the child exits."""
    drains = getattr(d, "release_drains", None)
    if isinstance(drains, dict):
        drains[task_id] = fp


def forget(d: Any, task_id: str) -> None:
    """The release no longer waits: a stop the child takes now is not a pause."""
    drains = getattr(d, "release_drains", None)
    if isinstance(drains, dict):
        drains.pop(task_id, None)


def clear(d: Any, task_id: str) -> None:
    """The task's turn came with no release waiting (the tick saw no marker): not
    paused, even when this turn ends before a child starts (a deferral)."""
    if d._daemon_state(task_id).get(FIELD):
        d._write_state(task_id, **{FIELD: None})


def settle(d: Any, task_id: str, *, cut_short: bool, terminal: frozenset[str] | set[str]) -> None:
    """After the child: a task that stopped on our request, whose request still
    stands, and that is still claimed is paused for the release; any other
    ending forgets the request."""
    drains = getattr(d, "release_drains", None)
    fp = drains.pop(task_id, None) if isinstance(drains, dict) else None
    if fp is None or not cut_short or d._daemon_state(task_id).get("state") in terminal:
        return
    if not (d.task_dir(task_id) / stop_request.NAME).exists():
        return
    d._write_state(task_id, **{FIELD: {"work_kind": d.WORK_KIND, "fingerprint": fp, "at": d.clock()}})
    d._note_paused(task_id)
    logger.warning("%s task %s paused for a release; it resumes when the release ends", d.WORK_KIND, task_id)


def listed(d: Any, terminal: frozenset[str] | set[str]) -> list[dict[str, str]]:
    """Every task of this kind of work paused for a release, for the heartbeat."""
    try:
        dirs = sorted(d.tasks.iterdir()) if d.tasks.is_dir() else []
    except OSError as exc:  # the heartbeat must still go out
        logger.warning("%s: the paused tasks could not be listed: %s", d.WORK_KIND, exc)
        return []
    out = []
    for jd in dirs:
        try:
            st = d._daemon_state(jd.name)
        except (OSError, ValueError):
            continue  # being rewritten as we read; the next beat lists it
        p = st.get(FIELD)
        if isinstance(p, dict) and p.get("fingerprint") and st.get("state") not in terminal:
            out.append(
                {
                    "task_id": jd.name,
                    "work_kind": str(p.get("work_kind") or d.WORK_KIND),
                    "fingerprint": str(p["fingerprint"]),
                }
            )
    return out


__all__ = ["FIELD", "PAUSED_STAGE", "clear", "forget", "listed", "note", "settle", "wanted"]
