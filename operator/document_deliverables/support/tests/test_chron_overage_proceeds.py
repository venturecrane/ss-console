"""A seat whose customer.yaml carries ``limits.mode: proceed`` never waits on the page
allowance (the Captain's standing rule for one firm, 2026-12-08): past it, the workspace records the setting's
approval of exactly the pages past the allowance on the seat, once, and the task goes on in the same sitting.
Without the setting it waits for SMD as before. The seat's own side: runners/tasks/tests/
test_medchron_overage_standing.py."""

from __future__ import annotations

import json
import sys
import types
from pathlib import Path

import pytest

from document_deliverables.support.tests.chron_fakes import TASK, ChronSeat, FakeWorker
from document_deliverables.support.tests.test_seat_chron import _run, fake_tools, stand_in_kind  # noqa: F401 - autouse fixtures: the stand-in kind and tools


def _standing(seat: ChronSeat) -> list[dict]:
    return [a for op, a in seat.calls if op == "chron_approve_standing"]


def test_with_the_setting_a_task_past_the_allowance_goes_on_and_the_setting_approves_once(tmp_path: Path) -> None:
    worker = FakeWorker()
    seat = ChronSeat(pages_left=2)
    seat.overage = "proceed"
    assert _run(tmp_path, seat, worker) == "delivered"
    assert _standing(seat) == [{"task": TASK, "need": 3, "pages": 5, "left": 2}]  # 5 pages, 2 left: 3 past
    assert "chron_hold_allowance" not in seat.ops and seat.delivered is not None
    again = ChronSeat(pages_left=2, approved=3)
    again.overage = "proceed"
    assert _run(tmp_path, again, worker) == "already_delivered" and _standing(again) == []


def test_without_the_setting_the_task_waits_for_smd_as_before(tmp_path: Path) -> None:
    seat = ChronSeat(pages_left=2)
    assert _run(tmp_path, seat, FakeWorker()) == "waiting_allowance:5_pages,2_left,0_approved"
    assert _standing(seat) == [] and [a for op, a in seat.calls if op == "chron_hold_allowance"] == [
        {"task": TASK, "pages": 5, "left": 2, "over": 3}
    ]


def test_a_seat_that_refuses_the_standing_approval_leaves_the_task_waiting(tmp_path: Path) -> None:
    """The workspace read the setting, and the seat no longer carries it (an edit since): never on its word."""

    class Refuses(ChronSeat):
        def op_chron_approve_standing(self, task: str, need: int, pages: int, left: int) -> dict:
            return {"ok": False, "error": "approve_standing_refused"}

    seat = Refuses(pages_left=2)
    seat.overage = "proceed"
    assert _run(tmp_path, seat, FakeWorker()) == "waiting_allowance:5_pages,2_left,0_approved"
    assert seat.delivered is None


def test_a_task_within_the_allowance_asks_for_no_approval(tmp_path: Path) -> None:
    seat = ChronSeat(pages_left=100)
    seat.overage = "proceed"
    assert _run(tmp_path, seat, FakeWorker()) == "delivered" and _standing(seat) == []


def test_a_cycle_that_turns_before_filing_is_approved_by_the_setting_and_filed(tmp_path: Path) -> None:
    """The pages fit when read, and the seat's figures shrink before filing (the gate): approved, filed."""
    seat = ChronSeat(pages_left=100)
    seat.overage = "proceed"
    seat.pages_left_later = 2
    assert _run(tmp_path, seat, FakeWorker()) == "delivered"
    assert _standing(seat) == [{"task": TASK, "need": 3, "pages": 5, "left": 2}]
    assert "chron_hold_allowance" not in seat.ops


@pytest.mark.parametrize("overage", [None, "proceed"])
def test_the_seats_facts_carry_the_setting_the_broker_reads(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], overage: str | None
) -> None:
    """The seat's facts read (seat_chron FACTS_SCRIPT, run on the seat) passes the broker's ``overage`` on as the
    limits' ``overage``, "" when the seat carries none: the workspace never proceeds on its own guess."""
    from document_deliverables.seat.calls import seat_chron

    class Broker:
        def __init__(self, socket: str) -> None:
            pass

        def allowance(self, exclude_task_id: str) -> dict:
            return {"cents_used": 0, "remaining": 2, "authored": True, "overage": overage}

        def _request(self, req: dict) -> dict:
            return {"matter": {}}

    class Cfg:
        per_task_cap_usd, monthly_budget_usd = 10.0, 100.0

        def get(self, *_a: str) -> None:
            return None

    client = types.ModuleType("tasks.broker_client")
    client.BrokerClient = Broker  # type: ignore[attr-defined]
    config = types.ModuleType("tasks.medchron.config")
    config.load = lambda _p: Cfg()  # type: ignore[attr-defined]
    medchron = types.ModuleType("tasks.medchron")
    medchron.config = config  # type: ignore[attr-defined]
    for name, mod in {
        "tasks.broker_client": client,
        "tasks.medchron": medchron,
        "tasks.medchron.config": config,
    }.items():
        monkeypatch.setitem(sys.modules, name, mod)
    argv = ["facts", TASK, "m-1", "", str(tmp_path), "sock", str(tmp_path / "requests.db"), ""]
    monkeypatch.setattr(sys, "argv", argv)
    exec(compile(seat_chron.FACTS_SCRIPT, "facts", "exec"), {})  # noqa: S102 - the seat's own script, stubbed seat
    out = json.loads(capsys.readouterr().out.split("@@SEAT@@", 1)[1])
    assert out["limits"]["overage"] == (overage or "")


def _measured(seat: ChronSeat) -> list[dict]:
    return [a for op, a in seat.calls if op == "measures"]


@pytest.mark.parametrize("overage", ["", "proceed"])
def test_every_chronology_puts_its_limits_and_pages_on_its_row(tmp_path: Path, overage: str) -> None:
    """The Captain, 2026-12-08: "track them so we can price/charge for them." Every sitting puts the limits
    the task ran under, as they stood, and the pages it reads on its seat row, with or without the setting."""
    seat = ChronSeat(pages_left=2 if overage else 100, cents_used=300)
    seat.overage = overage
    assert _run(tmp_path, seat, FakeWorker()) == "delivered"
    (got,) = _measured(seat)
    assert (got["work_kind"], got["task"], got["measures"]) == ("medchron", TASK, {"pages": 5})
    left = 2 if overage else 100
    assert got["limits"] == {"cap_cents": 45000, "budget_cents": 175000, "month_cents_used": 300, "pages_left": left}


@pytest.mark.parametrize("overage", ["", "proceed"])
def test_past_the_tasks_cap_a_chronology_goes_on_only_under_the_setting(tmp_path: Path, overage: str) -> None:
    """A cap of nothing: every paid run is past it. The seat's ``limits.mode: proceed`` lets the task go on to its
    delivery (its runner store proceeds); without it the task stops at the cap, as before."""
    seat = ChronSeat(pages_left=100, cap_usd=0.0)
    seat.overage = overage
    end = _run(tmp_path, seat, FakeWorker())
    assert (end == "delivered") is bool(overage), end
