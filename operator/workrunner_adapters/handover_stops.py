"""Row g of the hand-over (docs/plans/job-runner/workspace-handoff.md, section 1): a workspace RECIPE job that
ended on one of its kind's own stops marked ``handover = true`` in its kind.toml opens a hand-over row on the
seat (seat_handover ``handover_stop_open``), when the seat has ``job_stopped`` on.

Never a runner stop code (the runner's codes are not a kind's ``[stops]``), and never a job of the general kind
``as_asked``: a hand-over never hands over again (the seat refuses it too, workspace_broker/handover_return.py).
The seat job is left as it is: SMD is told through the claim's held mail, as today, and the row is the
workspace's next.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from workrunner.core.registry import Registry
from workrunner_adapters.seat_calls import SeatCall

GENERAL = "as_asked"


def declared(kinds_dir: Path, kind: str) -> tuple[str, ...]:
    """The stops ``kind`` hands over, as its kind.toml declares them; () for the general kind or none."""
    if kind == GENERAL:
        return ()
    found = Registry([kinds_dir]).get(kind)
    return found.decl.handover_stops if found is not None else ()


def open_if_declared(seat: SeatCall, kinds_dir: Path, kind: str, job: dict[str, Any], end: str) -> bool:
    """For a runner ending ``help_<stop>`` on a declared stop: ask the seat to open the row. True when opened."""
    stop = end.removeprefix("help_") if end.startswith("help_") else ""
    if not stop or stop not in declared(kinds_dir, kind):
        return False
    record = {
        "job_id": str(job.get("job_id") or ""),
        "kind": kind,
        "stop_code": stop,
        "request_ref": str(job.get("request_ref") or job.get("message_ref") or ""),
        "matter_number": str(job.get("matter_number") or ""),
        "handover": True,
    }
    got = seat("handover_stop_open", {"record": record})
    return bool(got.get("ok") and got.get("opened"))


__all__ = ["declared", "open_if_declared"]
