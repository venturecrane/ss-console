"""The seat's demand queue, read from the firm's workspace.

One seat op, mixed into RealSeat (seat_calls.py): ``demand_envelope``, the waiting demand's envelope, root
(``<DEMAND_QUEUE>/<task>.json``, written by the broker), or the copy its task dir keeps. A demand waiting on a seat
is found by it and ends named (seat_task.py ``kind_not_built``), never as a task no queue holds. No workspace takes
one: a demand is handed over as it arrives. The commands that took one were removed 2026-12-31.
"""

from __future__ import annotations

from typing import Any

from document_deliverables.seat.calls.seat_take import TakeOps, WorkKind

DEMAND = WorkKind(queue="DEMAND_QUEUE", task_dir="{TASKS_RUN}/demand-tasks/{task}/envelope.json")
#: The op below only reads the seat.
DEMAND_READS = frozenset({"demand_envelope"})


class DemandOps(TakeOps):
    """The demand queue's read, for RealSeat."""

    def op_demand_envelope(self, task: str) -> dict[str, Any]:
        return self.work_kind_envelope(DEMAND, task)


__all__ = ["DEMAND", "DEMAND_READS", "DemandOps"]
