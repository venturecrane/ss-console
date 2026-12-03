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
"""

from __future__ import annotations

import json
import secrets
import time
from pathlib import Path
from typing import Any, Callable

ASK = "redo-newer.ask"
ANSWER = "redo-newer.answer"
#: How long the child waits for the lane's answer: the lane answers within a
#: second while the child runs (``child.POLL_SECONDS``).
WAIT_SECONDS = 120.0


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
        (p.parent / ANSWER).write_text(json.dumps({"nonce": nonce, "newer": read(p.parent.name)}), encoding="utf-8")
        n += 1
    return n


__all__ = ["ANSWER", "ASK", "WAIT_SECONDS", "answer", "ask"]
