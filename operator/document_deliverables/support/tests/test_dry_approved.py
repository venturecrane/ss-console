"""A dry sitting on a seat released before ``workspace_task approved``: the approved pages supplied, or read
from the approval file; the finish still reads the seat's own approval."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

from document_deliverables.runs.core import store
from document_deliverables.support import dry_sitting, finish_from
from document_deliverables.coordinator import seat_task
from document_deliverables.seat.calls import seat_chron_task
from document_deliverables.support.tests.chron_fakes import TASK, ChronSeat, FakeTools, FakeWorker
from document_deliverables.support.tests.test_dry_sitting import _args

STAND_IN = Path(__file__).parent / "chron_kind"
#: The seat commands a released seat lacks today (runners/tasks/tasks/medchron/workspace_task.py).
NEW_ON_THE_SEAT = {"chron_approved"}


class ReleasedSeat(ChronSeat):
    """A seat whose release has no ``workspace_task approved``: the command fails as on the firm's seat."""

    approval_file = 0

    def op_chron_approved(self, task: str) -> dict[str, Any]:
        return {"ok": False, "error": "seat_unreachable:no_approval_answer_from_the_seat"}

    def op_chron_approval_file(self, task: str) -> dict[str, Any]:
        return {"ok": True, "approved_pages": self.approval_file}


@pytest.fixture(autouse=True)
def stand_in(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(seat_task, "PACK_KINDS", STAND_IN)
    monkeypatch.setattr(seat_chron_task.chron_records, "Poppler", FakeTools)


def _approved_input(out: Path) -> Any:
    st = store.Store(out / "home" / TASK / "state" / "whitcombe" / "state.db")
    return json.loads(st.conn.execute("SELECT inputs_json FROM jobs").fetchone()[0]).get("allowance_approved_pages")


def test_supplied_approved_pages_reach_the_kind_and_no_new_seat_command_is_called(tmp_path: Path) -> None:
    seat = ReleasedSeat(pages_left=2)  # 5 pages, 2 left: the 3 supplied cover it
    line = dry_sitting.run(_args(tmp_path / "dry", approved_pages=3), seat, FakeWorker)
    assert line["ending"] == "delivered" and line["approved_pages_supplied"] == 3
    assert not NEW_ON_THE_SEAT & set(seat.ops)  # every seat call is one a released seat has
    assert set(seat.ops) <= dry_sitting.READ_OPS
    manifest = json.loads((tmp_path / "dry" / dry_sitting.FINISH).read_text())
    assert manifest["approved_pages_supplied"] == 3
    assert _approved_input(tmp_path / "dry") == 3  # the kind was given them as the seat's read would
    assert "supplied" in (tmp_path / "dry" / "dry-fallbacks.log").read_text()


def test_without_the_option_a_released_seat_is_read_through_the_approval_file(tmp_path: Path) -> None:
    seat = ReleasedSeat(pages_left=2)
    seat.approval_file = 3
    line = dry_sitting.run(_args(tmp_path / "dry"), seat, FakeWorker)
    assert line["ending"] == "delivered" and "approved_pages_supplied" not in line
    assert _approved_input(tmp_path / "dry") == 3  # the approval file's pages, as the seat's read would give
    assert seat.ops.count("chron_approval_file") >= 1
    assert "approval file" in (tmp_path / "dry" / "dry-fallbacks.log").read_text()


def test_the_finish_reads_the_seats_own_approval_whatever_was_supplied(tmp_path: Path) -> None:
    out = tmp_path / "dry"
    assert (
        dry_sitting.run(_args(out, approved_pages=3), ReleasedSeat(pages_left=2), FakeWorker)["ending"] == "delivered"
    )
    unapproved = ChronSeat(pages_left=2)  # the seat itself has approved nothing
    end = finish_from.finish(TASK, out=out, home_root=tmp_path / "workrunner", seat=unapproved)
    assert end == "waiting_allowance:5_pages,2_left,0_approved"
    assert "file" not in unapproved.ops and unapproved.delivered is None
    approved = ChronSeat(pages_left=2, approved=3)
    assert finish_from.finish(TASK, out=out, home_root=tmp_path / "workrunner", seat=approved) == "delivered"
