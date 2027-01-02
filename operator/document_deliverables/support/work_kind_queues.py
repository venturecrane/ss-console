"""Every kind's own queue on the seat, by the seat op that reads one of its waiting tasks.

The document queue is its own op (``envelope``). A kind of work the seat still queues keeps its row here whether or not
a driver takes it (sitting_work_kinds.py ``LANE_JOBS``): a task of one no driver takes is still found, and ends named
(``kind_not_built:<kind>``), never as a task no queue holds.
"""

from __future__ import annotations

from document_deliverables.support.row_home import TASK_KINDS
from document_deliverables.seat.calls.seat_chron import CHRON
from document_deliverables.seat.calls.seat_demand import DEMAND
from document_deliverables.seat.calls.seat_litigation import LITIGATION
from document_deliverables.seat.calls.seat_negotiation import NEGOTIATION
from document_deliverables.seat.calls.seat_take import WorkKind

WORK_KIND_QUEUES: dict[str, WorkKind] = {
    "chron_envelope": CHRON,
    "demand_envelope": DEMAND,
    "negotiation_envelope": NEGOTIATION,
    "litigation_envelope": LITIGATION,
}


def queue_kind(envelope_op: str) -> str:
    """What a task of this queue is called when no driver takes it: the pack's name for the kind, else the seat's
    own."""
    work_kind = envelope_op.removesuffix("_envelope")
    return TASK_KINDS.get(work_kind, work_kind)
