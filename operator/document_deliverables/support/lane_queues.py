"""Every lane's own queue on the seat, by the seat op that reads one of its waiting jobs.

The document queue is its own op (``envelope``). A lane the seat still queues keeps its row here whether or not a
driver takes it (sitting_lanes.py ``LANE_JOBS``): a job of one no driver takes is still found, and ends named
(``kind_not_built:<kind>``), never as a job no queue holds.
"""

from __future__ import annotations

from document_deliverables.support.row_home import LANE_KINDS
from document_deliverables.support.seat_chron import CHRON
from document_deliverables.support.seat_demand import DEMAND
from document_deliverables.support.seat_litigation import LITIGATION
from document_deliverables.support.seat_negotiation import NEGOTIATION
from document_deliverables.support.seat_take import Lane

LANE_QUEUES: dict[str, Lane] = {
    "chron_envelope": CHRON,
    "demand_envelope": DEMAND,
    "negotiation_envelope": NEGOTIATION,
    "litigation_envelope": LITIGATION,
}


def queue_kind(envelope_op: str) -> str:
    """What a job of this queue is called when no driver takes it: the lane's kind, else the lane's own name."""
    lane = envelope_op.removesuffix("_envelope")
    return LANE_KINDS.get(lane, lane)
