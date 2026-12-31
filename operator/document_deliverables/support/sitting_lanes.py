"""Which lane's driver a seat job is: a document job (seat_job.py), or a job of a lane with its own queue on
the seat, one row of ``LANE_JOBS`` each (lane_sitting.py ``LaneJob``).

A job already sat once keeps its lane's envelope in its home and goes straight to that lane. Otherwise the
document queue is read first (``envelope``); a job not queued there is looked for in each lane's queue in
the table's order, each read only when the one before has no such job. Last, the queues the seat still has and
no driver here takes (``lane_queues.LANE_QUEUES``): a job found in one ends ``kind_not_built:<kind>`` (seat_job.py).

Adding a lane the firm's workspace runs is one row here (and its seat ops, its kind, its row in
document_deliverables/pickup/candidates.py); nothing else in this file changes.
"""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path
from typing import Any

from document_deliverables.runs.ports.worker import Worker
from document_deliverables.support import litigation_sitting
from document_deliverables.support import negotiation_sitting as nego
from document_deliverables.support import seat_chron_job, seat_negotiation
from document_deliverables.support.lane_queues import LANE_QUEUES, queue_kind
from document_deliverables.support.lane_sitting import LaneJob
from document_deliverables.support.seat_calls import SeatCall
from document_deliverables.support.sitting_end import read_ending


def _chronology(
    job_id: str,
    *,
    home: Path,
    seat: SeatCall,
    make_worker: Callable[[], Worker],
    cap_usd: float,
    envelope: dict[str, Any] | None = None,
) -> str:
    """The chronology's own driver (its clients each run a runner job; its cap is the seat's, per client)."""
    return seat_chron_job.run_chron(job_id, home=home, seat=seat, make_worker=make_worker, envelope=envelope)


#: Every lane with its own queue on the seat, in the order a job not yet sat is looked for.
LANE_JOBS: tuple[LaneJob, ...] = (
    LaneJob(lane="chron", envelope_op="chron_envelope", envelope_file=seat_chron_job.ENVELOPE, driver=_chronology),
    # The negotiation watch's slot: one runner job, the seat writer its delivery; a declared stop ends the slot
    # failed and the next slot runs (a scheduled job, never held for SMD like a request).
    LaneJob(
        lane="negotiation",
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
    # The litigation status list and its reports: the task runner's own litigation job, unchanged, through the seat
    # and the workspace's model wrapper; its verdict recorded by the lane's own report on the seat (litigation_sitting.py).
    litigation_sitting.LANE,
)


#: A job no queue on the seat holds, the document queue nor any lane's: the sitting ends ``envelope_not_found``.
NOT_FOUND = "not_found"


def lane_of_home(home: Path) -> LaneJob | None:
    """The lane whose envelope this job's home keeps, or None (a job not yet sat, or a document job)."""
    return next((lane for lane in LANE_JOBS if lane.kept(home)), None)


def run_lane(
    job_id: str, *, home: Path, seat: SeatCall, make_worker: Callable[[], Worker], cap_usd: float
) -> tuple[str | None, dict[str, Any]]:
    """(the ending, {}) when the job is one of a lane in ``LANE_JOBS``; else (None, the answer of the queue that
    holds it, or that none does) for seat_job to go on with."""
    kept = lane_of_home(home)
    if kept is not None:
        return kept.run(job_id, home=home, seat=seat, make_worker=make_worker, cap_usd=cap_usd), {}
    got = seat("envelope", {"job": job_id})
    if got.get("ok") or got.get("error") != "not_queued":
        return None, got
    drivers = {lane.envelope_op: lane for lane in LANE_JOBS}
    for op in dict.fromkeys((*drivers, *LANE_QUEUES)):
        found = seat(op, {"job": job_id})
        lane = drivers.get(op)
        if found.get("ok") and isinstance(found.get("job"), dict):
            if lane is None:
                return None, {**found, "not_built": queue_kind(op)}
            return lane.run(
                job_id, home=home, seat=seat, make_worker=make_worker, cap_usd=cap_usd, envelope=found["job"]
            ), {}
        if found.get("ok"):
            # An answer that says ok and holds no envelope (a read answered as a write by a dry seat that did
            # not know the op, 2026-12-13) is no job of this lane, never a KeyError.
            continue
        if found.get("error") != "not_queued":
            # A lane's read that failed is not "no such job": a timeout waits (``read_ending``), and any other
            # failure keeps its code, never read as the job missing from every queue.
            return read_ending("envelope", found.get("error")), {}
    return resume_held(job_id, home=home, seat=seat, make_worker=make_worker, cap_usd=cap_usd)


def resume_held(
    job_id: str, *, home: Path, seat: SeatCall, make_worker: Callable[[], Worker], cap_usd: float
) -> tuple[str | None, dict[str, Any]]:
    """No queue holds the job: a lane job the workspace itself already took (a paused ``continue:`` job whose
    home lost its kept envelope) resumes from the copy its job dir keeps, but only when the lane's take answers
    that the workspace holds it (the seat's own claim check, never the file's existence). A job the seat's
    daemon claimed is refused by that take and ends ``envelope_not_queued``; one no dir keeps either,
    ``envelope_not_found``."""
    kept_any = False
    for lane in LANE_JOBS:
        kept = seat("kept_envelope", {"job": job_id, "envelope_op": lane.envelope_op})
        if not (kept.get("ok") and isinstance(kept.get("job"), dict)):
            continue
        kept_any = True
        claim = seat(f"{lane.lane}_take", {"job": job_id})
        if claim.get("ok") and claim.get("already"):
            return lane.run(
                job_id, home=home, seat=seat, make_worker=make_worker, cap_usd=cap_usd, envelope=kept["job"]
            ), {}
        if claim.get("ok"):
            seat(f"{lane.lane}_release", {"job": job_id})  # a take this check made, of a job not ours: given back
    return None, {"ok": False, "error": "not_queued" if kept_any else NOT_FOUND}


__all__ = ["LANE_JOBS", "lane_of_home", "run_lane"]
