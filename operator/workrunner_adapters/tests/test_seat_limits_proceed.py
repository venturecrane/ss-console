"""A document job the workspace runs, under the seat's ``limits: proceed`` (Captain, 2026-12-08: "we are
lifting all of the limits for now. track them so we can price/charge for them"). The queue file carries the
setting; past the job's cost cap the job goes on to its delivery, and what it went past is recorded on the
seat. Without the setting the same job stops at the cap and nothing is recorded. The fake agent's runs cost
$0.50 each (test_rehearse_job.py ``FAKE``); a cap of $0.40 is passed by the first."""

from __future__ import annotations

import os
import sys
from pathlib import Path
from typing import Any

from workrunner_adapters import limits_crossed, seat_job
from workrunner_adapters.tests.test_rehearse_job import FAKE
from workrunner_adapters.tests.test_seat_job import JOB, FakeSeat
from workrunner_adapters.worker_cli import CliWorker


class Seat(FakeSeat):
    def __init__(self, stamp: dict[str, Any]) -> None:
        super().__init__()
        self.stamp = stamp
        self.crossed: list[dict[str, Any]] = []

    def __call__(self, op: str, args: dict[str, Any]) -> dict[str, Any]:
        if op == "crossed":
            self.ops.append(op)
            self.crossed.append(args)
            return {"ok": True, "written": True}
        got = super().__call__(op, args)
        if op == "envelope":
            got["job"] |= self.stamp
        return got


def _run(tmp: Path, seat: Seat) -> str:
    (tmp / "fake.py").write_text(FAKE)
    os.environ["FAKE_MODE"] = "ok"
    try:
        return seat_job.run_job(
            JOB,
            home_root=tmp / "workrunner",
            seat=seat,
            make_worker=lambda: CliWorker(f"{sys.executable} {tmp / 'fake.py'} {tmp}"),
            cap_usd=0.4,
        )
    finally:
        del os.environ["FAKE_MODE"]


def test_past_the_cap_a_stamped_job_is_delivered_and_what_it_passed_is_recorded(tmp_path: Path) -> None:
    seat = Seat({"limits": "proceed"})
    assert _run(tmp_path, seat) == "delivered"
    (got,) = seat.crossed
    assert (got["lane"], got["job"]) == ("drafting", JOB)
    assert got["figures"]["cents"] == 100 and got["figures"]["cents_over_cap"] == 60


def test_without_the_setting_the_job_stops_at_the_cap_and_nothing_is_recorded(tmp_path: Path) -> None:
    seat = Seat({})
    assert _run(tmp_path, seat) != "delivered"  # held at the cap (the cost question), as before
    assert seat.crossed == [] and "deliver:confirm" not in seat.ops


def test_a_job_within_its_limits_records_nothing() -> None:
    got = limits_crossed.figures(300_000, cap_micros=400_000, month_left_micros=None)
    assert limits_crossed.report(lambda op, args: {"ok": True}, "drafting", JOB, got) is None
    assert limits_crossed.lifted({"limits": "proceed"}) and not limits_crossed.lifted({"limits": "Proceed"})
