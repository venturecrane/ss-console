"""A task the workspace runs puts the cap it ran under on its seat row, and under the seat's ``limits.mode:
proceed`` (Captain, 2026-12-08: "we are lifting all of the limits for now. track them so we can price/charge
for them") goes on past that cap to its delivery. A chronology reads the setting in its facts; without it the
same task stops at the cap."""

from __future__ import annotations

from pathlib import Path

import pytest

from document_deliverables.support import task_measures
from document_deliverables.coordinator import seat_task
from document_deliverables.seat.calls import seat_chron_task
from document_deliverables.support.tests.chron_fakes import ChronSeat, FakeTools, FakeWorker

TASK = "01JCHRONLIMITSINVENTED0000"


@pytest.mark.parametrize("overage", ["", "proceed"])
def test_past_the_cap_only_a_task_told_to_proceed_is_delivered_and_every_task_puts_its_cap_on_its_row(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, overage: str
) -> None:
    monkeypatch.setattr(seat_task, "PACK_KINDS", Path(__file__).parent / "chron_kind")
    monkeypatch.setattr(seat_chron_task.chron_records, "Poppler", FakeTools)
    seat = ChronSeat(cap_usd=0.4)
    seat.overage = overage
    end = seat_task.run_task(TASK, home_root=tmp_path / "workrunner", seat=seat, cap_usd=20.0,
                           make_worker=lambda: FakeWorker(cost=500_000))  # fmt: skip
    (measured,) = [a for op, a in seat.calls if op == "measures"]
    assert (measured["work_kind"], measured["task"], measured["limits"]["cap_cents"]) == ("medchron", TASK, 40)
    delivered = any(op.startswith("chron_deliver") for op, _a in seat.calls)
    assert (end == "delivered", delivered) == (bool(overage), bool(overage)), end


def test_the_stamp_is_read_exactly() -> None:
    assert task_measures.lifted({"limits": "proceed"}) and not task_measures.lifted({"limits": "Proceed"})
    assert not task_measures.lifted({}) and not task_measures.lifted(None)
