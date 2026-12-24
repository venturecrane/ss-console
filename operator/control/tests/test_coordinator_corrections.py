"""SMD's correction of delivered work: a new version of the same file, in place, and nobody is written to."""

from __future__ import annotations

import sqlite3
from hashlib import sha256
from pathlib import Path

import pytest

from control.coordinator import read
from control.coordinator.machine import Refused
from control.ports import PortFailed
from control.tests.world import HOUR, MATTER, Killed, World

WRONG = "The visit is in June, not in May."


def _sha(content: bytes) -> str:
    return sha256(content).hexdigest()


@pytest.fixture
def w(tmp_path: Path) -> World:
    return World(tmp_path)


@pytest.fixture
def done(w: World) -> str:
    """A delivered request that filed one letter."""
    r = w.email("m-1")
    assert w.give(w.take(r))["ok"]
    w.control.advance()
    assert w.why(r) == "delivered"
    return r


def _fix(w: World, taken: dict, content: bytes = b"a right letter", base: str = "", **over: object) -> dict:
    (held,) = taken["delivered"]
    item = w.item(taken, content, held["name"], revises=held["file_id"], base_sha256=base or held["sha256"])
    return w.give(taken, None, **({"reply_text": "", "matter_id": MATTER, "items": [item]} | over))


def _corrected(w: World, request_id: str, content: bytes = b"a right letter", text: str = WRONG) -> str:
    got = w.control.correct(request_id, text)
    assert got["ok"] and not got["waits"], got
    assert _fix(w, w.take(got["request_id"]), content)["ok"]
    w.control.advance()
    return got["request_id"]


def test_a_correction_files_a_new_version_in_place_and_says_nothing(w: World, done: str) -> None:
    got = w.control.correct(done, WRONG)
    c = got["request_id"]
    assert c != done and len(w.reader.asked) == 1  # it is never sorted: SMD wrote it
    taken = w.take(c)
    assert (taken["origin"], taken["follows"], taken["matter_id"], taken["emails"]) == ("correction", done, MATTER, [])
    assert taken["correction"] == WRONG
    assert taken["delivered"] == [
        {
            "file_id": "file-1",
            "name": "letter.txt",
            "sha256": _sha(b"a letter"),
            "folder_id": "f-2",
            "folder_path": "Outgoing/Notes",
        }
    ]
    assert _fix(w, taken)["ok"]
    w.control.advance()
    assert w.why(c) == "corrected" and len(w.mail.sent) == 1 and not w.mail.turns
    assert w.practice.where() == [(MATTER, "Outgoing/Notes", "letter.txt")]
    assert w.practice.held["file-1"][2] == b"a right letter"
    end = read.closed(w.store, c)
    assert end is not None and not end.flag


def test_a_correction_of_a_correction_starts_from_the_last_version(w: World, done: str) -> None:
    c = _corrected(w, done)
    again = w.control.correct(c, "And the name.")["request_id"]
    taken = w.take(again)
    assert taken["follows"] == done and taken["delivered"][0]["sha256"] == _sha(b"a right letter")
    assert _fix(w, taken, b"a better letter")["ok"]
    w.control.advance()
    assert w.why(again) == "corrected" and w.practice.held["file-1"][2] == b"a better letter"


def test_the_same_correction_asked_again_is_one(w: World, done: str) -> None:
    first = w.control.correct(done, WRONG, "one")
    assert w.control.correct(done, WRONG, "one")["request_id"] == first["request_id"]
    assert w.control.correct(done, WRONG)["request_id"] == first["request_id"]  # with no id, its words are its name
    assert w.control.correct(done, "Another.", "one")["error"] == "key_reused"
    assert len(read.corrections(w.store)) == 1
    assert _fix(w, w.take(first["request_id"]))["ok"]
    w.control.advance()
    assert w.control.correct(done, WRONG, "one")["request_id"] == first["request_id"]
    assert w.control.correct(done, WRONG)["request_id"] != first["request_id"]  # it is still wrong


def test_a_second_correction_joins_the_open_one(w: World, done: str) -> None:
    c = w.control.correct(done, WRONG)["request_id"]
    taken = w.take(c)
    assert w.control.correct(done, "And the name.")["request_id"] == c
    assert _fix(w, taken)["error"] == "new_mail"
    there = w.control.sync(c, taken["token"])
    assert (there["mail_seq"], there["correction"]) == (2, f"{WRONG}\n\nAnd the name.")
    assert _fix(w, taken | {"mail_seq": 2})["ok"]


def test_a_correction_during_the_work_joins_it_and_the_answer_goes_out_once(w: World) -> None:
    r = w.email("m-1")
    taken = w.take(r)
    got = w.control.correct(r, WRONG)
    assert (got["request_id"], got["waits"]) == (r, False)
    assert w.give(taken)["error"] == "new_mail"
    now_there = w.control.sync(r, taken["token"])
    assert now_there["correction"] == WRONG and now_there["mail_seq"] == 2
    assert w.give(taken, mail_seq_seen=2)["ok"]
    w.control.advance()
    assert w.why(r) == "delivered" and len(w.mail.sent) == 1


def test_a_correction_offers_stuck_work_again(w: World) -> None:
    r = w.email("m-1")
    for _ in range(2):
        taken = w.take(r)
        for n in range(3):
            w.give(taken, None, reply_text=" " * (n + 1))
        w.control.advance()
    assert w.state(r) == "stuck"
    assert w.control.correct(r, "Say it in one line.")["request_id"] == r and w.state(r) == "offered"
    assert w.take(r)["correction"] == "Say it in one line."


def test_a_correction_between_the_filing_and_the_reply_waits_and_survives_a_restart(w: World) -> None:
    r = w.email("m-1")
    w.mail.fail = PortFailed("not_sent")
    w.give(w.take(r))
    w.control.advance()
    assert w.state(r) == "filed"
    got = w.control.correct(r, WRONG)
    assert got["ok"] and got["waits"] and got["request_id"] is None
    w.restart()
    w.wait(HOUR)
    assert w.why(r) == "delivered"
    (held,) = read.corrections(w.store)
    assert held.request_id and w.take(held.request_id)["correction"] == WRONG


def test_what_cannot_be_corrected_is_refused_and_leaves_nothing(w: World) -> None:
    w.reader.says = [None]
    r = w.email("m-1", "Which day is it on?")
    assert w.control.correct(r, WRONG)["error"] == "nothing_made_yet"
    assert w.control.correct(r, "  ")["error"] == "empty_correction"
    assert w.control.correct("no such request", WRONG)["error"] == "no_such_request"
    w.wait(HOUR)
    w.give(w.take(r), None)
    w.control.advance()
    assert w.why(r) == "delivered" and w.control.correct(r, WRONG)["error"] == "nothing_filed"
    assert not read.corrections(w.store)


def _firm_edits(w: World) -> None:
    _matter, row, _content = w.practice.held["file-1"]
    w.practice.put(MATTER, "file-1", row.folder_id, row.name, b"the firm's own words", "v2")


def test_a_file_the_firm_changed_since_is_never_overwritten(w: World, done: str) -> None:
    c = w.control.correct(done, WRONG)["request_id"]
    taken = w.take(c)
    _firm_edits(w)
    assert _fix(w, taken)["error"] == "base_changed"
    assert (w.state(c), w.flags(c)) == ("stuck", ("base_changed",))
    w.wait(48 * HOUR)
    assert w.state(c) == "stuck" and w.practice.held["file-1"][2] == b"the firm's own words"
    assert not w.control.offers()["offers"] and len(w.mail.sent) == 1


def test_a_stopped_correction_can_be_let_go(w: World, done: str) -> None:
    c = w.control.correct(done, WRONG)["request_id"]
    taken = w.take(c)
    _firm_edits(w)
    _fix(w, taken)
    assert w.control.correct(done, "Leave it: the firm has put it right.")["request_id"] == c
    assert w.give(w.take(c), None, reply_text="", refutes="The firm's own version.")["ok"]
    w.control.advance()
    assert w.why(c) == "nothing_asked" and w.practice.held["file-1"][2] == b"the firm's own words"


def test_naming_the_firms_own_version_as_the_base_does_not_get_past_it(w: World, done: str) -> None:
    c = w.control.correct(done, WRONG)["request_id"]
    taken = w.take(c)
    _firm_edits(w)
    assert _fix(w, taken, base=_sha(b"the firm's own words"))["error"] == "base_changed"
    assert w.practice.held["file-1"][2] == b"the firm's own words"


def test_a_change_between_the_result_and_the_filing_stops_it_too(w: World, done: str) -> None:
    c = w.control.correct(done, WRONG)["request_id"]
    taken = w.take(c)
    w.practice.fail["read_back"] = Killed()
    with pytest.raises(Killed):
        _fix(w, taken)
    w.practice.fail.clear()
    real, w.practice.read_back = w.practice.read_back, _once_then_edited(w)  # type: ignore[method-assign]
    assert _fix(w, taken)["ok"]
    w.practice.read_back = real  # type: ignore[method-assign]
    w.control.advance()
    assert (w.state(c), w.flags(c)) == ("stuck", ("base_changed",))
    assert w.practice.held["file-1"][2] == b"the firm's own words"


def _once_then_edited(w: World):
    real, seen = w.practice.read_back, []

    def read_back(file_id: str):
        got = real(file_id)
        if not seen:
            seen.append(file_id)
            _firm_edits(w)
        return got

    return read_back


def test_a_file_the_firm_removed_stops_the_correction(w: World, done: str) -> None:
    c = w.control.correct(done, WRONG)["request_id"]
    taken = w.take(c)
    item_taken = dict(taken)
    del w.practice.held["file-1"]
    assert _fix(w, item_taken)["error"] == "revised_file_gone"
    assert w.flags(c) == ("revised_file_gone",) and not w.practice.where()


@pytest.mark.parametrize(
    ("over", "code"),
    [
        ({"reply_text": "I put it right."}, "correction_says_nothing"),
        ({"already_answered": "sent-1"}, "correction_says_nothing"),
        ({"items": []}, "correction_not_addressed"),
        ({"refutes": "The calendar, June 9."}, "correction_not_addressed"),
    ],
)
def test_what_a_corrections_result_may_not_be(w: World, done: str, over: dict, code: str) -> None:
    taken = w.take(w.control.correct(done, WRONG)["request_id"])
    assert _fix(w, taken, **over)["error"] == code


def test_a_correction_files_nothing_new_and_nothing_of_another_request(w: World, done: str) -> None:
    taken = w.take(w.control.correct(done, WRONG)["request_id"])
    beside = w.item(taken, b"another", "letter two.txt")
    assert _fix(w, taken, items=[beside])["error"] == "not_a_delivered_file"
    w.practice.put(MATTER, "file-9", "f-1", "theirs.txt", b"theirs")
    theirs = w.item(taken, b"mine", "theirs.txt", revises="file-9", base_sha256=_sha(b"theirs"))
    assert _fix(w, taken, items=[theirs])["error"] == "not_a_delivered_file"


def test_a_correction_shown_to_be_mistaken_changes_nothing_and_is_raised(w: World, done: str) -> None:
    c = w.control.correct(done, WRONG)["request_id"]
    assert w.give(w.take(c), None, reply_text="", refutes="The calendar: June 9.")["ok"]
    w.control.advance()
    end = read.closed(w.store, c)
    assert end is not None and (end.why, end.flag) == ("nothing_asked", True)
    assert len(w.mail.sent) == 1 and w.practice.held["file-1"][2] == b"a letter"


def test_the_seat_going_down_during_a_corrections_filing_files_one_version(w: World, done: str) -> None:
    c = w.control.correct(done, WRONG)["request_id"]
    assert _fix(w, w.take(c))["ok"]
    real = w.practice.add_version

    def dies(*args: object) -> None:
        real(*args)  # type: ignore[arg-type]
        raise Killed

    w.practice.add_version = dies  # type: ignore[method-assign]
    with pytest.raises(Killed):
        w.control.advance()
    w.practice.add_version = real  # type: ignore[method-assign]
    w.restart()
    w.control.advance()
    assert w.why(c) == "corrected" and w.practice.uploads == 2


def test_only_a_correction_closes_as_corrected(w: World) -> None:
    r = w.email("m-1")
    w.mail.fail = PortFailed("not_sent")
    w.give(w.take(r))
    w.control.advance()
    with pytest.raises(Refused, match="not_an_ending_here"):
        w.control._doors.close(r, "corrected", now=w.clock.now())


def test_switching_off_keeps_what_holds_a_correction(w: World, done: str) -> None:
    c = w.control.correct(done, WRONG)["request_id"]
    got = w.control.release()
    assert (got["released"], got["kept"]) == ([], [c]) and w.state(c) == "offered"


def test_the_corrections_words_are_kept_in_one_place(w: World, done: str) -> None:
    w.take(w.control.correct(done, WRONG)["request_id"])
    with sqlite3.connect(w.store) as conn:
        assert not conn.execute("SELECT 1 FROM request_events WHERE facts_json LIKE ?", (f"%{WRONG}%",)).fetchall()
    assert WRONG not in repr(read.corrections(w.store))


# -- the firm is asked -------------------------------------------------------------------------------------------------


def test_a_question_to_the_firm_closes_as_that_and_its_answer_follows(w: World) -> None:
    r = w.email("m-1")
    assert w.give(w.take(r), None, reply_text="Which visit is meant?", asks_firm=True, spent_usd=0.9)["ok"]
    w.control.advance()
    assert w.why(r) == "asked_firm" and len(w.mail.sent) == 1
    answer = w.email("m-2", "The June one.")
    assert next(v.follows for v in read.requests(w.store) if v.id == answer) == r


@pytest.mark.parametrize("spent", [{}, {"spent_usd": 0.2}, {"spent_usd": "0.9"}, {"spent_usd": True}])
def test_the_firm_is_asked_nothing_while_the_requests_money_is_not_spent(w: World, spent: dict[str, Any]) -> None:
    taken = w.take(w.email("m-1"))
    asked = w.give(taken, None, reply_text="Which visit is meant?", asks_firm=True, **spent)
    assert asked["error"] == "asked_too_soon" and not w.mail.sent


def test_a_question_to_the_firm_files_nothing(w: World) -> None:
    taken = w.take(w.email("m-1"))
    assert w.give(taken, asks_firm=True)["error"] == "malformed_result"
