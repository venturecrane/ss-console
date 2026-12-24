"""Which record an email ends up on, and what Intake's verdict does to it."""

from __future__ import annotations

from dataclasses import replace
from pathlib import Path

import pytest

from control.coordinator import attach, read
from control.tests.world import MIN, REN, World, said


@pytest.fixture
def w(tmp_path: Path) -> World:
    return World(tmp_path)


def test_listing_an_email_again_under_either_id_changes_nothing(w: World) -> None:
    r = w.email("m-1")
    before = read.snapshot(w.store)
    held = w.mail.messages[0]
    again = w.control.listed(held)
    by_list = w.control.listed(replace(held, message_id="m-1-again", conversation_id="c-other"))
    assert (again["request_id"], again["new"], by_list["request_id"], by_list["new"]) == (r, False, r, False)
    assert read.snapshot(w.store) == before


def test_emails_with_no_conversation_id_are_requests_of_their_own(w: World) -> None:
    one = w.email("m-1", conversation="")
    two = w.email("m-2", "Quite another thing.", conversation="", subject="Green", sender=REN)
    assert one != two and w.give(w.take(one))["ok"]
    w.control.advance()
    assert w.why(one) == "delivered" and w.state(two) == "offered"


def test_the_same_ask_in_a_second_conversation_joins_the_first(w: World) -> None:
    r = w.email("m-1")
    assert w.email("m-2", conversation="c-2") == r
    assert w.email("m-3", "Also for June.", conversation="c-2") == r  # both conversations are its own now
    assert len(read.requests(w.store)) == 1 and w.give(w.take(r))["ok"]
    w.control.advance()
    assert [s.in_reply_to for s in w.mail.sent] == ["m-3"] and w.why(r) == "delivered"


def test_the_reader_may_join_an_email_to_an_open_request(w: World) -> None:
    r = w.email("m-1")
    w.reader.says = [said("work", joins=1, relation="adds")]
    assert w.email("m-2", "For the ledger letter: use the June date.", conversation="c-2", subject="June") == r
    assert [e.graph_id for e in read.emails(w.store, r)] == ["m-1", "m-2"]


def test_a_join_that_comes_too_late_follows_instead(w: World) -> None:
    r = w.email("m-1")
    taken = w.take(r)
    w.reader.says = [None]
    second = w.email("m-2", "Use the June date.", conversation="c-2", subject="June")
    assert second != r and w.state(second) == "listed"
    w.give(taken)
    w.reader.running["h-2"] = replace(
        w.reader.running["h-1"], ask_id=w.reader.asked[1], answers=[said("work", joins=1, relation="adds")]
    )
    w.control.advance()
    after = next(v for v in read.requests(w.store) if v.id == second)
    assert after.follows == r and after.state == "offered" and w.why(r) == "delivered"


def test_a_reader_that_never_answers_makes_the_email_work(w: World) -> None:
    w.reader.says = [None]
    r = w.email("m-1")
    w.wait(MIN)
    assert w.state(r) == "listed"
    w.wait(MIN)
    assert w.state(r) == "offered" and len(w.reader.asked) == 1


def test_a_restart_asks_the_reader_the_same_again(w: World) -> None:
    w.reader.says = [None, said("nothing")]
    r = w.email("m-1")
    w.restart()
    w.control.advance()
    assert w.reader.asked[0] == w.reader.asked[1] and w.state(r) == "offered"  # "nothing" needs an earlier message


def test_a_thank_you_closes_and_nothing_is_said(w: World) -> None:
    r = w.email("m-1")
    w.give(w.take(r))
    w.control.advance()
    w.clock.advance(MIN)
    w.reader.says = [said("nothing")]
    thanks = w.email("m-2", "Thanks!")
    assert w.why(thanks) == "nothing_asked" and len(w.mail.sent) == 1


def test_automatic_mail_is_no_request_and_never_joins_one(w: World) -> None:
    r = w.email("m-1")
    w.mail.headers_of["m-2"] = {"auto-submitted": "auto-replied"}
    away = w.email("m-2", "I am out.")
    assert away != r and w.why(away) == "not_a_request" and w.state(r) == "offered"
    assert w.email("m-3", "One more thing.") == r


def test_a_stranger_goes_the_older_way_and_never_to_the_workspace(w: World) -> None:
    r = w.email("m-1", sender="lee@elsewhere.example")
    assert w.why(r) == "released" and w.mail.turns == ["m-1"] and not w.control.offers()["offers"]


def test_an_operators_turn_that_did_not_start_is_started_later(w: World) -> None:
    w.mail.turn_fails = True
    w.reader.says = [said("question")]
    r = w.email("m-1", "Which day is it on?")
    stranger = w.email("m-2", conversation="c-2", sender="lee@elsewhere.example")
    assert (w.state(r), w.state(stranger), w.mail.turns) == ("with_operator", "listed", [])
    w.mail.turn_fails = False
    w.wait(2 * MIN)
    assert w.mail.turns == ["m-1", "m-2"] and w.why(stranger) == "released"


def test_the_operators_answer_covers_only_the_email_it_answers(w: World) -> None:
    w.reader.says = [said("question")]
    r = w.email("m-1", "Which day is it on?")
    assert w.email("m-2", "And please draft the letter.") == r
    assert w.control.operator_reply(r, "m-1", "Friday.")["ok"]
    assert w.why(r) == "answered"
    left = next(v for v in read.requests(w.store) if v.id != r)
    assert left.follows == r and [e.graph_id for e in read.emails(w.store, left.id)] == ["m-2"]
    w.control.advance()
    assert w.state(left.id) == "offered"


def test_the_operator_may_pass_a_request_on(w: World) -> None:
    w.reader.says = [said("question")]
    r = w.email("m-1", "Which day is it on?")
    assert w.control.to_workspace(r, "needs_the_file")["ok"]
    assert w.state(r) == "offered" and w.take(r)["pass_n"] == 1


def test_a_shadow_record_is_sorted_and_never_acts(w: World) -> None:
    w.reader.says = [said("question")]
    for n, text in enumerate(["Which day is it on?", "Please draft the letter."]):
        w.control.listed(w.mail.arrive(f"m-{n}", text, conversation=f"c-{n}", sender=(REN, "pat@firm.example")[n]),
                         control=attach.SHADOW)  # fmt: skip
    w.wait(48 * 60 * MIN)
    held = read.requests(w.store)
    assert [v.flags for v in held] == [(), ()] and not w.mail.turns
    assert not w.control.offers()["offers"]
