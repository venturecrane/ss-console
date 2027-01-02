"""What the seat's row can say to the workspace, and what a held request looks like from outside. A word in the row's
``seat_paused`` that no code here names is a hold like the named ones; no other answer of the seat becomes one. A held
request is listed by its hold, begun again at every look, and finished once when the hold is over.

Every value is invented."""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any

import pytest

from bin.lib import work_health_workspace_eight as triage
from document_deliverables.coordinator import record
from document_deliverables.coordinator.finish import Route
from document_deliverables.plumbing import AWAITING, PAUSED
from document_deliverables.tests.plumbing.fake_seat import ROW
from document_deliverables.tests.stand import Stand
from document_deliverables.tests.stand import stand as own
from document_deliverables.tests.test_seat_pause_lot_c import Door, Looks, door, smd_told

__all__ = ["door", "own"]  # the fixtures
NAMED = sorted(PAUSED - {"seat_held", AWAITING})  # the last is in test_awaiting_approval.py
CLIENTS = "seat_paused"


class Says(Door):
    """The fake seat, whose row is answered as told: these keys in a good row, or this refusal."""

    def __init__(self, own: Stand, **row: Any) -> None:
        super().__init__(own.seat)
        self.row, self.refusal = row, ""

    def call(self, op: str, **args: Any) -> dict[str, Any]:
        if op != "handover_row":
            return super().call(op, **args)
        if self.refusal:
            return {"ok": False, "error": self.refusal}
        got = super().call(op, **args)
        got["row"].update(self.row)
        return got


def listed(own: Stand) -> str:
    """How the list says the request stands, read as the hourly triage reads it."""
    reading = triage.parse("\n".join(record.listed(own.place)))
    assert reading is not None and reading["refused"] == 0
    (got,) = reading["requests"]
    return str(got["how"])


def test_the_list_told_no_repo_reads_the_one_its_code_is_in(monkeypatch: pytest.MonkeyPatch) -> None:
    """SMD's hourly check names none. FALSIFIER: count the folders from a module that moved one deeper."""
    asked: list[record.Place] = []
    monkeypatch.setattr(record, "listed", lambda place: asked.append(place) or [])
    assert record.main([]) == 0
    assert (asked[0].repo / "operator" / "document_deliverables" / "supervisor.py").is_file()


# -- every code the row's reading gives --------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("row", "code"),
    [({"seat_paused": word}, word) for word in NAMED]
    + [
        ({"seat_paused": "seat_word_of_next_year"}, "seat_held"),
        ({"seat_paused": "seat_turn_open"}, "seat_held"),  # in this field any word at all is a hold
        ({"seat_paused": "timeout_expired"}, "seat_held"),
        ({"seat_paused": "already_delivered"}, "seat_held"),
        ({"seat_paused": "seat_word_of_next_year", "seat_turn_open": True}, "seat_held"),
        ({"seat_paused": CLIENTS, "seat_turn_open": True}, CLIENTS),
        ({"seat_turn_open": True}, "seat_turn_open"),
        ({"seat_turn_open": "seat_word_of_next_year"}, "ok"),
        ({"seat_paused": ""}, "ok"),
        ({}, "ok"),
    ],
)
def test_only_the_pause_fields_own_word_is_made_a_hold(own: Stand, row: dict[str, Any], code: str) -> None:
    assert Route(own.rec, Says(own, **row)).ours() == code


@pytest.mark.parametrize(
    ("refusal", "code"),
    [
        ("already_delivered", "handover_row_already_delivered"),
        ("not_the_workspaces", "handover_row_not_the_workspaces"),
        ("no_such_row", "handover_row_no_such_row"),
        ("bad_id", "handover_row_bad_id"),
        ("seat_word_of_next_year", "handover_row_seat_word_of_next_year"),
        ("seat_unreachable:nothing_placed", "seat_error_seat_unreachable:nothing_placed"),
        ("timeout_expired", "seat_error_timeout_expired"),
        ("matter_unread", "seat_error_matter_unread"),
        ("seat_paused", "seat_error_seat_paused"),
    ],
)
def test_what_the_seat_refuses_the_row_with_is_as_it_was(own: Stand, refusal: str, code: str) -> None:
    seat = Says(own)
    seat.refusal = refusal
    assert Route(own.rec, seat).ours() == code


def test_a_row_a_person_took_and_one_with_no_task_are_as_they_were(own: Stand) -> None:
    seat = Says(own, seat_paused="seat_word_of_next_year")
    (own.home / "work" / "one" / "seat" / ROW).mkdir(parents=True)
    assert Route(own.rec, seat).ours() == "finish_held_by_person"
    for task in (own.home / "inbox").glob("*monitor-*"):
        task.unlink()
    assert Route(own.rec, seat).ours() == "handover_row_not_the_workspaces"


def test_a_refusal_no_code_names_still_ends_with_smd(own: Stand) -> None:
    """FALSIFIER: make a hold of any code not known, and a request the seat will never give waits without end."""
    own.makes()
    own.door = seat = Says(own)
    seat.refusal = "seat_word_of_next_year"
    assert own.go() == "person:handover_row_seat_word_of_next_year"
    assert own.place.open_rows() == [] and own.steps() == [] and own.replies() == []


def test_a_seat_turn_that_stays_open_is_still_the_supervisors_to_judge(own: Stand) -> None:
    own.makes()
    own.door = seat = Says(own, seat_turn_open=True)
    looks = Looks(own, seat)
    assert looks.look() == "stopped:seat_turn_open" and listed(own) == "open"
    assert looks.look() == "stopped:seat_turn_open" and own.rec.state["restarts"] == 1 and len(looks.shown) == 1
    looks.look()
    assert len(smd_told(own)) == 1 and own.place.open_rows() == []


# -- a held request, look after look ------------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("where", "word"),
    [("checker", word) for word in [*NAMED, "seat_word_of_next_year"]] + [("handover_deliver", word) for word in NAMED],
)
def test_a_held_request_is_listed_by_its_hold_and_still_finished_once(
    own: Stand, door: Door, word: str, where: str
) -> None:
    """The real look, Coordinator and list. FALSIFIER: take ``stopped:`` for an ending anywhere on the way, and it is not
    begun again, or is begun twice."""
    code = word if word in PAUSED else "seat_held"
    own.makes()
    if where == "checker":
        own.does[where] = lambda: door.pause(word)
    else:
        door.after["send_file"] = lambda: door.pause(word)
    looks = Looks(own, door)
    for n in range(1, 6):
        ending = looks.look()  # refused at the row, or at the reply itself: the triage reads both as the one hold
        assert ending in (f"stopped:{code}", f"stopped:seat_error_{code}") and looks.started == n
        assert listed(own) == ending and own.place.open_rows() == [ROW]
    saved = own.sent()
    assert saved == ([] if where == "checker" else ["send_file"]) and own.replies() == []
    told = smd_told(own)
    assert len(told) == (word != CLIENTS) and all(f"Ending: {code}\n" in t for t in told)
    door.resume()
    ends = [looks.look() for _ in range(3)]
    assert ends == ["filed", "", ""] and looks.started == 6 and listed(own) == "filed"
    assert own.sent() == ["send_file"] and own.seat.repeated() == [] and own.replies() == ["It is there."]
    assert own.steps() == ["lead", "worker", "checker"] and looks.shown == [] and own.rec.state["restarts"] == 0
    assert smd_told(own) == told


def test_a_word_no_code_names_met_first_at_the_reply_is_smds_as_before(own: Stand, door: Door) -> None:
    """The row was clean at its last read, so the word is a refusal's and not the pause field's. Nothing goes twice."""
    own.makes()
    door.before["handover_deliver"] = lambda: door.pause("seat_word_of_next_year")
    assert own.go() == "person:save_refused_seat_word_of_next_year"
    assert own.sent() == ["send_file"] and own.replies() == [] and len(smd_told(own)) == 1


def test_the_triage_says_of_a_held_request_what_to_mend(own: Stand, door: Door) -> None:
    own.makes()
    door.pause("seat_word_of_next_year")
    Looks(own, door).look()
    ws = {"app": "ops-one", "seat": "one", "slug": "one"}
    reading = {"eight": triage.parse("\n".join(record.listed(own.place)))}
    (it,) = triage.items(ws, reading, datetime.now(timezone.utc))
    assert it.kind == triage.STALLED_KIND and "(seat_held)" in it.what and "Mend the seat" in it.todo


@pytest.mark.parametrize("stop", ["value_error", "seat_error_timeout_expired", "", None, 7])
def test_an_open_request_stopped_by_anything_else_is_listed_as_open(own: Stand, stop: Any) -> None:
    own.rec.save(stopped=stop)
    assert listed(own) == "open"


def test_a_closed_request_is_listed_by_its_ending_whatever_stopped_it_before(own: Stand) -> None:
    own.rec.save(stopped=CLIENTS)
    own.rec.close("person:still_wrong")
    assert listed(own) == "person:still_wrong"
