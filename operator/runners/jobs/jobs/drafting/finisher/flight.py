"""The finisher's lock, and the test of whether the lane holds a job.

THE LOCK (``guard``). The finisher's hand-back (``handback.py``) writes the
revise lane's artifacts, its stage marks and its resume marker for a job the
lane has ended. Every path that could start the lane on the job takes this
same lock around its own check and write: ``resume.take_requests`` around its
re-queue, ``Daemon.claim_next`` around its claim, ``hand_delivery`` around its
look for a waiting resume marker, ``handback.apply`` and ``handback.kept``
around their writes. So a hand-back never writes into a job the lane has just
taken, and the lane never takes a job half handed back.

The lock is an exclusive ``flock`` on the lane's queue directory, opened read
only for the section: ``hand_delivery`` runs in a process of its own, which a
thread lock never excluded, and an ``flock`` on two descriptors excludes two
threads of one process as well. It creates no file, so a lane with no finisher
job is unchanged on disk; a lane with no queue directory yet has nothing to
race and takes none. Not re-entrant: no holder takes it again. The guard
yields nothing (2026-12-01: the finisher files nothing; the lane files, by its
own stages). The only blocking calls a holder makes are broker reads and
records (``handback.apply`` and ``kept``): each is bounded by the broker
client's own socket timeout (``BrokerClient``, 5 s per connect, send and
receive), so a slow broker holds the lock that long, never forever.

THE LANE HOLDS A JOB (``lane_holds``) when its daemon state is not an ended
one (``claim_next`` writes ``submitted``, a run ``running``), or the envelope
in its job dir is newer than the job's end (a resume's re-queued envelope,
claimed). A job the lane holds is never handed back.
"""

from __future__ import annotations

import contextlib
import fcntl
import json
import os
from typing import Any, Iterator

#: The daemon states of a job that has ended: only such a job is the finisher's.
ENDED_DAEMON = frozenset({"failed", "held", "stopped_by_smd"})


def queued(d: Any, job_id: str) -> bool:
    """The job is queued to run again (by the daemon, or a resume marker)."""
    return (d.queue / f"{job_id}.json").exists() or (d.queue / f".resume-{job_id}.json").exists()


def _daemon_state(d: Any, job_id: str) -> dict[str, Any]:
    reader = getattr(d, "_daemon_state", None)
    if reader is not None:
        return reader(job_id) or {}
    try:
        st = json.loads((d.job_dir(job_id) / "daemon.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return st if isinstance(st, dict) else {}


def lane_holds(d: Any, job_id: str) -> str | None:
    """Why the lane holds this job (None when it does not)."""
    st = _daemon_state(d, job_id)
    if st.get("state") not in ENDED_DAEMON:
        return f"the lane holds it (daemon state {st.get('state') or 'none'})"
    end = st.get("finished_at")
    if isinstance(end, (int, float)) and not isinstance(end, bool):
        try:
            if (d.job_dir(job_id) / "envelope.json").stat().st_mtime > float(end) + 1.0:
                return "its envelope was claimed again after the job ended"
        except OSError:
            pass
    return None


@contextlib.contextmanager
def guard(d: Any, job_id: str) -> Iterator[None]:
    """The lock (an exclusive ``flock`` on ``d.queue``), held while a caller
    checks and writes. Yields nothing."""
    try:
        fd = os.open(d.queue, os.O_RDONLY | getattr(os, "O_DIRECTORY", 0))
    except FileNotFoundError:  # no queue directory: nothing is queued, nothing to race
        yield None
        return
    try:
        fcntl.flock(fd, fcntl.LOCK_EX)
        yield None
    finally:
        os.close(fd)  # closing the descriptor releases the lock


__all__ = ["ENDED_DAEMON", "guard", "lane_holds", "queued"]
