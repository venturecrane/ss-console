"""What the workspace is told of files delivered before, and what it says when it holds a request."""

from __future__ import annotations

import sqlite3
from hashlib import sha256
from pathlib import Path

import pytest

from control.coordinator import machine, read
from control.tests.world import HOUR, MATTER, MIN, World


@pytest.fixture
def w(tmp_path: Path) -> World:
    return World(tmp_path)


def _file(n: int, content: bytes, name: str = "letter.txt") -> dict[str, str]:
    said = {"file_id": f"file-{n}", "name": name, "sha256": sha256(content).hexdigest()}
    return said | {"folder_id": "f-2", "folder_path": "Outgoing/Notes"}


def _done(w: World, message_id: str, **over: object) -> str:
    r = w.email(message_id, f"Please do {message_id}.")
    assert w.give(w.take(r), **over)["ok"]  # type: ignore[arg-type]
    w.control.advance()
    assert w.why(r) == "delivered"
    w.clock.advance(MIN)
    return r


def test_a_follow_up_is_told_the_files_of_every_request_before_it(w: World) -> None:
    _done(w, "m-1")
    _done(w, "m-2", content=None)  # a request that filed nothing does not hide the one before it
    third = w.take(w.email("m-3", "Use the June date in the letter."))
    assert third["delivered"] == [_file(1, b"a letter")]
    (held,) = third["delivered"]
    new = w.item(third, b"a June letter", held["name"], revises=held["file_id"], base_sha256=held["sha256"])
    beside = w.item(third, b"a green letter", "green.txt")
    assert w.give(third, None, items=[new, beside])["ok"]
    w.control.advance()
    assert w.practice.where() == [(MATTER, "Outgoing/Notes", n) for n in ("letter.txt", "green.txt")]
    fourth = w.take(w.email("m-4", "And sign it."))
    want = [_file(1, b"a June letter"), _file(2, b"a green letter", "green.txt")]
    assert sorted(fourth["delivered"], key=lambda f: f["file_id"]) == want
    assert w.control.sync(fourth["request_id"], fourth["token"])["delivered"] == fourth["delivered"]


def test_a_request_that_follows_nothing_is_told_of_no_file(w: World) -> None:
    _done(w, "m-1")
    assert w.take(w.email("m-2", "Another matter.", conversation="c-2", subject="Green"))["delivered"] == []


def test_records_that_name_each_other_are_still_read_to_an_end(w: World) -> None:
    r = _done(w, "m-1")
    later = w.email("m-2", "Another.")
    with sqlite3.connect(w.store) as conn:
        conn.execute("UPDATE requests SET follows = ? WHERE id = ?", (later, r))
    assert w.take(later)["delivered"] == [_file(1, b"a letter")]


# -- held --------------------------------------------------------------------------------------------------------------


def _events(w: World, request_id: str) -> list[machine.Receipt]:
    with sqlite3.connect(w.store) as conn:
        conn.row_factory = sqlite3.Row
        return machine.receipts(conn, request_id, "held:")


def test_a_hold_is_raised_on_the_record_once(w: World) -> None:
    r = w.email("m-1")
    taken = w.take(r)
    for _ in range(3):
        got = w.control.sync(r, taken["token"], held=True, code="not_ready", why="entry-4, facts_agree")
        assert got["ok"] and got["state"] == "with_workspace"
    (said,) = _events(w, r)
    assert said.facts == {"code": "not_ready", "why": "entry-4, facts_agree", "flag": True}
    assert w.flags(r) == ("not_ready",)
    w.control.sync(r, taken["token"], held=True, code="over_spend")
    assert w.flags(r) == ("not_ready", "over_spend")


def test_a_held_request_is_alive_and_can_still_be_finished(w: World) -> None:
    r = w.email("m-1")
    taken = w.take(r)
    w.wait(11 * HOUR, beat=(r, taken["token"]))
    assert w.control.sync(r, taken["token"], held=True, code="not_ready")["ok"]
    assert not w.control.offers()["offers"] and w.give(taken)["ok"]
    w.control.advance()
    assert w.why(r) == "delivered" and w.flags(r) == ()


@pytest.mark.parametrize("why", ["Ren", "the visit is in June", "entry-4 and more", "x" * 5000])
def test_words_said_of_a_hold_are_never_kept(w: World, why: str) -> None:
    r = w.email("m-1")
    assert w.control.sync(r, w.take(r)["token"], held=True, code="not_ready", why=why)["ok"]
    assert _events(w, r)[0].facts["why"] == "" and w.flags(r) == ("not_ready",)


@pytest.mark.parametrize("code", ["", "Not ready: ask Ren"])
def test_a_hold_with_no_code_is_refused(w: World, code: str) -> None:
    r = w.email("m-1")
    assert w.control.sync(r, w.take(r)["token"], held=True, code=code)["error"] == "malformed_hold"
    assert not _events(w, r)


def test_only_the_one_that_has_the_work_can_hold_it(w: World) -> None:
    r = w.email("m-1")
    taken = w.take(r)
    assert w.control.sync(r, "another", held=True, code="not_ready")["error"] == "not_holder"
    assert w.give(taken)["ok"]
    w.control.sync(r, taken["token"], held=True, code="not_ready")  # its result is taken: there is nothing to hold
    assert not _events(w, r) and read.requests(w.store)[0].flags == ()
