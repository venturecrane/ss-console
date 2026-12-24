"""An email in a conversation that has open work is read like any other: a plain question gets a record and an answer of
its own, and everything else joins the work."""

from __future__ import annotations

from dataclasses import replace
from pathlib import Path

import pytest

from control.coordinator import read
from control.tests.world import MATTER, MIN, REN, World, said


@pytest.fixture
def w(tmp_path: Path) -> World:
    return World(tmp_path)


def _asked_during(w: World) -> tuple[str, str]:
    r = w.email("m-1")
    w.reader.says = [said("question")]
    return r, w.email("m-2", "Which day is the visit?")


def test_a_plain_question_during_open_work_is_answered_on_its_own(w: World) -> None:
    r = w.email("m-1")
    taken = w.take(r)
    w.reader.says = [said("question")]
    q = w.email("m-2", "Which day is the visit?")
    assert q != r and (w.state(q), w.state(r)) == ("with_operator", "with_workspace")
    assert w.mail.turns == ["m-2"] and len(w.reader.asked) == 2
    held = {v.id: v.related for v in read.requests(w.store)}
    assert r in held[q] and q in held[r]
    assert w.control.operator_reply(q, "m-2", "Friday.")["ok"] and w.why(q) == "answered"
    assert w.give(taken)["ok"]  # the work was not made stale by it, nor told that it was answered elsewhere
    w.control.advance()
    assert w.why(r) == "delivered" and [s.in_reply_to for s in w.mail.sent] == ["m-2", "m-1"]


@pytest.mark.parametrize("matter", ["", MATTER])
def test_a_question_and_the_work_never_hold_each_other_up(w: World, matter: str) -> None:
    """They may even be on one matter: neither waits for the other, and neither answers it."""
    r, q = _asked_during(w)
    assert w.control.to_workspace(q, "needs_the_file")["ok"]
    assert {o["request_id"] for o in w.control.offers()["offers"]} == {r, q}
    for one in (r, q):
        taken = w.take(one)
        assert not taken["already_sent"]
        assert w.give(taken, None, matter_id=matter)["ok"]
        w.control.advance()
    assert (w.why(r), w.why(q), len(w.mail.sent)) == ("delivered", "delivered", 2)


@pytest.mark.parametrize("answer", [said("work"), said("nothing"), said("work", joins=2, relation="adds")])
def test_anything_but_a_question_joins_the_conversations_open_work(w: World, answer: dict) -> None:
    w.email("m-0", "Count the blue lamps.", conversation="c-9", sender=REN, subject="Lamps")
    r = w.email("m-1")
    w.reader.says = [answer]
    assert w.email("m-2", "And the July one.") == r
    assert [e.graph_id for e in read.emails(w.store, r)] == ["m-1", "m-2"]


def test_a_result_waits_until_it_is_known_whose_a_new_email_is(w: World) -> None:
    r = w.email("m-1")
    taken = w.take(r)
    w.reader.says = [None]
    second = w.email("m-2", "And the July one.")
    for _ in range(4):
        assert w.give(taken)["error"] == "mail_being_sorted"  # it is no fault of the work, and never counts
    w.wait(2 * MIN)
    assert w.state(r) == "with_workspace" and second not in {v.id for v in read.requests(w.store)}
    assert w.give(taken)["error"] == "new_mail"


def test_an_email_whose_open_work_ended_meanwhile_follows_it(w: World) -> None:
    w.reader.says = [said("question")]
    first = w.email("m-1", "Which day is it on?")
    w.reader.says = [None]
    second = w.email("m-2", "Please draft the letter too.")
    assert w.control.operator_reply(first, "m-1", "Friday.")["ok"]
    w.reader.running["h-2"] = replace(w.reader.running["h-1"], ask_id=w.reader.asked[1], answers=[said("work")])
    w.control.advance()
    after = next(v for v in read.requests(w.store) if v.id == second)
    assert (after.follows, after.state) == (first, "offered")
    assert w.email("m-3", "Use the June date.") == second
