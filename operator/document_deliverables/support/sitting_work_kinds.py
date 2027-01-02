"""Which kind's driver a seat task is: a document task (seat_task.py), or a task of a kind of work with its own queue on
the seat, one row of ``LANE_JOBS`` each (work_kind_sitting.py ``LaneJob``).

A task already sat once keeps its kind's envelope in its home and goes straight to that kind of work. Otherwise the
document queue is read first (``envelope``); a task not queued there is looked for in each kind's queue in
the table's order, each read only when the one before has no such task. Last, the queues the seat still has and
no driver here takes (``lane_queues.LANE_QUEUES``): a task found in one ends ``kind_not_built:<kind>`` (seat_task.py).

Adding a kind of work the firm's workspace runs is one row here (and its seat ops, its kind, its row in
document_deliverables/pickup/candidates.py); nothing else in this file changes.
"""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path
from typing import Any

from document_deliverables.runs.ports.worker import Worker
from document_deliverables.support import litigation_sitting
from document_deliverables.support import negotiation_sitting as nego
from document_deliverables.seat.calls import seat_chron_task, seat_negotiation
from document_deliverables.support.work_kind_queues import WORK_KIND_QUEUES, queue_kind
from document_deliverables.support.work_kind_sitting import WorkKindTask
from document_deliverables.seat.calls.seat_calls import SeatCall
from document_deliverables.support.sitting_end import read_ending


def _chronology(
    task_id: str,
    *,
    home: Path,
    seat: SeatCall,
    make_worker: Callable[[], Worker],
    cap_usd: float,
    envelope: dict[str, Any] | None = None,
) -> str:
    """The chronology's own driver (its clients each run a runner task; its cap is the seat's, per client)."""
    return seat_chron_task.run_chron(task_id, home=home, seat=seat, make_worker=make_worker, envelope=envelope)


#: Every kind of work with its own queue on the seat, in the order a task not yet sat is looked for.
WORK_KIND_TASKS: tuple[WorkKindTask, ...] = (
    WorkKindTask(
        work_kind="chron", envelope_op="chron_envelope", envelope_file=seat_chron_task.ENVELOPE, driver=_chronology
    ),
    # The negotiation watch's slot: one runner task, the seat writer its delivery; a declared stop ends the slot
    # failed and the next slot runs (a scheduled task, never held for SMD like a request).
    WorkKindTask(
        work_kind="negotiation",
        envelope_op="negotiation_envelope",
        envelope_file=nego.ENVELOPE,
        kind_of=nego.kind_of,
        marker_most=seat_negotiation.MARKER_MOST,
        before_take=nego.before_take,
        lay_out=nego.lay_out,
        inputs_of=nego.inputs_of,
        doorway=nego.doorway,
        deliver=nego.deliver,
        done=nego.done,
        stops_end_failed=True,
        direct=True,
    ),
    # The litigation status list and its reports: the task runner's own litigation task, unchanged, through the seat
    # and the workspace's model wrapper; its verdict recorded by the kind's own report on the seat
    # (litigation_sitting.py).
    litigation_sitting.WORK_KIND,
)


#: A task no queue on the seat holds, the document queue nor any kind's: the sitting ends ``envelope_not_found``.
NOT_FOUND = "not_found"


def work_kind_of_home(home: Path) -> WorkKindTask | None:
    """The kind of work whose envelope this task's home keeps, or None (a task not yet sat, or a document task)."""
    return next((work_kind for work_kind in WORK_KIND_TASKS if work_kind.kept(home)), None)


def run_work_kind(
    task_id: str, *, home: Path, seat: SeatCall, make_worker: Callable[[], Worker], cap_usd: float
) -> tuple[str | None, dict[str, Any]]:
    """(the ending, {}) when the task is one of a kind of work in ``LANE_JOBS``; else (None, the answer of the queue
    that holds it, or that none does) for seat_task to go on with."""
    kept = work_kind_of_home(home)
    if kept is not None:
        return kept.run(task_id, home=home, seat=seat, make_worker=make_worker, cap_usd=cap_usd), {}
    got = seat("envelope", {"task": task_id})
    if got.get("ok") or got.get("error") != "not_queued":
        return None, got
    drivers = {work_kind.envelope_op: work_kind for work_kind in WORK_KIND_TASKS}
    for op in dict.fromkeys((*drivers, *WORK_KIND_QUEUES)):
        found = seat(op, {"task": task_id})
        work_kind = drivers.get(op)
        if found.get("ok") and isinstance(found.get("task"), dict):
            if work_kind is None:
                return None, {**found, "not_built": queue_kind(op)}
            return work_kind.run(
                task_id, home=home, seat=seat, make_worker=make_worker, cap_usd=cap_usd, envelope=found["task"]
            ), {}
        if found.get("ok"):
            # An answer that says ok and holds no envelope (a read answered as a write by a dry seat that did
            # not know the op, 2026-12-13) is no task of this kind of work, never a KeyError.
            continue
        if found.get("error") != "not_queued":
            # A kind's read that failed is not "no such task": a timeout waits (``read_ending``), and any other
            # failure keeps its code, never read as the task missing from every queue.
            return read_ending("envelope", found.get("error")), {}
    return resume_held(task_id, home=home, seat=seat, make_worker=make_worker, cap_usd=cap_usd)


def resume_held(
    task_id: str, *, home: Path, seat: SeatCall, make_worker: Callable[[], Worker], cap_usd: float
) -> tuple[str | None, dict[str, Any]]:
    """No queue holds the task: a kind task the workspace itself already took (a paused ``continue:`` task whose
    home lost its kept envelope) resumes from the copy its task dir keeps, but only when the kind's take answers
    that the workspace holds it (the seat's own claim check, never the file's existence). A task the seat's
    daemon claimed is refused by that take and ends ``envelope_not_queued``; one no dir keeps either,
    ``envelope_not_found``."""
    kept_any = False
    for work_kind in WORK_KIND_TASKS:
        kept = seat("kept_envelope", {"task": task_id, "envelope_op": work_kind.envelope_op})
        if not (kept.get("ok") and isinstance(kept.get("task"), dict)):
            continue
        kept_any = True
        claim = seat(f"{work_kind.work_kind}_take", {"task": task_id})
        if claim.get("ok") and claim.get("already"):
            return work_kind.run(
                task_id, home=home, seat=seat, make_worker=make_worker, cap_usd=cap_usd, envelope=kept["task"]
            ), {}
        if claim.get("ok"):
            seat(
                f"{work_kind.work_kind}_release", {"task": task_id}
            )  # a take this check made, of a task not ours: given back
    return None, {"ok": False, "error": "not_queued" if kept_any else NOT_FOUND}


__all__ = ["WORK_KIND_TASKS", "work_kind_of_home", "run_work_kind"]
