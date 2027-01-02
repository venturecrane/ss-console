"""A request in the firm's workspace while the client has the Operator paused: it waits where it stands, nothing more is
saved or said, and once they resume it is finished, each file saved once and one reply sent.

The whole request over the fake seat, through :class:`Door`, which answers as the seat answers under a pause. Names the
builder conforms to:

* the seat's row carries the word inside it, ``row["seat_paused"]``: ``seat_paused`` or ``seat_stop_unread``, absent when
  nothing holds (runners/tasks/tests/test_handed_seat_pause_lot_b.py), and is still a good answer;
* a stage, and a delivery with a reply, are refused with that word; a save is refused with ``seat_paused`` always, since
  the connector's one refusal says only that; all of them prove nothing was sent (``plumbing.NOTHING_SENT``);
* the Coordinator stops as it does for ``seat_turn_open``, ``stopped:<word>`` or ``stopped:seat_error_<word>``, and never
  waits without end; it is never SMD's (``person:``) and never the Worker's to fix.

THE LAST PART IS MORE THAN THE PLAN BUDGETS: ``seat_turn_open``'s own path ends with SMD after two stops, so a pause of
an hour or more would close the request. The hold has to be the Supervisor's too, in code.

Every value is invented."""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

import pytest

from document_deliverables.coordinator import finish
from document_deliverables.delivery import save
from document_deliverables import supervisor
from document_deliverables.plumbing import NOTHING_SENT
from document_deliverables.coordinator import take
from document_deliverables.tests.plumbing.fake_seat import MATTER, QUIET_FORMS, ROW, FakeSeat, sha
from document_deliverables.tests.stand import Stand
from document_deliverables.tests.stand import stand as own
from document_deliverables.tests.test_attach import carried, sends
from document_deliverables.tests.test_strip import word

__all__ = ["own"]  # the fixture
PAUSED, UNREAD = "seat_paused", "seat_stop_unread"
SAVES = ("make_folder", "send_file", "send_version")
words = pytest.mark.parametrize("why", [PAUSED, UNREAD])


class Door:
    """The fake seat behind the seat's own pause. ``why`` is the word it holds with, "" for a seat nobody paused.
    ``before`` and ``after``: what happens as the next call of an op is asked, and once it was answered."""

    def __init__(self, seat: FakeSeat) -> None:
        self.seat, self.why = seat, ""
        self.before: dict[str, Callable[[], None]] = {}
        self.after: dict[str, Callable[[], None]] = {}

    def pause(self, why: str = PAUSED) -> None:
        self.why = why

    def resume(self) -> None:
        self.why = ""

    def call(self, op: str, **args: Any) -> dict[str, Any]:
        self.before.pop(op, lambda: None)()
        got = self._held(op, args) or self.seat.call(op, **args)
        if op == "handover_row" and got["ok"] and self.why:
            got["row"]["seat_paused"] = self.why
        self.after.pop(op, lambda: None)()
        return got

    def _held(self, op: str, args: dict[str, Any]) -> dict[str, Any] | None:
        if not self.why:
            return None
        if op in SAVES:
            return {"ok": False, "error": PAUSED}
        loud = op == "handover_deliver" and args["record"]["form"] not in QUIET_FORMS
        return {"ok": False, "error": self.why} if op == "handover_stage" or loud else None


@pytest.fixture
def door(own: Stand) -> Door:
    own.door = Door(own.seat)
    return own.door


def held(own: Stand, why: str = PAUSED) -> None:
    """One try of the Coordinator, that waits for the seat: nothing sent to the client, nothing given to SMD."""
    said = len(own.seat.replies)
    how = own.go()
    assert how in (f"stopped:{why}", f"stopped:seat_error_{why}")
    assert len(own.seat.replies) == said and smd_told(own) == [] and own.place.open_rows() == [ROW]


def smd_told(own: Stand) -> list[str]:
    return [p.read_text() for p in (own.home / "inbox").glob(f"pending-*-{ROW}-person.md")]


def asked(own: Stand, op: str) -> int:
    return [c.op for c in own.seat.calls].count(op)


# -- held before any agent's step --------------------------------------------------------------------------------------


@words
def test_a_request_that_comes_while_paused_starts_no_agent(own: Stand, door: Door, why: str) -> None:
    own.makes()
    door.pause(why)
    held(own, why)
    assert own.steps() == [] and not asked(own, "handover_mail")
    door.resume()
    assert own.go() == "filed" and own.replies() == ["It is there."] and own.sent() == ["send_file"]


def test_a_request_handed_over_while_paused_is_still_taken(own: Stand, door: Door) -> None:
    """FALSIFIER: answer the row with a refusal, and the take ends ``handover_row_seat_paused``: nobody has it."""
    door.pause()
    assert take.take(door, own.row_home, own.settings) == take.TAKEN


@words
def test_paused_while_it_is_checked_it_is_finished_after_with_no_step_made_twice(
    own: Stand, door: Door, why: str
) -> None:
    own.makes()
    own.does["checker"] = lambda: door.pause(why)
    held(own, why)
    assert own.sent() == [] and not asked(own, "handover_stage")
    door.resume()
    assert own.go() == "filed" and own.steps() == ["lead", "worker", "checker"]
    assert own.sent() == ["send_file"] and own.replies() == ["It is there."]


def test_paused_while_the_work_is_made_the_check_waits(own: Stand, door: Door) -> None:
    def works() -> None:
        own.back("new_document", "It is there.", {"path": own.work(), "folder_name": "Work"})
        door.pause()

    own.does["worker"] = works
    held(own)
    assert own.steps() == ["lead", "worker"]
    door.resume()
    assert own.go() == "filed" and own.steps() == ["lead", "worker", "checker"]


# -- paused between two acts of the finish -----------------------------------------------------------------------------


def two_files(own: Stand) -> None:
    own.does["worker"] = lambda: own.back(
        "new_document",
        "Both are there.",
        {"path": own.work("One.docx", "The first."), "folder_name": "Work"},
        {"path": own.work("Two.docx", "The second."), "folder_name": "Work"},
    )


def test_paused_between_two_saves_only_the_unsaved_file_is_saved_after(own: Stand, door: Door) -> None:
    two_files(own)
    door.after["send_file"] = door.pause
    held(own)
    held(own)
    assert [f["name"] for f in own.seat.files()] == ["One.docx"]
    door.resume()
    assert own.go() == "filed" and own.replies() == ["Both are there."]
    assert [f["name"] for f in own.seat.files()] == ["One.docx", "Two.docx"] and own.seat.repeated() == []


@pytest.mark.parametrize("op", ["make_folder", "send_file", "send_version"])
def test_a_save_the_pause_refused_is_made_once_after(own: Stand, door: Door, op: str) -> None:
    """The row was not paused, and the pause lands on the save itself. FALSIFIER: take the refusal for one that may have
    landed, and the workspace waits for a file nobody sent; take it for the seat's last word, and SMD gets it."""
    if op == "send_version":
        own.revises(fid=own.seat.add_file("Theirs v2.docx", word("Theirs.")))
    else:
        own.makes(folder="Fresh" if op == "make_folder" else "Work")
    door.before[op] = door.pause
    held(own)
    assert own.sent() == [] and not save.began(own.row_home)
    door.resume()
    assert own.go() == "filed" and own.sent().count(op) == 1 and own.seat.repeated() == []
    assert len(own.replies()) == 1 and own.steps() == ["lead", "worker", "checker"]


def test_paused_between_a_new_folder_and_its_file_the_folder_is_used_after(own: Stand, door: Door) -> None:
    own.makes(folder="Fresh")
    door.after["make_folder"] = door.pause
    held(own)
    assert own.sent() == ["make_folder"] and own.seat.files() == []
    door.resume()
    assert own.go() == "filed" and own.sent() == ["make_folder", "send_file"]


@words
def test_paused_after_the_save_there_is_one_reply_and_no_second_save(own: Stand, door: Door, why: str) -> None:
    own.makes()
    door.before["handover_deliver"] = lambda: door.pause(why)
    held(own, why)
    held(own, why)
    assert own.sent() == ["send_file"] and (own.row_home / save.SENT).is_file()
    door.resume()
    assert own.go() == "filed" and own.replies() == ["It is there."] and own.sent() == ["send_file"]
    assert own.go() == "filed" and len(own.replies()) == 1


def test_three_papers_paused_before_the_reply_go_in_one_email_after(own: Stand, door: Door) -> None:
    fids = [own.seat.add_file(f"Paper {n}.pdf", f"%PDF- {n}".encode()) for n in range(3)]
    sends(own, *fids)
    door.before["handover_deliver"] = door.pause
    held(own)
    door.resume()
    assert own.go() == "filed" and [fid for fid, _pages in carried(own)] == fids
    assert len(own.seat.replies) == 1 and own.sent() == []


def test_paused_as_the_delivery_is_read_back_the_email_waits(own: Stand, door: Door) -> None:
    """The seat's second look: the row is closed, and its reply did not go."""
    own.makes()
    own.seat.reply_outcomes = ["failed"]
    door.after["handover_deliver"] = door.pause
    how = own.go()
    assert how.startswith("stopped:") and own.replies() == [] and smd_told(own) == []
    held(own)
    door.resume()
    assert own.go() == "filed" and own.replies() == ["It is there."] and own.sent() == ["send_file"]


# -- the client works on during the pause ------------------------------------------------------------------------------


def test_a_file_the_client_edits_during_the_pause_is_never_written_over(own: Stand, door: Door) -> None:
    fid, newer = own.seat.add_file("Theirs v2.docx", word("Theirs.")), word("Theirs, edited.")
    own.revises(fid=fid)
    own.does["checker"] = door.pause
    held(own)
    own.seat.matters[MATTER]["files"][fid].update(data=newer, version=2)
    door.resume()

    def again() -> None:
        assert own.seat.files()[0]["sha256"] == sha(newer) and own.fetch(fid).read_bytes() == newer
        own.back("revision", "It is changed.", {"path": own.work(words="Edited, and ours."), "file_id": fid})

    own.does["fix refused"] = again
    assert own.go() == "filed" and own.sent() == ["send_version"] and own.replies() == ["It is changed."]


def test_a_second_file_edited_after_the_first_was_saved_is_smds_and_kept_as_theirs(own: Stand, door: Door) -> None:
    """As today for any stop between two saves: nothing of theirs is lost, and SMD finishes it."""
    one, two = (own.seat.add_file(f"{n}.docx", word(n)) for n in ("One", "Two"))
    newer = word("Two, edited.")

    def works() -> None:
        own.fetch(one)
        own.fetch(two)
        made = [{"path": own.work(f"{n}.docx", f"{n}, ours."), "file_id": f} for n, f in (("One", one), ("Two", two))]
        own.back("revision", "Both are changed.", *made)

    own.does["worker"] = works
    door.after["send_version"] = door.pause
    held(own)
    own.seat.matters[MATTER]["files"][two].update(data=newer, version=2)
    door.resume()
    assert own.smds() == "client_changed_a_file_after_part_was_saved"
    assert own.seat.matters[MATTER]["files"][two]["data"] == newer and own.sent() == ["send_version"]


def test_an_email_written_during_the_pause_is_read_before_anything_is_saved(own: Stand, door: Door) -> None:
    own.makes(message="The first.")
    own.makes("worker again", message="The second.")
    own.does["checker"] = door.pause
    own.does["lead again"] = lambda: "2. Use the new date.\nLEAD: PLAN"
    held(own)
    own.mail("And use the new date.")
    held(own)
    assert own.steps() == ["lead", "worker", "checker"]
    door.resume()
    assert own.go() == "filed" and own.replies() == ["The second."] and own.sent() == ["send_file"]
    assert own.steps() == ["lead", "worker", "checker", "lead again", "worker again", "checker again"]


# -- the word, and a seat nobody paused --------------------------------------------------------------------------------


def test_both_words_say_that_nothing_was_sent() -> None:
    assert {PAUSED, UNREAD} <= NOTHING_SENT


def test_a_seat_nobody_paused_is_worked_as_today(own: Stand, door: Door) -> None:
    own.makes()
    assert own.go() == "filed" and own.steps() == ["lead", "worker", "checker"]
    assert own.sent() == ["send_file"] and own.replies() == ["It is there."]


# -- a pause longer than one try ---------------------------------------------------------------------------------------


class Looks:
    """The Supervisor's look, ten minutes after ten minutes. Its agent gives the orders it gives today: start a stopped
    request once, then SMD. ``shown``: what it was asked about."""

    def __init__(self, own: Stand, door: Door) -> None:
        self.own, self.started, self.shown = own, 0, list[str]()
        own.patch.setattr(supervisor, "start", self._start)
        own.patch.setattr(supervisor, "orders", self._orders)
        own.patch.setattr(finish.Route, "open_seat", staticmethod(lambda _rec: door))

    def _start(self, _place: Any, row: str) -> None:
        assert row == ROW
        self.started += 1

    def _orders(self, _place: Any, lines: list[str]) -> dict[str, tuple[str, str]]:
        self.shown += lines
        return {ROW: ("SMD", "It stopped twice.") if self.own.rec.state["restarts"] else ("RESTART", "")}

    def look(self) -> str:
        """One look, and the Coordinator it started, if it started one: how that ended."""
        was = self.started
        assert supervisor.look(self.own.place)
        return self.own.go() if self.started > was else ""


def test_a_pause_of_many_looks_is_waited_out_by_code_alone(own: Stand, door: Door) -> None:
    """FALSIFIER: hold it as ``seat_turn_open`` is held, and the second look gives it to SMD and closes it: the client
    resumes, and nobody finishes the request."""
    own.makes()
    own.does["checker"] = door.pause
    looks = Looks(own, door)
    ends = [looks.look() for _ in range(8)]
    assert not [e for e in ends if e.startswith("person:")] and smd_told(own) == []
    assert own.place.open_rows() == [ROW] and own.sent() == [] and own.replies() == []
    assert looks.shown == []  # no model decides about a pause, and none is paid for one
    door.resume()
    ends = [looks.look() for _ in range(2)]
    assert "filed" in ends and own.replies() == ["It is there."] and own.sent() == ["send_file"]
    assert own.steps() == ["lead", "worker", "checker"]


def test_a_stop_after_the_pause_still_has_its_one_restart(own: Stand, door: Door) -> None:
    """The waiting spends none of what a real failure is allowed. FALSIFIER: count the pause's starts as restarts."""
    own.makes()
    own.does["checker"] = door.pause
    looks = Looks(own, door)
    for _ in range(4):
        looks.look()
    assert own.rec.state["restarts"] == 0


def test_a_stop_file_that_stays_unread_is_told_to_smd_once_and_the_request_waits(own: Stand, door: Door) -> None:
    """Nobody pressed Pause: something on the seat broke, and only SMD can mend it."""
    own.makes()
    own.does["checker"] = lambda: door.pause(UNREAD)
    looks = Looks(own, door)
    for _ in range(8):
        looks.look()
    (told,) = smd_told(own)
    assert UNREAD in told and own.place.open_rows() == [ROW] and own.sent() == [] and own.replies() == []
    door.resume()
    ends = [looks.look() for _ in range(2)]
    assert "filed" in ends and own.replies() == ["It is there."]
