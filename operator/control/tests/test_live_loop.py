"""The control on a seat, end to end: the poller's question, the broker's real verbs, the loop, and the two doors."""

from __future__ import annotations

import json
import sqlite3
from pathlib import Path

import pytest

from control import live
from control.coordinator import read
from control.live import driver_loop, switch, waiting
from control.ports import PortFailed
from control.tests.live_world import GRAPH_ID, IMID, LiveWorld, author, go
from control.tests.world import MATTER, Killed, said
from workspace_broker import smd_owed


@pytest.fixture
def w(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> LiveWorld:
    return LiveWorld(tmp_path, monkeypatch)


def older_path(w: LiveWorld) -> None:
    """The older path is about to open a row for the email."""
    smd_owed.record(w.broker.audit_db_path, w.broker.ledger.append, "reply_not_fulfilled", IMID, "why")


def older_rows(w: LiveWorld) -> int:
    with sqlite3.connect(w.broker.audit_db_path) as conn:
        there = conn.execute("SELECT 1 FROM sqlite_master WHERE name = 'smd_owed'").fetchone()
        return conn.execute("SELECT count(*) FROM smd_owed").fetchone()[0] if there else 0


# -- off -------------------------------------------------------------------------------------------------------


@pytest.mark.parametrize("ceiling", [None, "off"])
def test_switched_off_nothing_is_asked_made_or_changed(w: LiveWorld, ceiling: str | None) -> None:
    author(w.jobs, ceiling)
    there = sorted(p.name for p in w.jobs.iterdir())
    assert w.poll() == "forward"
    w.rounds()
    assert w.calls == {} and w.box.calls == [] and w.reader.asked == []
    assert not w.home.exists()
    assert sorted(p.name for p in w.jobs.iterdir()) == there
    with sqlite3.connect(w.broker.audit_db_path) as conn:
        assert not [n for (n,) in conn.execute("SELECT name FROM sqlite_master") if n.startswith("control_")]


# -- shadow ----------------------------------------------------------------------------------------------------


@pytest.mark.parametrize("ceiling", ["shadow", "on"])
def test_a_shadow_record_is_kept_and_acts_on_nothing(w: LiveWorld, ceiling: str) -> None:
    author(w.jobs, ceiling)  # "on" as a merge publishes it, with no go on the seat
    assert w.poll() == "forward"
    w.rounds()
    older_path(w)
    w.rounds(200, 600.0)
    assert w.request().control == "shadow"
    assert w.with_control(lambda c: c.offers())["offers"] == []
    assert w.box.bodies == [] and w.practice.uploads == 0 and w.practice.made == 0 and w.woken.emails == []
    assert older_rows(w) == 1
    assert w.poll() == "forward"


def test_an_email_listed_in_shadow_is_never_taken_up_live(w: LiveWorld) -> None:
    author(w.jobs, "shadow")
    w.poll()
    w.turn_on()
    w.rounds()
    assert w.request().control == "shadow" and w.poll() == "forward"


# -- on --------------------------------------------------------------------------------------------------------


def test_a_request_is_done_filed_and_answered_once(w: LiveWorld) -> None:
    w.turn_on()
    assert w.poll() == "hold"
    w.rounds()
    assert w.poll() == "taken"
    w.work()
    w.rounds()
    assert w.practice.where() == [(MATTER, "Outgoing", "letter.txt")]
    assert len(w.box.replies()) == 1 and w.why() == "delivered"
    assert w.ask("rows")["emails"] == []
    older_path(w)  # the record is closed: whatever comes now is the older path's
    assert older_rows(w) == 1


def test_a_question_goes_to_the_operator_and_its_own_reply_ends_the_record(w: LiveWorld) -> None:
    w.turn_on()
    w.reader.says = [said("question")]
    w.poll()
    w.rounds()
    assert w.request().state == "with_operator" and w.poll() == "forward"
    meta = json.dumps({"in_reply_to": GRAPH_ID, "sent_message_id": "OWN"})
    w.broker.ledger.append({"action_type": "REPLY_SENT", "actor": "operator", "metadata": meta})
    w.rounds()
    assert w.request().state == "closed" and w.box.bodies == [] and w.woken.emails == []


def test_what_the_operator_would_have_handed_over_goes_to_the_workspace_by_the_record(
    w: LiveWorld, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(smd_owed.handover, "reason_for", lambda _kind, _code: "could_not_reply")
    w.turn_on()
    w.reader.says = [said("question")]
    w.poll()
    w.rounds()
    older_path(w)
    assert older_rows(w) == 0
    w.rounds()
    assert w.request().state == "offered"


def test_a_safeguard_sends_the_email_down_the_older_path(w: LiveWorld) -> None:
    w.turn_on()
    w.checks.lists = "hard_stop"
    w.poll()
    w.rounds(5)
    assert w.why() == "released" and w.reader.asked == []
    assert w.poll() == "forward"
    older_path(w)
    assert older_rows(w) == 1


def test_who_may_not_ask_is_answered_by_the_operator(w: LiveWorld) -> None:
    w.turn_on()
    w.checks.offers = "may_not_ask"
    w.poll()
    w.rounds(6)
    assert w.why() == "released" and w.poll() == "forward"


def test_a_safeguard_that_cannot_say_holds_the_email(w: LiveWorld) -> None:
    w.turn_on()
    w.checks.lists = PortFailed("stop_unreadable")
    w.poll()
    w.rounds(2)
    assert w.poll() == "hold" and w.reader.asked == []


def test_switched_back_what_nothing_went_out_for_is_the_older_paths_again(w: LiveWorld) -> None:
    w.turn_on()
    w.poll()
    w.rounds()
    go(w.jobs, "shadow", "2026-01-03T00:00:00Z")
    w.rounds(4)
    assert w.why() == "released" and w.woken.emails == [GRAPH_ID]
    older_path(w)
    assert older_rows(w) == 1 and w.ask("rows")["emails"] == []


def test_an_unreadable_switch_gives_nothing_back(w: LiveWorld) -> None:
    w.turn_on()
    w.poll()
    w.rounds()
    (w.jobs / switch.AUTHORED).write_text("{ not this")
    w.rounds()
    assert w.request().state == "offered" and w.woken.emails == []


def test_a_waking_that_fails_is_made_again(w: LiveWorld) -> None:
    w.turn_on()
    w.poll()
    w.rounds()
    w.woken.exits = [1]
    go(w.jobs, "shadow", "2026-01-03T00:00:00Z")
    w.rounds(12, 30.0)
    assert w.woken.emails == [GRAPH_ID] * 2


def test_a_release_holds_the_doors_and_a_door_holds_a_release(w: LiveWorld, monkeypatch: pytest.MonkeyPatch) -> None:
    w.turn_on()
    w.poll()
    w.rounds()
    w.work()
    w.releasing = True
    w.rounds()
    assert w.practice.uploads == 0
    w.releasing, seen, add = False, [], w.practice.add_file

    def watched(*a):
        seen.append((w.jobs / driver_loop.DRAIN).is_file())
        return add(*a)

    monkeypatch.setattr(w.practice, "add_file", watched)
    w.rounds()
    assert seen == [True] and not (w.jobs / driver_loop.DRAIN).exists()


def test_an_email_that_cannot_be_read_goes_the_older_way_in_the_end(w: LiveWorld) -> None:
    w.turn_on()
    w.box.present = False
    w.poll()
    w.rounds(2)
    assert w.poll() == "hold"
    w.rounds(12)
    assert w.poll() == "forward" and read.requests(live.store(w.home)) == []


# -- the seam: the seat goes down at every step ----------------------------------------------------------------


def _through(w: LiveWorld) -> bool:
    """Everything up to the end, with the seat coming back after each fall. Whether it fell."""
    fell = False
    for _ in range(200):
        try:
            w.poll()
            w.loop.round()
            if live.store(w.home).is_file() and w.with_control(lambda c: c.offers())["offers"]:
                w.work()
        except Killed:
            fell = True
            w.restart()
        w.skew += 15.0
        if live.store(w.home).is_file() and any(r.state == "closed" for r in read.requests(live.store(w.home))):
            break
    w.down = None
    w.rounds(4)
    return fell


def _once(w: LiveWorld) -> None:
    assert w.practice.where() == [(MATTER, "Outgoing", "letter.txt")]
    assert w.practice.uploads == 1
    assert len(w.box.sent) == 1 and w.why() == "delivered"
    assert w.woken.emails == [] and w.ask("rows")["emails"] == []


@pytest.mark.parametrize("where", ["folders", "add_file", "begun", "landed", "read_back"])
def test_down_in_the_file_door_files_once_and_answers_once(w: LiveWorld, where: str) -> None:
    w.turn_on()
    w.practice.fail[where] = Killed()
    assert _through(w)
    _once(w)


@pytest.mark.parametrize("after", [False, True])
def test_down_at_every_call_to_the_broker_files_once_and_answers_once(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, after: bool
) -> None:
    """The calls are counted on a way with no fall, and the seat then falls at each of them in turn."""
    whole = tmp_path / "whole"
    whole.mkdir()
    w = LiveWorld(whole, monkeypatch)
    w.turn_on()
    assert not _through(w)
    _once(w)
    steps = [(verb, n) for verb, calls in w.calls.items() for n in range(1, calls + 1)]
    assert {"listed", "rows", "mail", "settle", "reply"} <= {verb for verb, _ in steps}
    fell = set()
    for verb, n in steps:
        home = tmp_path / f"{verb}-{n}"
        home.mkdir()
        w = LiveWorld(home, monkeypatch)
        w.turn_on()
        w.down = (verb, n, after)
        if _through(w):
            fell.add(verb)
        _once(w)
    assert {"listed", "rows", "mail", "settle", "reply"} <= fell


@pytest.mark.parametrize("landed", [True, False])
def test_a_send_that_did_not_say_is_sent_once(w: LiveWorld, landed: bool) -> None:
    w.turn_on()
    w.poll()
    w.rounds(3, 0.0)  # the mailbox stamps what it sent by the real clock
    w.work()
    w.box.post_status, w.box.post_lands_anyway = 503, landed
    w.rounds(1, 0.0)
    w.box.post_status = None
    w.rounds(60, 60.0)
    assert len(w.box.sent) == 1 and w.why() == "delivered"


def test_what_the_loop_raises_is_told_to_the_triage_in_ids_and_codes_alone(w: LiveWorld) -> None:
    w.turn_on()
    w.poll()
    w.rounds()
    said_now = waiting.told(w.now())
    assert said_now is not None and said_now["requests"] == [] and said_now["age_s"] < 60
    w.rounds(300, 15.0)  # nobody takes it
    said_now = waiting.told(w.now())
    assert said_now is not None
    (one,) = said_now["requests"]
    assert (one["id"], one["state"], one["codes"]) == (w.request().id, "offered", ["OFFER_TAKE_S"])
    assert set(one) == {"id", "state", "codes", "since"}
    w.with_control(lambda c: c.take(one["id"], 1, "worker-1"))
    w.rounds(1)
    said_now = waiting.told(w.now())
    assert said_now is not None and said_now["requests"] == []  # it moved on
