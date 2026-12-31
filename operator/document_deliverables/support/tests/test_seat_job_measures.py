"""A job the workspace runs puts the cap it ran under on its seat row, and under the seat's ``limits.mode:
proceed`` (Captain, 2026-12-08: "we are lifting all of the limits for now. track them so we can price/charge
for them") goes on past that cap to its delivery. A chronology reads the setting in its facts; without it the
same job stops at the cap."""

from __future__ import annotations

from pathlib import Path

import pytest

from document_deliverables.support import job_measures, seat_chron_job, seat_job
from document_deliverables.support.tests.chron_fakes import ChronSeat, FakeTools, FakeWorker

JOB = "01JCHRONLIMITSINVENTED0000"


@pytest.mark.parametrize("overage", ["", "proceed"])
def test_past_the_cap_only_a_job_told_to_proceed_is_delivered_and_every_job_puts_its_cap_on_its_row(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, overage: str
) -> None:
    monkeypatch.setattr(seat_job, "PACK_KINDS", Path(__file__).parent / "chron_kind")
    monkeypatch.setattr(seat_chron_job.chron_records, "Poppler", FakeTools)
    seat = ChronSeat(cap_usd=0.4)
    seat.overage = overage
    end = seat_job.run_job(JOB, home_root=tmp_path / "workrunner", seat=seat, cap_usd=20.0,
                           make_worker=lambda: FakeWorker(cost=500_000))  # fmt: skip
    (measured,) = [a for op, a in seat.calls if op == "measures"]
    assert (measured["lane"], measured["job"], measured["limits"]["cap_cents"]) == ("medchron", JOB, 40)
    delivered = any(op.startswith("chron_deliver") for op, _a in seat.calls)
    assert (end == "delivered", delivered) == (bool(overage), bool(overage)), end


def test_the_stamp_is_read_exactly() -> None:
    assert job_measures.lifted({"limits": "proceed"}) and not job_measures.lifted({"limits": "Proceed"})
    assert not job_measures.lifted({}) and not job_measures.lifted(None)
