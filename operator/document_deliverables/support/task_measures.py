"""The workspace route's half of every job's measurements and limits (workspace_broker/task_measures.py).

For every job a sitting runs, whatever its ending: the limits it ran under (the per-job cap; for a
chronology also the month's budget and what was spent of it, and the cycle's pages left) and what it
measured that its seat row does not hold (a chronology's pages) are put on the job's row on the seat
(``seat("measures", ...)``: the broker's ``job_measures_record``, by ``python -m tasks.task_measures``). Its
cost reaches the row with its delivery, as today. The seat's read derives what a job went past.

The broker writes ``limits: proceed`` into the queue file of every job it queues while the seat's
customer.yaml sets ``limits.mode: proceed``; the chronology reads the same setting in its facts. For such a
job the sitting turns the runner's store to proceed (``spend.set_proceed``): no reservation is refused for
the job's cap or the month's allowance.
"""

from __future__ import annotations

from typing import Any, Callable

#: The queue file's key and its one value (workspace_broker/task_measures.py ``STAMP``).
KEY = "limits"
PROCEED = "proceed"

SeatCall = Callable[[str, dict[str, Any]], dict[str, Any]]


def lifted(envelope: dict[str, Any] | None) -> bool:
    """True when a job's queue file carries the seat's ``limits: proceed``."""
    return isinstance(envelope, dict) and envelope.get(KEY) == PROCEED


def cents(usd: float) -> int:
    return int(round(float(usd) * 100))


def report(
    seat: SeatCall, work_kind: str, task_id: str, *, limits: dict[str, int], measures: dict[str, int] | None = None
) -> dict[str, Any]:
    """Put the job's limits (and any measurements) on its seat row."""
    args: dict[str, Any] = {"work_kind": work_kind, "task": task_id, "limits": dict(limits)}
    if measures:
        args["measures"] = dict(measures)
    return seat("measures", args)


def chronology_limits(limits: dict[str, Any]) -> dict[str, int]:
    """A chronology's limits as its facts carry them, in cents and pages."""
    return {
        "cap_cents": cents(limits["cap_usd"]),
        "budget_cents": cents(limits["monthly_budget_usd"]),
        "month_cents_used": int(limits["month_cents_used"]),
        "pages_left": int(limits["pages_left"]),
    }
