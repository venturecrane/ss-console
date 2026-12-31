"""Every kind's own queue on the seat, by the seat op that reads one of its waiting tasks.

The document queue is its own op (``envelope``). A kind of work the seat still queues keeps its row here whether or not
a driver takes it (sitting_lanes.py ``LANE_JOBS``): a task of one no driver takes is still found, and ends named
(``kind_not_built:<kind>``), never as a task no queue holds.
"""

from __future__ import annotations

from workrunner_adapters.row_home import LANE_KINDS
from workrunner_adapters.seat_chron import CHRON
from workrunner_adapters.seat_demand import DEMAND
from workrunner_adapters.seat_litigation import LITIGATION
from workrunner_adapters.seat_negotiation import NEGOTIATION
from workrunner_adapters.seat_take import Lane

LANE_QUEUES: dict[str, Lane] = {
    "chron_envelope": CHRON,
    "demand_envelope": DEMAND,
    "negotiation_envelope": NEGOTIATION,
    "litigation_envelope": LITIGATION,
}


def queue_kind(envelope_op: str) -> str:
    """What a task of this queue is called when no driver takes it: the pack's name for the kind, else the seat's
    own."""
    lane = envelope_op.removesuffix("_envelope")
    return LANE_KINDS.get(lane, lane)
