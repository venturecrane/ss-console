"""Whether the firm has had a newer chronology, read live just before a redo files. $0.

WHY (2026-12-02, review of the redo). The lane read the broker's
``redo_newer`` once, at run start. A firm update delivered while the redo ran
passed render, the redo filed, superseded the old row, left the update live,
and replied "redone". The read that decides whether the redo may file must be
made immediately before it files.

The job's child runs as the ``jobs`` user, which the broker does not answer
(``medchron_job_status`` is the gateway's, root's and the agent's). So the
child ASKS and the lane, root, ANSWERS with a fresh broker read made after
the ask:

* ``ask`` (the child, the upload stage): writes ``redo-newer.ask`` in the job
  dir with a fresh nonce and waits for ``redo-newer.answer`` carrying the same
  nonce. No answer in time is ``unknown``, never "none newer".
* ``answer`` (the lane, every poll, ``MedchronLane.poll_requests``): for each
  job dir with an unanswered ask, reads the broker now and writes the answer.

The lane checks again before it records the delivery (``MedchronLane._report``).
A read that names a newer job holds the redo. A read that FAILED holds nothing
(2026-12-03, the bug review): the ending is left unrecorded, with no wake, and
parked so the job never runs again (``defer``); every later poll reads again
(``retry``) and records the ending then, held or delivered. Past
``unrecorded.MAX_SECONDS`` SMD is paged once, and the reads go on.
"""

from __future__ import annotations

import json
import secrets
import time
from pathlib import Path
from typing import Any, Callable

from ..child_file import write_for_child

ASK = "redo-newer.ask"
ANSWER = "redo-newer.answer"
#: How long the child waits for the lane's answer: the lane answers within a
#: second while the child runs (``child.POLL_SECONDS``).
WAIT_SECONDS = 120.0
#: The job's daemon-state key for a redo ending whose newer-delivery read failed.
UNCONFIRMED = "redo_unconfirmed"
#: How much of the child's output is kept to report the ending again.
OUT_KEEP = 65536


def _read(path: Path) -> dict[str, Any]:
    try:
        got = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return got if isinstance(got, dict) else {}


def ask(
    job_dir: Path,
    *,
    wait: float = WAIT_SECONDS,
    clock: Callable[[], float] = time.monotonic,
    sleep: Callable[[float], None] = time.sleep,
) -> str:
    """``none``, the newer delivered job's id, or ``unknown`` (no answer in
    time, or the lane could not read the broker)."""
    nonce = secrets.token_hex(8)
    (job_dir / ANSWER).unlink(missing_ok=True)
    (job_dir / ASK).write_text(json.dumps({"nonce": nonce}), encoding="utf-8")
    end = clock() + wait
    try:
        while clock() < end:
            got = _read(job_dir / ANSWER)
            if got.get("nonce") == nonce:
                newer = str(got.get("newer") or "")
                return newer if newer else "unknown"
            sleep(1.0)
        return "unknown"
    finally:
        (job_dir / ASK).unlink(missing_ok=True)
        (job_dir / ANSWER).unlink(missing_ok=True)


def answer(jobs: Path, read: Callable[[str], str]) -> int:
    """Answer every unanswered ask under ``jobs`` with ``read(job_id)`` made
    now. Returns how many were answered."""
    n = 0
    for p in sorted(Path(jobs).glob(f"*/{ASK}")) if Path(jobs).is_dir() else []:
        nonce = _read(p).get("nonce")
        if not nonce or _read(p.parent / ANSWER).get("nonce") == nonce:
            continue
        # Root writes it; the jobs-uid child reads it (``child_file``).
        write_for_child(p.parent / ANSWER, json.dumps({"nonce": nonce, "newer": read(p.parent.name)}))
        n += 1
    return n


def defer(d: Any, job_id: str, code: int, out: str) -> str:
    """The lane could not read whether a newer chronology was delivered: the
    redo's ending is not recorded and no wake is written. The job is parked
    (a runner hold, which never runs again by itself) with what ``retry``
    needs to report it again. Returns ``waiting``."""
    from ..proof import watch as proof_watch
    from . import unrecorded

    kept = d._daemon_state(job_id).get(UNCONFIRMED)
    kept = kept if isinstance(kept, dict) else {}
    first = float(kept["first_at"]) if isinstance(kept.get("first_at"), (int, float)) else float(d.clock())
    paged = bool(kept.get("paged"))
    if not paged and d.clock() - first >= unrecorded.MAX_SECONDS:
        detail = (
            "a redo filed, and whether the firm has had a newer chronology since could not be read for "
            f"{int((d.clock() - first) // 60)} min; its ending is not recorded and the firm is told nothing; "
            "the read goes on every minute"
        )
        paged = bool(proof_watch.alert(d, job_id, unrecorded.CODE, detail, unit=f"redo_newer:{job_id}"))
    d._write_state(
        job_id,
        state="held",
        held_paused=False,
        **{UNCONFIRMED: {"code": int(code), "out": out[-OUT_KEEP:], "first_at": first, "paged": paged}},
    )
    return "waiting"


def retry(d: Any) -> int:
    """Report again every parked redo ending (``defer``); the lane's
    ``_report`` reads the newer delivery afresh. Returns how many it tried."""
    n = 0
    for jd in sorted(d.jobs.iterdir()) if d.jobs.is_dir() else []:
        kept = d._daemon_state(jd.name).get(UNCONFIRMED)
        if isinstance(kept, dict):
            d._report(jd.name, int(kept.get("code") or 0), str(kept.get("out") or ""))
            n += 1
    return n


def confirmed(d: Any, job_id: str) -> None:
    """The ending is decided: drop a parked one's marker."""
    if d._daemon_state(job_id).get(UNCONFIRMED) is not None:
        d._write_state(job_id, **{UNCONFIRMED: None})


__all__ = ["ANSWER", "ASK", "OUT_KEEP", "UNCONFIRMED", "WAIT_SECONDS", "answer", "ask", "confirmed", "defer", "retry"]
