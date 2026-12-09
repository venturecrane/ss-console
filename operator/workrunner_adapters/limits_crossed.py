"""The workspace route's half of the seat's ``limits: proceed`` (Captain, 2026-12-08: "we are lifting all of
the limits for now. track them so we can price/charge for them").

The broker writes ``limits: proceed`` into the queue file of every job it queues while the seat's customer.yaml
says so (workspace_broker/limit_crossings.py); the chronology reads the same setting in its facts
(``overage``). For such a job a sitting turns the runner's store to proceed (``spend.set_proceed``): no
reservation is refused for the job's cap or the month's allowance. When the sitting ends, what the job has
spent so far is priced against its limits as they stood and every limit it went past is recorded on the seat
(``seat("crossed", ...)``: the broker's ``limits_crossed_record``, by ``jobs.limit_report``): cents over the
per-job cap, cents over what was left of the month's budget, pages over the cycle allowance. The broker keeps
the larger of each figure, so a job reported again at a later sitting never counts twice.

A job without the setting is untouched: the store binds every limit and nothing is reported.
"""

from __future__ import annotations

import math
import time
from typing import Any, Callable

from workrunner.core import spend, store

#: The queue file's key and its one value (workspace_broker/limit_crossings.py ``STAMP``).
KEY = "limits"
PROCEED = "proceed"

SeatCall = Callable[[str, dict[str, Any]], dict[str, Any]]


def lifted(envelope: dict[str, Any] | None) -> bool:
    """True when a job's queue file carries the seat's ``limits: proceed``."""
    return isinstance(envelope, dict) and envelope.get(KEY) == PROCEED


def _cents(micros: int) -> int:
    return math.ceil(max(int(micros), 0) / 10_000)


def figures(
    spent_micros: int, *, cap_micros: int, month_left_micros: int | None, pages: int = 0, pages_left: int | None = None
) -> dict[str, int]:
    """What a job that spent ``spent_micros`` went past, against its limits as they stood, in cents and pages."""
    over_month = 0
    if month_left_micros is not None:
        over_month = min(spent_micros, spent_micros - max(month_left_micros, 0))
    return {
        "pages": max(int(pages), 0),
        "cents": _cents(spent_micros),
        "pages_over": max(0, int(pages) - max(int(pages_left), 0)) if pages_left is not None else 0,
        "cents_over_cap": _cents(spent_micros - cap_micros),
        "cents_over_month": _cents(over_month),
    }


def of_store(st: store.Store, run_job: int) -> dict[str, int]:
    """One runner store's job: its spend, and what it went past under the store's own cap and allowance."""
    crossed = spend.crossed(st.conn, run_job)
    spent = spend.spend_of(st.conn, run_job)
    return {
        "pages": 0,
        "cents": _cents(spent),
        "pages_over": 0,
        "cents_over_cap": _cents(crossed["over_cap_micros"]),
        "cents_over_month": _cents(crossed["over_month_micros"]),
    }


def report(
    seat: SeatCall, lane: str, job_id: str, got: dict[str, int], month: str | None = None
) -> dict[str, Any] | None:
    """Record what the job went past on the seat; None when it went past nothing (nothing is sent)."""
    if not any(got.get(k, 0) > 0 for k in ("pages_over", "cents_over_cap", "cents_over_month")):
        return None
    when = month or time.strftime("%Y-%m")
    return seat("crossed", {"lane": lane, "job": job_id, "month": when, "figures": dict(got)})
