"""A document job the workspace runs puts the cap it ran under on its seat row, and under the seat's
``limits.mode: proceed`` (Captain, 2026-12-08: "we are lifting all of the limits for now. track them so we
can price/charge for them") goes on past that cap to its delivery. The queue file carries the setting;
without it the same job stops at the cap. The fake agent's runs cost $0.50 each (test_rehearse_job.py
``FAKE``); a cap of $0.40 is passed by the first."""

from __future__ import annotations

import os
import sys
from pathlib import Path
from typing import Any

import pytest

from workrunner_adapters import job_measures, seat_job
from workrunner_adapters.tests.test_rehearse_job import FAKE
from workrunner_adapters.tests.test_seat_job import JOB, FakeSeat
from workrunner_adapters.worker_cli import CliWorker


class Seat(FakeSeat):
    def __init__(self, stamp: dict[str, Any]) -> None:
        super().__init__()
        self.stamp = stamp
        self.measured: list[dict[str, Any]] = []

    def __call__(self, op: str, args: dict[str, Any]) -> dict[str, Any]:
        if op == "measures":
            self.ops.append(op)
            self.measured.append(args)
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


@pytest.mark.parametrize("stamp", [{}, {"limits": "proceed"}])
def test_past_the_cap_only_a_stamped_job_is_delivered_and_every_job_puts_its_cap_on_its_row(
    tmp_path: Path, stamp: dict[str, Any]
) -> None:
    seat = Seat(stamp)
    end = _run(tmp_path, seat)
    assert seat.measured == [{"lane": "drafting", "job": JOB, "limits": {"cap_cents": 40}}]
    if stamp:
        assert end == "delivered"
    else:
        assert end != "delivered" and "deliver:confirm" not in seat.ops  # held at the cap, as before


def test_the_stamp_is_read_exactly() -> None:
    assert job_measures.lifted({"limits": "proceed"}) and not job_measures.lifted({"limits": "Proceed"})
    assert not job_measures.lifted({}) and not job_measures.lifted(None)
