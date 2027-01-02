"""SMD's task stop: a running task ends for good, ``stopped_by_smd``, within a minute.

WHY (2026-11-04). A duplicate A&P drafting task kept spending, about a dollar a
minute and $56.64 in all, and nothing could stop it. The only stop was the
Machine's (``stop_request.py``): read only between stages, and it means
"resume me on the next boot". The drafting finish (compose, audit, repair,
gate, render, review) runs for many minutes with no stage boundary inside it,
and there was no verb at all that ended a task.

THE SHAPE. ``python -m tasks.stop <kind> <task_id> --by X --why Y`` (``stop.py``,
root on the seat) writes :data:`MARKER` into the task's dir. From there:

* the CHILD sees it before its next paid model call (``llm.Doorway`` calls
  ``stop_request.check_smd``), at every stage boundary, in a Batch poll, and
  before the drafting kind files, and exits with no verdict;
* the DAEMON's wait (``child.run_child``) sees it within a second, and a child
  still running :func:`grace_seconds` later (a call in flight, a stage with no
  model call) is terminated: SIGTERM to its group, then SIGKILL;
* the kind records it (:func:`finish`, called first in
  ``resume.cut_short_by_stop``, which every kind of work runs on a child's exit):
  ``failed`` in the broker's ledger with reason ``stopped_by_smd: by <who>:
  <why>`` and the spend the task actually made, and ``stopped_by_smd`` in
  ``daemon.json``, which is in ``daemon.TERMINAL``, so the daemon never
  resumes or requeues it. No DELIVER wake is written: nothing is filed, no
  turn runs, nothing reaches the client. SMD is the one who stopped it.

WHY THE LEDGER SAYS ``failed``. Every kind's ledger already treats ``failed``
as terminal, refuses any client reply for it, and lets only a root
``*_task_resume`` revive it. A new ledger state would be seven schema changes for
the same behaviour; the reason prefix carries the distinction, and the daemon's
own state names it outright.

WHY A FILE THE DAEMON READS, NOT A BROKER VERB. The broker cannot traverse the
task dirs (``resume.py``: ``jobs/`` is root:tasks 0710 and the broker is not
root), and the daemon's kind thread is inside ``run_child`` for as long as the
task runs, so nothing it would poll in the queue is read until the task ends.
Root writes the marker straight into the task dir; only root can (the dir is
the tasks uid's 0700 and the Operator's agent uid has no path to it and no tool).

A MACHINE STOP IS UNCHANGED. ``.stop-request`` and :data:`MARKER` are two
files. A seat restart writes only the first and the task resumes on the next
boot as before. When both are present SMD's wins: the task ends.

AN EXPLICIT RESUME UNDOES IT. ``resume.take_requests`` (SMD's root resume of
the failed row) removes the marker, so a task SMD later chooses to run again
is not stopped by the old request. A seat restart before the kind of work recorded the
stop does NOT remove it: ``run_child`` refuses to start a child for a task with
the marker, and the task is recorded stopped instead.

A TASK THAT NEVER STARTED (2026-11-06). A&P memo task 01M6PNY4 sat submitted in
the drafting queue, held ``task_for_workspace``, after its ask had been answered
by hand. Nothing ended it: the stop refused a task with no task dir, and
``claim_next`` never read the ledger row, so marking the row failed would not
have stopped it running the day the memo kind of work was proven. Two rules close it:

* :func:`stop_queued` (the CLI, root) moves a queued envelope into its task dir
  with the marker and an unclaimed state, in that order, so a claim racing it
  still finds the marker; :func:`take_unclaimed` (the kind of work, every second, idle
  or beside a running child) records every stopped task that is not the one
  running: ``failed`` in the ledger, ``stopped_by_smd`` in ``daemon.json``, its
  wake dropped and its kind hold set aside beside it. A parked or requeued task
  is ended the same way: none of them is running, none may start again.
* :func:`stale_envelope` (``claim_next``, before anything may claim or release
  it) refuses an envelope whose ledger row has already ended, or whose task dir
  carries this marker, and sets it aside. A failed row SMD resumed is the one
  exception: ``resume.take_requests`` re-queues it while the row still says
  ``failed`` (the broker moves the row when it runs).
"""

from __future__ import annotations

import json
import logging
import os
from pathlib import Path
from typing import Any

from . import run_record, spend, stop_request, verdict as verdict_mod

logger = logging.getLogger("tasks.daemon")

MARKER = stop_request.SMD_NAME
STATE = "stopped_by_smd"
REASON_PREFIX = "stopped_by_smd:"
#: Said in a stop's ledger reason when its spend could not be priced, with the cause.
SPEND_UNKNOWN = "spend unknown"
GRACE_ENV = "SMD_TASK_STOP_GRACE_SECONDS"
#: How long a stopped child gets to reach its own checkpoint before the
#: daemon terminates it. Long enough for an in-flight call to come back (its
#: tokens are billed whether or not we wait for them), short enough that the
#: whole stop is inside a minute with the terminate grace.
DEFAULT_GRACE_SECONDS = 30.0
#: The outcomes that are a task's real ending (``resume.FINISHED_OUTCOMES``):
#: a task that reached one before the stop landed is recorded as itself.
FINISHED = frozenset({"delivered", "dry_run", "held", "refused"})


def grace_seconds() -> float:
    try:
        return max(0.0, float(os.environ.get(GRACE_ENV) or DEFAULT_GRACE_SECONDS))
    except ValueError:
        return DEFAULT_GRACE_SECONDS


def read(task_dir: Path | str) -> dict[str, Any] | None:
    """The stop request in a task dir, or None. An unreadable marker still
    stops the task: its presence is the request."""
    p = Path(task_dir) / MARKER
    if not p.is_file():
        return None
    try:
        doc = json.loads(p.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {"by": "unknown", "why": "unreadable stop request"}
    return doc if isinstance(doc, dict) else {"by": "unknown", "why": "unreadable stop request"}


def request(task_dir: Path | str, *, by: str, why: str, at: float) -> dict[str, Any]:
    """Write the stop request (root). 0644 in the child's own 0700 dir: the
    child reads it, nobody else can reach it."""
    doc = {"by": by.strip()[:120], "why": why.strip()[:300], "at": round(float(at), 3)}
    p = Path(task_dir) / MARKER
    tmp = p.with_name(f".{MARKER}.tmp")
    tmp.write_text(json.dumps(doc, sort_keys=True), encoding="utf-8")
    os.chmod(tmp, 0o644)
    tmp.replace(p)
    return doc


def clear(task_dir: Path | str) -> None:
    (Path(task_dir) / MARKER).unlink(missing_ok=True)


def reason_of(req: dict[str, Any]) -> str:
    return f"{REASON_PREFIX} by {req.get('by') or 'unknown'}: {req.get('why') or 'no reason given'}"[:500]


def finish(d: Any, task_id: str, code: int, out: str) -> bool:
    """True when SMD stopped this task and it is now recorded ``stopped_by_smd``.

    False when there is no stop request, or when the task reached a real ending
    before the stop landed (delivered, held, refused): that work happened and
    is recorded as itself by the kind's own report."""
    jd = d.task_dir(task_id)
    req = read(jd)
    if req is None:
        return False
    outcomes = verdict_mod.read(jd, out)
    if any(
        isinstance(o, dict) and (str(o.get("outcome")) in FINISHED or str(o.get("verdict")) in FINISHED)
        for o in outcomes
    ):
        logger.warning("%s task %s reached its own ending before SMD's stop; recorded as that", d.WORK_KIND, task_id)
        return False
    from document_deliverables.seat.wire.broker_client import BrokerError

    cents, unknown = spend.priced(jd, d.WORK_KIND)
    recorded = True
    try:
        d.broker.record(
            task_id,
            "failed",
            {**_fields(req, cents, unknown), **run_record.fields_for(d, "stop", by="smd", code="stopped_by_smd")},
        )
    except (BrokerError, ValueError) as exc:
        recorded = False
        logger.error(
            "could not record SMD's stop of %s task %s: %s (the state file keeps it)", d.WORK_KIND, task_id, exc
        )
    _write_stopped(d, task_id, req, code=code, cents=cents, unknown=unknown, recorded=recorded)
    logger.warning("%s task %s stopped by SMD (exit %s); final, never resumed", d.WORK_KIND, task_id, code)
    return True


def _fields(req: dict[str, Any], cents: int | None, unknown: str | None = None) -> dict[str, Any]:
    """The ledger row's fields. A spend that cannot be read is said in the
    reason (``spend unknown: <cause>``), never left out silently: the row's
    ``cents`` then stays what the kind of work last recorded, and the reason says why
    it is not the stop's figure (2026-11-24, ashton-price: no rate card)."""
    reason = reason_of(req)
    if cents is None:
        reason = f"{reason}; {SPEND_UNKNOWN}: {unknown or 'not read'}"[:500]
    fields: dict[str, Any] = {"reason": reason}
    if cents is not None:
        fields["cents"] = cents
    return fields


def _write_stopped(
    d: Any,
    task_id: str,
    req: dict[str, Any],
    *,
    code: int | None,
    cents: int | None,
    recorded: bool,
    unknown: str | None = None,
) -> None:
    # Said only when the figure could not be read, so a priced stop's state is unchanged.
    said = {} if cents is not None else {"stopped_spend_unknown": unknown or "not read"}
    d._write_state(
        task_id,
        **said,
        state=STATE,
        finished_at=d.clock(),
        reason=reason_of(req),
        stopped_by=str(req.get("by") or ""),
        stopped_why=str(req.get("why") or ""),
        stopped_exit=code,
        stopped_cents=cents,
        stopped_recorded=recorded,
        wake=None,
        retry_after=None,
    )


# ---------------------------------------------------------------------------
# A task that is not running: queued, held for a proof, parked, requeued
# ---------------------------------------------------------------------------

#: The envelope's name in a task dir (``Daemon.claim_next``).
ENVELOPE = "envelope.json"
#: Where a kind hold is kept, in the task dir, once its task ended without running.
HOLD_KEPT = "kind-hold.json"
#: Where ``claim_next`` sets aside an envelope it refuses, inside the queue
#: (and inside ``kind-holds/`` for its hold).
ENDED_DIR = "ended"
#: The ledger's terminal states (every ``*_ledger.TERMINAL``).
LEDGER_ENDED = frozenset({"delivered", "failed", "observed"})
#: How long a stop the broker could not record waits before the next try.
RETRY_SECONDS = 30.0


def _write_json(path: Path, doc: dict[str, Any]) -> None:
    tmp = path.with_name(f".{path.name}.tmp")
    tmp.write_text(json.dumps(doc, indent=1), encoding="utf-8")
    tmp.replace(path)


def stop_queued(queue: Path | str, task_dir: Path | str, *, by: str, why: str, at: float) -> bool:
    """Root's stop of a task still in its kind's queue: True when its envelope
    was there. The marker is written FIRST, then an unclaimed state, then the
    envelope moves (one rename): a claim racing this finds the marker in the
    task dir, and ``run_child`` refuses to start it. Idempotent: a second call
    keeps the first request and finds no envelope to move."""
    jd = Path(task_dir)
    env = Path(queue) / f"{jd.name}.json"
    if not env.is_file():
        return False
    jd.mkdir(parents=True, exist_ok=True, mode=0o700)
    if read(jd) is None:
        request(jd, by=by, why=why, at=at)
    st_path = jd / "daemon.json"
    try:
        st = json.loads(st_path.read_text(encoding="utf-8")) if st_path.is_file() else {}
    except (OSError, ValueError):
        st = {}
    st = st if isinstance(st, dict) else {}
    # Unclaimed and not ended, so the kind's sweep records it whatever the task
    # was before (a resumed failure is re-queued with its old state).
    if st.get("state") != STATE:  # an ended stop stays ended
        st.update(claimed=False, state="submitted", stop_queued_at=round(float(at), 3))
    _write_json(st_path, st)
    try:
        env.replace(jd / ENVELOPE)
    except FileNotFoundError:
        pass  # claimed a moment ago: the marker is already in its task dir
    return True


def _ended_states() -> frozenset[str]:
    from .daemon import TERMINAL  # imported here: the daemon imports this module through child.py

    return TERMINAL


def take_unclaimed(d: Any, *, running: str | None = None) -> list[str]:
    """Record every task SMD stopped that is not running now. Never raises: it
    is called once a second from the kind's idle wait and from a running
    child's. A task the broker could not record is tried again after
    :data:`RETRY_SECONDS`; it cannot run meanwhile (its envelope is out of the
    queue, ``claim_next`` refuses its dir, and ``run_child`` refuses to start it)."""
    try:
        tasks = Path(d.tasks)
        if not tasks.is_dir():
            return []
        ended = _ended_states()
        done: list[str] = []
        for jd in sorted(tasks.iterdir()):
            if jd.name == running or not (jd / MARKER).is_file():
                continue
            st = d._daemon_state(jd.name)
            if st.get("state") in ended or float(st.get("stop_retry_after") or 0) > d.clock():
                continue
            if _record_unclaimed(d, jd.name, st):
                done.append(jd.name)
        return done
    except Exception as exc:  # noqa: BLE001 - a sweep that raised would end the kind's wait loop
        logger.error("%s kind of work: SMD stop sweep failed: %s", getattr(d, "WORK_KIND", "?"), exc)
        return []


def _record_unclaimed(d: Any, task_id: str, st: dict[str, Any]) -> bool:
    """The record and the state written as one step under the task's lock. A seat-writer confirm holding it
    (review of #4493, 2026-12-09) is not waited for: the sweep tries again next second, and the confirm
    itself refuses a task SMD stopped (``workspace_write``)."""
    from . import task_lock

    try:
        with task_lock.held(d.task_dir(task_id), wait=False):
            return _record_stopped(d, task_id, st)
    except task_lock.Busy:
        logger.warning("%s task %s: a confirm holds it; SMD's stop is recorded once it ends", d.WORK_KIND, task_id)
        return False


def _record_stopped(d: Any, task_id: str, st: dict[str, Any]) -> bool:
    from . import work_kind_proof
    from document_deliverables.seat.wire.broker_client import BrokerError

    jd = d.task_dir(task_id)
    req = read(jd) or {"by": "unknown", "why": "unreadable stop request"}
    cents, unknown = spend.priced(jd, d.WORK_KIND)
    try:
        d.broker.record(
            task_id,
            "failed",
            {**_fields(req, cents, unknown), **run_record.fields_for(d, "stop", by="smd", code="stopped_by_smd")},
        )
        recorded = True
    except (BrokerError, ValueError) as exc:
        try:
            row = d.broker.status(task_id)
        except (BrokerError, ValueError):
            row = None
        if row is None or str(row.get("state") or "") not in LEDGER_ENDED:
            logger.error("could not record SMD's stop of %s task %s: %s; trying again", d.WORK_KIND, task_id, exc)
            d._write_state(task_id, stop_retry_after=d.clock() + RETRY_SECONDS)
            return False
        # The row already ended (delivered, or failed and refusing a note):
        # there is nothing left to record, only the state to close.
        recorded = False
        logger.warning("%s task %s: its ledger row is already %s; closed here", d.WORK_KIND, task_id, row.get("state"))
    _write_stopped(d, task_id, req, code=None, cents=cents, unknown=unknown, recorded=recorded)
    work_kind_proof.set_aside_hold(d, task_id, jd / HOLD_KEPT)
    logger.warning(
        "%s task %s stopped by SMD while not running (was %s); final, never claimed",
        d.WORK_KIND,
        task_id,
        st.get("state") or "queued",
    )
    return True


def stale_envelope(d: Any, task_id: str, row: dict[str, Any]) -> str | None:
    """Why ``claim_next`` must not claim this queued envelope, or None.

    An envelope runs only for a ledger row that has not ended, in a task dir
    that carries no stop, whose own attempt has not ended either. The one
    exception is SMD's own resume: it re-queues a failed (or held) task after
    clearing the stop and ``finished_at`` (``resume.take_requests``).

    The daemon state is read whatever the row says (2026-12-13): a task the
    firm's workspace took and then held keeps a ``held`` row, which a
    kind-proof hold also writes, so the row cannot tell an ended task from a
    waiting one. The task dir can: an attempt that ended stamped
    ``finished_at`` beside its final state. Without this the take's leftover
    queue copy was claimed: its held reason overwritten, and on a proven kind of work
    the held task run again."""
    jd = d.task_dir(task_id)
    if read(jd) is not None:
        return "SMD stopped it"
    st = d._daemon_state(task_id) if jd.is_dir() else {}
    if st.get("state") in _ended_states() | {"held"} and st.get("finished_at") is not None:
        return f"it already ended {st.get('state')} on this seat"
    state = str(row.get("state") or "")
    if state not in LEDGER_ENDED:
        return None
    resumed = state == "failed" and int(st.get("resumes") or 0) > 0 and st.get("finished_at") is None
    if resumed and st.get("state") != STATE:
        return None
    return f"its ledger row is {state}"


def set_aside_queue_copy(d: Any, task_id: str, why: str) -> bool:
    """An ended task leaves nothing in the queue: the copy the firm's workspace's take keeps there
    (``workspace_take.take``) is set aside. Every way a taken task ends calls this. True when one was."""
    queued = Path(d.queue) / f"{task_id}.json"
    if not queued.is_file():
        return False
    set_aside(d, queued, task_id, why)
    return True


def set_aside(d: Any, env_path: Path, task_id: str, why: str) -> None:
    """Move a refused envelope and its kind hold out of the way, logged in one line."""
    from . import work_kind_proof

    aside = Path(env_path).parent / ENDED_DIR
    aside.mkdir(exist_ok=True, mode=0o700)
    from . import retention

    Path(env_path).replace(aside / Path(env_path).name)
    retention.mark_set_aside(aside / Path(env_path).name)
    holds_aside = Path(d.run_dir) / work_kind_proof.HOLDS_DIR / ENDED_DIR / f"{d.WORK_KIND}-{task_id}.json"
    if work_kind_proof.set_aside_hold(d, task_id, holds_aside):
        retention.mark_set_aside(holds_aside)
    logger.warning("%s task %s not claimed: %s; its envelope is set aside in %s", d.WORK_KIND, task_id, why, aside)


__all__ = [
    "DEFAULT_GRACE_SECONDS",
    "ENDED_DIR",
    "ENVELOPE",
    "GRACE_ENV",
    "HOLD_KEPT",
    "LEDGER_ENDED",
    "MARKER",
    "REASON_PREFIX",
    "STATE",
    "clear",
    "finish",
    "grace_seconds",
    "read",
    "reason_of",
    "request",
    "set_aside",
    "set_aside_queue_copy",
    "stale_envelope",
    "stop_queued",
    "take_unclaimed",
]
