"""The seat's own safeguards: asked before anything is read, and again before anything is offered."""

from __future__ import annotations

from pathlib import Path

import pytest

from control.coordinator import attach, read
from control.ports import PortFailed
from control.tests.world import MATTER, MIN, World, said


@pytest.fixture
def w(tmp_path: Path) -> World:
    return World(tmp_path)


def _because(w: World, request_id: str) -> tuple[str, str]:
    end = read.closed(w.store, request_id)
    assert end is not None
    return end.why, end.because


def test_a_hard_stop_leaves_the_email_on_the_older_path_unread(w: World) -> None:
    w.checks.lists = "stopped_today"
    r = w.email("m-1")
    assert _because(w, r) == ("released", "stopped_today") and w.mail.turns == ["m-1"]
    assert not w.reader.asked and not w.checks.offered and not w.control.offers()["offers"]


def test_a_refused_offer_goes_back_to_the_older_path_and_is_never_taken(w: World) -> None:
    w.checks.offers = "not_theirs_to_ask"
    r = w.email("m-1")
    assert _because(w, r) == ("released", "not_theirs_to_ask") and w.mail.turns == ["m-1"]
    assert w.control.take(r, 1, "worker-1")["error"] == "not_offered"
    (asked,) = w.checks.offered
    assert (asked.request_id, asked.origin, asked.senders) == (r, "email", ("pat@firm.example",))


def test_each_check_is_asked_until_it_can_say_and_then_never_again(w: World) -> None:
    w.checks.lists = PortFailed("not_reached")
    r = w.email("m-1")
    w.control.advance()
    assert w.state(r) == "listed" and not w.reader.asked
    w.checks.lists, w.checks.offers = "", PortFailed("not_reached")
    w.control.advance()
    assert w.state(r) == "offered" and not w.control.offers()["offers"]
    assert w.control.take(r, 1, "worker-1")["error"] == "not_offered"  # no worker has it before the seat says yes
    w.checks.offers = ""
    w.control.advance()
    listed, offered = len(w.checks.listed), len(w.checks.offered)
    first = w.take(r)
    for n in range(3):
        w.give(first, None, reply_text=" " * (n + 1))
    w.control.advance()
    assert w.give(w.take(r))["ok"]
    assert (len(w.checks.listed), len(w.checks.offered)) == (listed, offered) and set(w.checks.listed) == {"m-1"}


def test_a_seat_that_cannot_say_is_raised_and_never_ends_the_request(w: World) -> None:
    w.checks.lists = PortFailed("not_reached")
    r = w.email("m-1")
    w.wait(46 * MIN)
    assert w.state(r) == "listed" and w.flags(r) == ("LISTED_S",)


def test_what_the_operator_passes_on_and_may_not_be_offered_is_its_own_again(w: World) -> None:
    w.reader.says, w.checks.offers = [said("question")], "allowance_used"
    r = w.email("m-1", "Which day is it on?")
    got = w.control.to_workspace(r, "needs_the_file")
    assert got["given_back"] is True and _because(w, r) == ("released", "allowance_used")
    assert w.mail.turns == ["m-1"]  # the turn it has, and no second one


def test_a_shadow_record_asks_the_seat_nothing(w: World) -> None:
    w.control.listed(w.mail.arrive("m-1", "Please draft the letter."), control=attach.SHADOW)
    w.control.advance()
    assert not w.checks.listed and not w.checks.offered


def test_a_refused_correction_is_told_and_nothing_is_opened(w: World) -> None:
    r = w.email("m-1")
    w.give(w.take(r))
    w.control.advance()
    w.checks.offers = "stopped_today"
    got = w.control.correct(r, "The date is wrong.")
    assert (got["error"], got["why"]) == ("not_allowed", "stopped_today")
    assert len(read.requests(w.store)) == 1 and not read.corrections(w.store)
    assert (w.checks.offered[-1].origin, w.checks.offered[-1].matter_id) == ("correction", MATTER)
