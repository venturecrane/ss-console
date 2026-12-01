"""The finisher's one record of a filing in flight: ``<job dir>/finisher/flight.json``.

WHY ONE RECORD (2026-11-30 review). The filing used to be recoverable only by
the agent sending the same rows again (the work dir was keyed by them), so a
crash mid-filing left a job no one could finish, and a partial filing was
labelled "run again", which files a second version. Now the root daemon
writes this record, atomically, BEFORE the ledger moves, and everything a
recovery needs is in it and on the seat: the accepted plan (each file's bytes
under ``<work>/out``, their sha256, the base sha and version they were checked
against), the gate's report, and the ledger state and reason the job had
before (``prior``). Recovery never needs the agent's rows.

THE PHASE IS DERIVED, never stored: from the filing's own intent file
(``<work>/versions.json``, ``revise/versions``): ``planned`` (nothing sent),
``sending`` (some sent, not all proven) and ``filed`` (every file read back
as ours).

THE ONE READER, ``read``, is what every path that could act on the job asks:

* ``finish`` (``_row`` / ``inputs``): a flight refuses ``filing_in_flight``;
* ``hand_delivery.check_job``: a flight refuses ``deliver_by_smd`` unless the
  caller is the flight's owner (the lane hook ``flight_guard``);
* ``resume.take_requests``: a flight refuses the resume and removes the
  ``.resume-`` marker (same hook, under the same lock as ``write``, so a
  resume can never be re-queued between the flight's queue check and its
  write);
* ``Daemon.claim_next``: a flight sets the job's envelope aside (same lock);
* the hourly triage, by the ending a flight leaves on the ledger.

TWO FILERS NEVER (review 2026-11-30). ``write`` refuses a job the lane holds
(``lane_holds``: its daemon state is not an ended one, or its envelope is newer
than its end), so a resume claimed while the finisher planned is the lane's
alone; and ``fail`` / ``restore`` touch the ledger only on a row this flight
marked moved before moving it (``_ours``), never the lane's own running row.

RECOVERY (``advance``) runs from ``serve``'s scan for any flight with no live
thread, and from the root-only broker verb ``drafting_job_finish_resume``:
``planned`` puts the ledger back to ``prior`` and removes the flight;
``sending`` / ``filed`` files (idempotent: a file already carrying our bytes
is not sent again), records the delivery and its one reply, then removes the
flight. In every case one new version per file and one delivered reply.

A flight whose ledger says ``finisher_partial`` is advanced only by the root
verb: the scan leaves it (its filing failed once already; retrying every
tick would hammer the vendor with the same refusal).
"""

from __future__ import annotations

import contextlib
import json
import logging
import threading
from pathlib import Path
from typing import Any, Callable, Iterator

from .. import outcome
from ..outcome import DraftingFailed, DraftingHold

logger = logging.getLogger("jobs.daemon")

DIR = "finisher"
NAME = "flight.json"
VERSIONS = "versions.json"
#: Who holds a flight. ``hand_delivery.check_job`` lets only this owner past one.
OWNER = "finisher"
PLANNED, SENDING, FILED, UNREADABLE = "planned", "sending", "filed", "unreadable"
#: The ledger code a failed filing after a send leaves; only the root verb advances it.
PARTIAL = "finisher_partial"
UNFILED = "finisher_unfiled"

#: Held by ``write`` and ``guard``: a flight's queue check and write, and a
#: resume's flight check and re-queue, never interleave.
_lock = threading.RLock()


def path(d: Any, job_id: str) -> Path:
    return d.job_dir(job_id) / DIR / NAME


def work_dir(d: Any, job_id: str, rec: dict[str, Any]) -> Path:
    return d.job_dir(job_id) / DIR / str(rec.get("key") or "")


def _keys(plan: list[dict[str, Any]]) -> list[str]:
    return [str(p.get("key") or p.get("role") or "") for p in plan]


def phase_of(work: Path, plan: list[dict[str, Any]]) -> str:
    """``planned`` / ``sending`` / ``filed``, from the filing's intent file."""
    try:
        state = json.loads((work / VERSIONS).read_text(encoding="utf-8"))
    except FileNotFoundError:
        return PLANNED
    except (OSError, ValueError):
        return SENDING  # an intent file that exists but cannot be read: something may have been sent
    if not isinstance(state, dict):
        return SENDING
    recs = [state.get(k) if isinstance(state.get(k), dict) else {} for k in _keys(plan)]
    if not any(r.get("sent") or r.get("proven") for r in recs):
        return PLANNED
    return FILED if recs and all(r.get("proven") for r in recs) else SENDING


def read(d: Any, job_id: str) -> dict[str, Any] | None:
    """The job's flight with its derived ``phase``, or None when it has none.
    A record that exists and cannot be read still blocks: ``phase`` unreadable."""
    p = path(d, job_id)
    try:
        rec = json.loads(p.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return None
    except (OSError, ValueError):
        return {"phase": UNREADABLE, "owner": OWNER, "plan": []}
    if not isinstance(rec, dict) or not isinstance(rec.get("plan"), list):
        return {"phase": UNREADABLE, "owner": OWNER, "plan": []}
    return {**rec, "phase": phase_of(work_dir(d, job_id, rec), rec["plan"])}


def queued(d: Any, job_id: str) -> bool:
    return (d.queue / f"{job_id}.json").exists() or (d.queue / f".resume-{job_id}.json").exists()


class Queued(Exception):
    """The job is queued to run again, or the lane has claimed it: no flight is written."""


#: The daemon states of a job that has ended: only such a job is the finisher's to file.
ENDED_DAEMON = frozenset({"failed", "held", "stopped_by_smd"})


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
    """Why the lane holds this job (None when it does not): its daemon state is
    not an ended one (``claim_next`` writes ``submitted``, a run ``running``),
    or the envelope in its job dir is newer than the job's end (a resume's
    re-queued envelope, claimed)."""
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


def write(d: Any, job_id: str, rec: dict[str, Any], check: Callable[[], Any] | None = None) -> None:
    """The flight, atomically, under the lock a resume and a claim take. Refused
    (``Queued``) when the job is queued to run again or the lane holds it; and
    ``check`` (the hand-delivery checks) runs again under the lock, so nothing
    the checks saw can change between them and the write."""
    p = path(d, job_id)
    body = {k: v for k, v in rec.items() if k != "phase"}
    with _lock:
        if queued(d, job_id):
            raise Queued(f"job {job_id} is queued to run again")
        held = lane_holds(d, job_id)
        if held is not None:
            raise Queued(f"job {job_id}: {held}")
        if check is not None:
            check()
        _put(p, body)


def _put(p: Path, body: dict[str, Any]) -> None:
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_name(f".tmp-{NAME}")
    tmp.write_text(json.dumps(body, indent=1, default=str), encoding="utf-8")
    tmp.replace(p)


def _mark_moved(d: Any, job_id: str, key: str) -> None:
    """Record, BEFORE the ledger moves, that this flight moves it: ``fail`` and
    ``restore`` act only on a row a flight marked so."""
    with _lock:
        rec = read(d, job_id)
        if rec is None or rec.get("phase") == UNREADABLE or str(rec.get("key") or "") != key:
            raise Queued(f"job {job_id}: its flight changed before the ledger moved")
        if rec.get("moved"):
            return
        body = {k: v for k, v in rec.items() if k != "phase"}
        _put(path(d, job_id), {**body, "moved": True})


def _ours(d: Any, job_id: str, key: str) -> bool:
    """The ledger row is one this flight moved: the flight stands with this key,
    marked moved, and the lane does not hold the job."""
    rec = read(d, job_id)
    return (
        rec is not None
        and rec.get("phase") != UNREADABLE
        and str(rec.get("key") or "") == key
        and bool(rec.get("moved"))
        and lane_holds(d, job_id) is None
    )


def remove(d: Any, job_id: str) -> None:
    path(d, job_id).unlink(missing_ok=True)


@contextlib.contextmanager
def guard(d: Any, job_id: str) -> Iterator[dict[str, Any] | None]:
    """The flight (or None) under the write lock: a caller that re-queues the job
    does so inside this block, so no flight can be written between its check
    and its write."""
    with _lock:
        yield read(d, job_id)


def unqueue_resume(d: Any, job_id: str) -> bool:
    """Remove a ``.resume-`` marker that appeared while the flight held the job:
    the daemon must not run it again (a second filing and a second reply)."""
    m = d.queue / f".resume-{job_id}.json"
    if not m.exists():
        return False
    m.unlink(missing_ok=True)
    logger.error("job %s: a resume asked while its finisher filing was in flight was removed", job_id)
    return True


def flights(d: Any) -> list[str]:
    """The ids of every job with a flight on this lane."""
    root = getattr(d, "jobs", None)
    if root is None or not Path(root).is_dir():
        return []
    try:
        return sorted(p.parent.parent.name for p in Path(root).glob(f"*/{DIR}/{NAME}"))
    except OSError:
        logger.exception("the finisher's flights could not be listed")
        return []


def _code(reason: Any) -> str | None:
    m = outcome.REASON.match(str(reason or ""))
    return m.group(1) if m else None


def partial(d: Any, job_id: str) -> bool:
    """The ledger already says the filing failed after a send: only the root verb advances it."""
    return _code((d.broker.status(job_id) or {}).get("reason")) == PARTIAL


# ---- the ledger moves -------------------------------------------------------------------------
def in_hand(d: Any, job_id: str, key: str) -> None:
    """The ledger to ``running`` (held goes by failed); a running row is left.
    The flight is marked moved first, so a crash between leaves a flight that
    recovery may hand back."""
    _mark_moved(d, job_id, key)
    row = d.broker.status(job_id) or {}
    if row.get("state") == "held":
        d.broker.record(job_id, "failed", {"reason": row.get("reason")})
        row = {**row, "state": "failed"}
    if row.get("state") == "failed":
        d.broker.record(job_id, "running", {})


def restore(d: Any, job_id: str, prior: dict[str, Any], key: str) -> None:
    """The ledger back to the state and reason it had before the flight. The
    ledger moves running -> held|failed and failed -> running only, so a held
    job caught at failed goes back by running. Only a row this flight moved
    (``_ours``) is touched: never the lane's own running row."""
    if not _ours(d, job_id, key):
        return
    want, reason = str(prior.get("state") or "failed"), prior.get("reason")
    state = (d.broker.status(job_id) or {}).get("state")
    if state == want:
        return  # the crash came before the ledger moved
    if state == "failed":  # a held job caught between held -> failed and failed -> running
        d.broker.record(job_id, "running", {})
        state = "running"
    if state == "running":
        d.broker.record(job_id, want, {"reason": reason})


def fail(d: Any, job_id: str, code: str, why: str, key: str) -> None:
    """The ledger to ``failed`` with the finisher's code, when the row is in
    this flight's hand (``_ours``), never the lane's own running row."""
    if not _ours(d, job_id, key):
        logger.error("job %s: %s not recorded; the running row is not this flight's", job_id, code)
        return
    if (d.broker.status(job_id) or {}).get("state") == "running":
        d.broker.record(job_id, "failed", {"reason": f"{code}: {why}"[:480]})


# ---- completing a flight ----------------------------------------------------------------------
def complete(d: Any, job_id: str, rec: dict[str, Any], seat: Any) -> dict[str, Any]:
    """File the flight's plan (idempotent), record the delivery, remove the flight.

    A failure before anything was sent ends ``finisher_unfiled`` and removes the
    flight (nothing is on the matter). A failure after a send ends
    ``finisher_partial`` and KEEPS the flight: a version is on the matter, and
    only ``drafting_job_finish_resume`` may finish it."""
    from . import filing

    env = filing.envelope(d, job_id)
    work = work_dir(d, job_id, rec)
    plan, key = rec["plan"], str(rec.get("key") or "")
    row = d.broker.status(job_id) or {}
    if row.get("state") != "delivered":
        try:
            proven = filing.file_plan(seat, env, plan, work)
        except Exception as exc:
            why = str(exc).split(": ", 1)[-1][:300] or type(exc).__name__
            if not isinstance(exc, (DraftingHold, DraftingFailed)):
                logger.exception("the finisher's filing for job %s failed", job_id)
                why = f"the filing stopped on {type(exc).__name__}"
            if phase_of(work, plan) == PLANNED:
                fail(d, job_id, UNFILED, why, key)
                remove(d, job_id)
                return {"ok": True, "accepted": True, "filed": False, "reason": UNFILED}
            fail(d, job_id, PARTIAL, why, key)
            return {"ok": True, "accepted": True, "filed": False, "reason": PARTIAL}
        unqueue_resume(d, job_id)
    else:
        proven = []
    try:
        filing.record(d, job_id, env, plan, proven, row)
    except Exception as exc:
        logger.exception("the finisher could not record the delivery of job %s", job_id)
        try:
            fail(d, job_id, PARTIAL, f"the delivery was not recorded ({type(exc).__name__})", key)
        except Exception:
            logger.exception("the finisher could not record %s for job %s", PARTIAL, job_id)
        return {"ok": True, "accepted": True, "filed": False, "reason": PARTIAL}
    remove(d, job_id)
    return {"ok": True, "accepted": True, "filed": True, "files": proven, "report": rec.get("report") or {}}


def advance(d: Any, job_id: str, seat_factory: Any, *, forced: bool = False) -> dict[str, Any]:
    """Recover a flight no live thread holds. ``forced``: the root verb, which
    may also advance a flight whose ledger says ``finisher_partial``."""
    rec = read(d, job_id)
    if rec is None:
        return {"ok": False, "error": "no_flight", "message": f"job {job_id} has no finisher filing in flight"}
    if rec["phase"] == UNREADABLE:
        msg = f"job {job_id}'s filing record cannot be read; read the matter and record by hand"
        return {"ok": False, "error": "flight_unreadable", "message": msg}
    if not forced and partial(d, job_id):
        msg = f"job {job_id}'s filing failed after a send; only drafting_job_finish_resume advances it"
        return {"ok": False, "error": PARTIAL, "message": msg}
    if rec["phase"] == PLANNED:
        restore(d, job_id, rec.get("prior") or {}, str(rec.get("key") or ""))
        remove(d, job_id)
        logger.info("job %s: a finisher filing that sent nothing was handed back as it was", job_id)
        return {"ok": True, "restored": True, "filed": False}
    if (d.broker.status(job_id) or {}).get("state") in ("held", "failed"):
        in_hand(d, job_id, str(rec.get("key") or ""))
    return complete(d, job_id, rec, seat_factory())


__all__ = [
    "DIR",
    "ENDED_DAEMON",
    "FILED",
    "NAME",
    "OWNER",
    "PARTIAL",
    "PLANNED",
    "SENDING",
    "UNFILED",
    "UNREADABLE",
    "Queued",
    "advance",
    "complete",
    "fail",
    "flights",
    "guard",
    "in_hand",
    "lane_holds",
    "path",
    "phase_of",
    "read",
    "remove",
    "restore",
    "unqueue_resume",
    "write",
]
