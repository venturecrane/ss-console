"""What time alone does to a request: it is offered again, spoken of, or left stuck and owed. It never ends."""

from __future__ import annotations

from pathlib import Path

import pytest

from control.coordinator import read
from control.ports import PortFailed
from control.tests.world import HOUR, MIN, Killed, World, said


@pytest.fixture
def w(tmp_path: Path) -> World:
    return World(tmp_path)


def test_work_nobody_takes_stays_offered_and_is_said_once(w: World) -> None:
    r = w.email("m-1")
    w.wait(44 * MIN)
    assert w.flags(r) == ()
    w.wait(2 * MIN)
    assert w.flags(r) == ("OFFER_TAKE_S",)
    w.wait(72 * HOUR)
    assert w.state(r) == "offered" and w.flags(r) == ("OFFER_TAKE_S", "REQUEST_MAX_S")
    assert [o["pass_n"] for o in w.control.offers()["offers"]] == [1]
    assert w.give(w.take(r))["ok"]


def test_a_silent_worker_can_be_replaced_but_may_still_finish_first(w: World) -> None:
    r = w.email("m-1")
    first = w.take(r)
    w.wait(21 * MIN)
    assert w.state(r) == "with_workspace"
    assert w.control.offers()["offers"] == [{"request_id": r, "pass_n": 1, "mail_seq": 1}]
    assert w.give(first)["ok"]


def test_once_replaced_the_silent_worker_holds_nothing(w: World) -> None:
    r = w.email("m-1")
    first = w.take(r)
    w.wait(21 * MIN)
    second = w.take(r, "worker-2")
    assert second["pass_n"] == 1 and second["token"] != first["token"]
    assert w.give(first, None)["error"] == "stale_pass" and w.control.take(r, 1, "worker-1")["error"] == "taken"
    assert w.control.sync(r, "no such token")["error"] == "not_holder"
    assert w.give(second)["ok"] and len(read.passes(w.store, r)) == 2


def test_work_past_its_time_is_extended_offered_again_and_then_stuck(w: World) -> None:
    r = w.email("m-1")
    taken = w.take(r)
    w.wait(13 * HOUR, beat=(r, taken["token"]))
    assert w.state(r) == "with_workspace"  # alive: extended once
    w.wait(12 * HOUR, beat=(r, taken["token"]))
    assert w.state(r) == "offered" and w.control.sync(r, taken["token"])["error"] == "stale_pass"
    again = w.take(r)
    assert again["pass_n"] == 2
    w.wait(12.5 * HOUR, beat=(r, again["token"]))
    assert w.state(r) == "stuck" and "WORK_S" in w.flags(r) and w.why(r) is None


def test_three_real_refusals_give_one_fresh_pass_that_knows_why_then_stuck(w: World) -> None:
    r = w.email("m-1")
    for state in ("offered", "stuck"):
        taken = w.take(r)
        for n in range(3):
            assert w.give(taken, None, reply_text=" " * (n + 1))["error"] == "empty_reply"
            assert w.give(taken, None, reply_text=" " * (n + 1))["error"] in ("empty_reply", "stale_pass")
        w.control.advance()
        assert w.state(r) == state
    assert taken["refused_before"] == ["empty_reply"] * 3


def test_a_new_email_offers_a_stuck_request_again(w: World) -> None:
    r = w.email("m-1")
    for _ in range(2):
        taken = w.take(r)
        for n in range(3):
            w.give(taken, None, reply_text=" " * (n + 1))
        w.control.advance()
    assert w.state(r) == "stuck" and not w.control.offers()["offers"]
    assert w.email("m-2", "Any news on this?") == r
    assert w.state(r) == "offered"
    assert w.give(w.take(r))["ok"]
    w.control.advance()
    assert w.why(r) == "delivered"


def test_time_alone_never_offers_a_stuck_request_again(w: World) -> None:
    r = w.email("m-1")
    for _ in range(2):
        taken = w.take(r)
        for n in range(3):
            w.give(taken, None, reply_text=" " * (n + 1))
        w.control.advance()
    w.wait(72 * HOUR)
    assert w.state(r) == "stuck" and w.why(r) is None and "REQUEST_MAX_S" in w.flags(r)
    assert not w.control.offers()["offers"]


def test_work_whose_worker_is_gone_stays_on_offer_and_never_sticks(w: World) -> None:
    """Nothing failed but the taking: no worker's silence, however often, is failed work."""
    r = w.email("m-1")
    for pass_n in (1, 2, 3, 4):
        assert w.take(r, f"worker-{pass_n}")["pass_n"] == pass_n
        w.wait(12.5 * HOUR)
        assert w.state(r) == "offered" and "WORK_S" in w.flags(r)
    assert w.give(w.take(r))["ok"]


def test_the_seats_own_downtime_is_nobodys_delay(w: World) -> None:
    offered = w.email("m-1")
    held = w.email("m-2", conversation="c-2", sender="ren@firm.example")
    taken = w.take(held)
    w.wait(15 * MIN, beat=(held, taken["token"]))
    w.clock.advance(50 * HOUR)
    w.restart()
    w.control.advance()
    assert (w.state(offered), w.flags(offered)) == ("offered", ())
    assert [o["request_id"] for o in w.control.offers()["offers"]] == [offered]
    assert w.give(taken)["ok"]
    w.wait(31 * MIN)
    assert w.flags(offered) == ("OFFER_TAKE_S",)  # what was left of its time, and no more


def test_an_operator_that_does_not_answer_passes_the_request_on(w: World) -> None:
    w.reader.says = [said("question")]
    r = w.email("m-1", "Which day is it on?")
    assert w.state(r) == "with_operator" and w.mail.turns == ["m-1"]
    w.wait(31 * MIN)
    assert w.state(r) == "offered" and w.mail.turns == ["m-1"]
    assert w.control.operator_reply(r, "m-1", "Friday.")["error"] == "wrong_state" and not w.mail.sent


def test_the_clock_leaves_a_reply_on_its_way_out_alone(w: World) -> None:
    w.reader.says = [said("question")]
    r = w.email("m-1", "Which day is it on?")
    w.wait(29 * MIN)
    w.mail.fail, w.mail.fail_after = Killed(), True
    with pytest.raises(Killed):
        w.control.operator_reply(r, "m-1", "Friday.")
    w.clock.advance(2 * MIN)
    w.control.offers()  # the clock runs first, and nothing else has looked yet
    assert w.state(r) == "with_operator"
    w.restart()
    w.control.advance()
    assert w.why(r) == "answered" and len(w.mail.sent) == 1


def test_an_operator_reply_that_never_went_stops_holding_the_request(w: World) -> None:
    w.reader.says = [said("question")]
    r = w.email("m-1", "Which day is it on?")
    w.wait(29 * MIN)
    w.mail.fail = PortFailed("down")
    assert w.control.operator_reply(r, "m-1", "Friday.")["error"] == "outside_failed"
    w.wait(5 * MIN)
    assert w.state(r) == "with_operator"
    w.wait(7 * MIN)
    assert w.state(r) == "offered"


def test_a_kind_kept_on_the_seat_is_never_the_workspaces(w: World) -> None:
    w.reader.says = [said("work", act="lamp-count")]
    r = w.email("m-1", "Count the lamps please.")
    w.wait(48 * HOUR)
    assert w.state(r) == "with_operator" and w.flags(r) == ("REQUEST_MAX_S",) and not w.control.offers()["offers"]
