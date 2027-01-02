"""A request a pause holds beside one that stopped for a real reason, and beside a seat only its row says is held: the
pause takes nothing from the other, and no model is shown it. Every value is invented."""

from __future__ import annotations

from typing import Any

import pytest

from document_deliverables.coordinator import finish
from document_deliverables.delivery import save
from document_deliverables import supervisor
from document_deliverables.coordinator import take, thread
from document_deliverables.coordinator.record import Record
from document_deliverables.tests.plumbing.fake_seat import ROW, FakeSeat
from document_deliverables.tests.stand import Stand
from document_deliverables.tests.stand import stand as own

__all__ = ["own"]  # the fixture
OTHER = "01" + "Z" * 24


class Reads:
    """What each look asked of the seat, in order with what it started: ``read <row>``, ``start <row>``."""

    def __init__(self, own: Stand) -> None:
        self.did = list[str]()
        own.patch.setattr(finish.Route, "open_seat", staticmethod(lambda _rec: self))
        own.patch.setattr(supervisor, "start", lambda _place, row: self.did.append(f"start {row}"))
        self.seat: FakeSeat = own.seat

    def call(self, op: str, **args: Any) -> dict[str, Any]:
        assert op == "handover_row"
        self.did.append(f"read {args['owed_id']}")
        return self.seat.call(op, **{**args, "owed_id": ROW})


def second(own: Stand, talk: str = "") -> None:
    """Another open request, of the first one's conversation unless ``talk`` names one."""
    (own.home / "inbox" / f"task-monitor-20260105T110000-{OTHER}.md").write_text("Another request.\n")
    home = own.home / "workrunner" / OTHER
    thread.whole(home / take.CONVERSATION, (talk or take.conversation(own.row_home)) + "\n")


@pytest.mark.parametrize("why", ["seat_paused", "seat_error_seat_stop_unread", ""])
def test_a_request_waiting_behind_another_is_read_on_the_seat_at_each_look(
    own: Stand, monkeypatch: pytest.MonkeyPatch, why: str
) -> None:
    """The seat ends a request nobody has read for its deadline. ``why`` "": the first is merely running. FALSIFIER: leave
    the second unread, and a pause of a night gives it to SMD."""
    second(own)
    own.rec.save(step="checker", stopped=why)
    seat = Reads(own)
    if not why:
        monkeypatch.setattr(supervisor, "running", lambda _rec: True)
        monkeypatch.setattr(supervisor, "orders", lambda _place, _lines: {})
    for look in range(1, 4):
        assert supervisor.look(own.place)
        assert seat.did.count(f"read {OTHER}") == look
    assert f"start {OTHER}" not in seat.did and "at" not in Record(own.place, OTHER).state


def test_a_request_with_only_its_reply_left_is_read_before_it_is_begun_again(own: Stand) -> None:
    """Its Coordinator goes straight to the reply, which a paused seat refuses before it looks at the row."""
    save.keep(own.row_home / save.SENT, {"owed_id": ROW, "form": "answer", "files": [], "message": "It is there."})
    own.rec.save(step="finish", stopped="seat_error_seat_paused")
    seat = Reads(own)
    assert supervisor.look(own.place) and seat.did == [f"read {ROW}", f"start {ROW}"]


def test_the_note_about_an_unread_stop_file_says_that_the_task_has_to_end(own: Stand) -> None:
    """A session that takes the note holds the request until it ends that task: so the note never says it goes on alone."""
    own.rec.save(step="checker", stopped="seat_stop_unread")
    seat = Reads(own)
    assert supervisor.look(own.place)
    (note,) = (own.home / "inbox").glob("pending-*-person.md")
    assert "end this task" in note.read_text() and "by itself" not in note.read_text()
    claimed = note.rename(note.with_name("task-20260105T120000-1.md"))
    seat.did.clear()
    assert supervisor.look(own.place) and seat.did == []
    (own.home / "outbox" / claimed.name).write_text("Mended.\n")
    assert supervisor.look(own.place) and seat.did == [f"read {ROW}", f"start {ROW}"]


def test_the_other_request_has_its_restart_and_the_held_one_costs_none(
    own: Stand, monkeypatch: pytest.MonkeyPatch
) -> None:
    """FALSIFIER: show the held one to the Supervisor's agent, and it is paid for and ordered about at every look."""
    second(own, "another-conversation")
    own.rec.save(step="checker", stopped="seat_error_seat_paused")
    Record(own.place, OTHER).save(step="worker", stopped="value_error")
    seat, shown = Reads(own), list[str]()

    def orders(_place: Any, lines: list[str]) -> dict[str, tuple[str, str]]:
        shown.extend(lines)
        return {OTHER: ("RESTART", "")}

    monkeypatch.setattr(supervisor, "orders", orders)
    assert supervisor.look(own.place)
    assert [d for d in seat.did if d.startswith("start")] == [f"start {ROW}", f"start {OTHER}"]
    assert len(shown) == 1 and OTHER in shown[0] and ROW not in shown[0]
    assert own.rec.state["restarts"] == 0 and Record(own.place, OTHER).state["restarts"] == 1


def test_a_request_whose_coordinator_is_at_work_is_not_started_a_second_time(
    own: Stand, monkeypatch: pytest.MonkeyPatch
) -> None:
    own.rec.save(step="checker", stopped="seat_paused")
    started = list[str]()
    monkeypatch.setattr(supervisor, "start", lambda _place, row: started.append(row))
    monkeypatch.setattr(supervisor, "running", lambda _rec: True)
    monkeypatch.setattr(supervisor, "orders", lambda _place, _lines: {})
    assert supervisor.look(own.place) and started == []
