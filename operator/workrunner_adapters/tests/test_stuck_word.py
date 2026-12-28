"""The word to a person whose request is stuck (stuck_word.py): one, in their own thread, and none where it would mislead.
The request is run by the Coordinator on the fake seat, whose note is a stand-in; the last tests use the real broker's own.
Every value is invented."""

from __future__ import annotations

import json
import threading
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

import pytest

from eight import supervisor
from eight.finish import ANSWERED
from eight.plumbing import take, thread
from eight.record import Place, Record
from eight.tests.plumbing.fake_seat import ROW
from eight.tests.stand import LATER, Stand, stand
from workrunner_adapters import hand_finish, stuck_word
from workrunner_adapters.tests.test_hand_finish import given_back, paper, result
from workrunner_adapters.tests.test_handover_reply_after_claim import BrokerSeat
from workrunner_adapters.tests.test_handover_reply_after_claim import _row as seat_row
from workspace_broker import handover
from workspace_broker.msgraph_ops import MsGraphTransportError
from workspace_broker.tests import test_reply_binding
from workspace_broker.tests.test_reply_binding import GRAPH_ID, FakeMailbox, _broker

__all__ = ["stand"]  # the fixture
OTHER = "01" + "Z" * 24
WORK = "Work is there."


class Door:
    """The fake seat, with the broker's note: the same words on the same email go once, whatever is asked."""

    def __init__(self, stand: Stand) -> None:
        self.stand, self.asked, self.went = stand, list[str](), list[str]()
        self.say: dict[str, list[dict[str, Any]]] = {}  # op -> what it answers in place of its own, in turn
        self.lost = 0  # the next sends take effect and are not heard of
        self.slow = 0.0

    def __call__(self, op: str, args: dict[str, Any]) -> dict[str, Any]:
        self.asked.append(op)
        if self.say.get(op):
            return self.say[op].pop(0)
        if not op.startswith("note_"):
            return self.stand.seat.call(op, **args)
        email, text = args["request"]["graph_message_id"], args["request"]["text"]
        if op == "note_preview":
            sent = "sent" if email in self.went else None
            return {"ok": True, "reply": {"ok": True, "accepted": True, "digest": "d" * 64, "sent": sent}}
        assert args["request"]["confirm"] == "d" * 64
        time.sleep(self.slow)
        outcome = "already_sent" if email in self.went else "sent"
        if outcome == "sent":
            self.went.append(email)
            assert self.stand.seat.sent is not None
            self.stand.seat.sent.append(self.stand.seat.message("word", f"{text}\nThanks,", LATER, ours=True))
        if self.lost:
            self.lost -= 1
            return {"ok": False, "error": "no_answer"}
        return {"ok": True, "reply": {"ok": True, "outcome": outcome, "job_id": "01NOTE"}}

    def tick(self) -> int:
        """One tick; how many words have gone in all."""
        stuck_word.tick(self.stand.place, self)
        return len(self.went)


@pytest.fixture
def stuck(stand: Stand) -> Door:
    """A request that has just ended with SMD, on a workspace where the word is on."""
    given_back(stand)
    stand.switch(eight="standalone", stuck_word=True)
    return Door(stand)


def mark(stand: Stand) -> str:
    at = stand.rec.dir / stuck_word.MARK
    return at.read_text().strip() if at.exists() else ""


def ended(stand: Stand, ago: float) -> None:
    """Its closing line, as written that many seconds ago."""
    (out,) = (stand.home / "outbox").glob(f"task-monitor-*-{ROW}.md")
    at = time.strftime("%Y%m%dT%H%M%SZ", time.gmtime(time.time() - ago))
    out.write_text(f"MONITOR {ROW} person:still_wrong at={at}\n")


# -- 1. once ---------------------------------------------------------------------------------------------------------


def test_the_person_is_told_once_over_later_ticks(stuck: Door) -> None:
    assert stuck.tick() == 1 and mark(stuck.stand) == "sent"
    before = len(stuck.asked)
    assert stuck.tick() == 1 and len(stuck.asked) == before  # settled: the seat is not even asked
    (sent,) = stuck.stand.seat.sent or []
    assert stuck_word.ours(sent["text"]) and stuck.went == ["m-1"]


def test_a_workspace_that_stopped_before_it_wrote_it_down_sends_no_second_one(
    stuck: Door, monkeypatch: pytest.MonkeyPatch
) -> None:
    """FALSIFIER: take our own word for somebody's answer, or for nothing."""
    with monkeypatch.context() as m:
        m.setattr(stuck_word, "whole", lambda *_a: (_ for _ in ()).throw(OSError("killed")))
        assert stuck.tick() == 1 and mark(stuck.stand) == ""
    assert stuck.tick() == 1 and mark(stuck.stand) == "sent" and stuck.asked.count("note_send") == 1


def test_a_send_whose_answer_never_came_is_asked_about_and_not_sent_again(stuck: Door) -> None:
    stuck.lost = 1
    assert stuck.tick() == 1 and mark(stuck.stand) == ""
    assert stuck.tick() == 1 and mark(stuck.stand) == "sent"


def test_two_ticks_at_once_ask_for_one_send(stuck: Door) -> None:
    """FALSIFIER: take no lock, and both ask the seat to send."""
    stuck.slow = 0.5
    ticks = [threading.Thread(target=stuck.tick) for _ in range(2)]
    [t.start() for t in ticks]
    [t.join() for t in ticks]
    assert stuck.went == ["m-1"] and stuck.asked.count("note_send") == 1


# -- 2. nothing ------------------------------------------------------------------------------------------------------


@pytest.mark.parametrize("word", [None, False, "true", 1])
def test_anything_but_true_is_off(stuck: Door, word: object) -> None:
    stuck.stand.switch(eight="standalone", **({} if word is None else {"stuck_word": word}))
    assert stuck.tick() == 0 and stuck.asked == []


def test_it_is_on_for_no_workspace() -> None:
    spaces = json.loads((Path(__file__).resolve().parents[2] / "ops-machine" / "workspaces.json").read_text())
    assert not [n for n, w in spaces["workspaces"].items() if "stuck_word" in (w.get("monitor") or {})]


@pytest.mark.parametrize(
    ("row", "code"),
    [({"closed": True}, "closed"), ({"taker": "smd"}, "closed"), ({"reason": "no_reply"}, "not_a_request")],
)
def test_a_row_that_is_not_ours_to_speak_on_gets_nothing_and_is_not_asked_about_again(
    stuck: Door, row: dict[str, Any], code: str
) -> None:
    stuck.stand.seat.rows[ROW].update(row)
    assert stuck.tick() == stuck.tick() == 0 and mark(stuck.stand) == code
    assert stuck.asked == ["handover_row"]


def test_a_thread_somebody_already_answered_gets_nothing(stuck: Door) -> None:
    seat = stuck.stand.seat
    seat.sent = [seat.message("by-hand", "Here it is.", LATER, ours=True)]
    assert stuck.tick() == 0 and mark(stuck.stand) == "answered"


@pytest.mark.parametrize(
    "held", [{"seat_paused": "seat_paused"}, {"seat_paused": "seat_stop_unread"}, {"seat_turn_open": True}]
)
def test_a_paused_client_gets_nothing_until_the_pause_is_over(stuck: Door, held: dict[str, Any]) -> None:
    """The note itself looks at no pause. FALSIFIER: leave the row's word unread."""
    row = stuck.stand.seat.rows[ROW]
    was = {k: row.get(k) for k in held}
    row.update(held)
    assert stuck.tick() == 0 and mark(stuck.stand) == "" and stuck.asked == ["handover_row"]
    row.update(was)
    assert stuck.tick() == 1


def test_a_request_finished_open_again_or_being_worked_on_gets_nothing(stuck: Door) -> None:
    stand = stuck.stand
    rec = stand.rec
    assert rec.take()  # SMD's own finish, or a run of it
    assert stuck.tick() == 0
    rec.drop()
    task = stand.home / "inbox" / f"task-monitor-20260106T100000-{ROW}.md"
    task.write_text("Open again.\n")
    assert stuck.tick() == 0
    task.unlink()
    for how in ("filed", "closed:nothing_asked", ""):
        stand.rec.save(ended=how)
        assert stuck.tick() == 0
    assert stuck.asked == []


@pytest.mark.parametrize(
    ("which", "end"),
    [
        ("lead", "NOTHING ASKED"),
        ("lead", "ALREADY ANSWERED m-9"),
        ("lead", "ALREADY ANSWERED m-9\nThat was this morning."),
        ("lead", "MATTER NOT FOUND"),
        ("lead again", "ALREADY ANSWERED"),
    ],
)
def test_a_request_the_lead_found_nothing_to_do_on_gets_nothing(stuck: Door, which: str, end: str) -> None:
    """FALSIFIER: tell somebody who only said thanks that the Operator is still working on it."""
    rec = stuck.stand.rec
    rec.save(said={**rec.state["said"], which: f"Read it.\nLEAD: {end}"})
    assert stuck.tick() == 0 and stuck.asked == [] and mark(stuck.stand) == ""
    rec.save(said={**rec.state["said"], which: "Read it.\nLEAD: PLAN (two steps)"})
    assert stuck.tick() == 1


def test_a_routine_nobody_emailed_for_gets_nothing(stuck: Door) -> None:
    (stuck.stand.rec.dir / take.ROUTE).write_text(f"{take.ROUTINE} watch\n")
    assert stuck.tick() == 0 and stuck.asked == []


@pytest.mark.parametrize("op", ["handover_row", "note_preview", "handover_answered", "note_send"])
def test_a_seat_that_cannot_be_read_is_asked_at_the_next_tick(
    stuck: Door, op: str, capsys: pytest.CaptureFixture[str]
) -> None:
    stuck.say[op] = [{"ok": False, "error": "seat_unreachable"}]
    before = stuck.stand.told()
    assert stuck.tick() == 0 and mark(stuck.stand) == "" and stuck.stand.told() == before
    assert "not paged" not in capsys.readouterr().out
    assert stuck.tick() == 1


# -- 3. a refusal ----------------------------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("op", "reply"),
    [
        ("note_preview", {"ok": True, "accepted": False, "reason": "not a sender it may answer"}),
        ("note_send", {"ok": True, "outcome": "refused", "job_id": "", "why": "a filing is not recorded"}),
        ("note_send", {"ok": False, "error": "forbidden", "message": "root only"}),
    ],
)
def test_a_refusal_is_for_good_and_said_once(
    stuck: Door, op: str, reply: dict[str, Any], capsys: pytest.CaptureFixture[str]
) -> None:
    stuck.say[op] = [{"ok": True, "reply": reply}]
    assert stuck.tick() == 0 and mark(stuck.stand) == "refused"
    before = len(stuck.asked)
    assert stuck.tick() == stuck.tick() == 0 and len(stuck.asked) == before
    assert capsys.readouterr().out.count(f"STUCK {ROW} refused") == 1


# -- 4. old endings --------------------------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("ago", "words"), [(60.0, 1), (stuck_word.FRESH_S - 60, 1), (stuck_word.FRESH_S + 60, 0), (9 * 86400.0, 0)]
)
def test_only_an_ending_of_the_last_two_hours_is_answered(stuck: Door, ago: float, words: int) -> None:
    ended(stuck.stand, ago)
    assert stuck.tick() == words and bool(stuck.asked) == bool(words)


def test_an_old_ending_smd_has_just_read_is_still_old(stuck: Door) -> None:
    """FALSIFIER: go by the record's own time, which SMD's `hand_finish read` moves, and a person hears of a request of
    last week the moment SMD opens it."""
    ended(stuck.stand, 6 * 86400.0)
    assert hand_finish.read(stuck.stand.rec, stuck.stand.seat) == "read"
    assert time.time() - stuck.stand.rec.state["at"] < 60
    assert stuck.tick() == 0 and stuck.asked == []


def test_an_ending_with_no_line_of_when_gets_nothing(stuck: Door) -> None:
    for out in (stuck.stand.home / "outbox").iterdir():
        out.unlink()
    assert stuck.tick() == 0 and stuck.asked == []


# -- 5. SMD finishing by hand ----------------------------------------------------------------------------------------


def by_hand(stand: Stand) -> str:
    file = paper(stand, "")
    del file["task"]
    return hand_finish.save(stand.rec, stand.seat, result(file, message=WORK))


@pytest.mark.parametrize("read_again", [True, False])
def test_smd_finishes_by_hand_after_the_word_went(stuck: Door, read_again: bool) -> None:
    """``read_again`` False: SMD had read the conversation before the word went. FALSIFIER: take the word for a reply
    nobody has read, and the finished work is refused ``finish_answered_since``."""
    stand = stuck.stand
    assert hand_finish.read(stand.rec, stand.seat) == "read"
    assert stuck.tick() == 1
    if read_again:
        assert hand_finish.read(stand.rec, stand.seat) == "read"
    assert by_hand(stand) == "delivered" and stand.replies() == [WORK]


def test_a_persons_own_reply_after_the_word_still_stops_the_finish(stuck: Door) -> None:
    """FALSIFIER: with the word there, take everything sent since for it."""
    stand = stuck.stand
    assert hand_finish.read(stand.rec, stand.seat) == "read" and stuck.tick() == 1
    assert stand.seat.sent is not None
    said = f"{stuck_word.WORDS} The memo comes at noon."
    stand.seat.sent.append(stand.seat.message("by-hand", said, LATER, ours=True))
    assert by_hand(stand) == ANSWERED and not stand.sent() and not stand.replies()


def test_a_request_smd_has_finished_gets_nothing(stuck: Door) -> None:
    assert by_hand(stuck.stand) == "delivered"
    assert stuck.tick() == 0 and stuck.asked == []


# -- 6. another request in the same thread ---------------------------------------------------------------------------


@pytest.mark.parametrize("task", ["monitor", "task-monitor"])
def test_nothing_is_said_while_another_request_of_the_conversation_is_open(stuck: Door, task: str) -> None:
    stand = stuck.stand
    talk = take.conversation(stand.row_home)
    thread.whole(stand.row_home.with_name(OTHER) / take.CONVERSATION, talk + "\n")
    at = stand.home / "inbox" / f"{task}-20260105T110000-{OTHER}.md"
    at.write_text("Another.\n")
    assert stuck.tick() == 0 and stuck.asked == []
    thread.whole(stand.row_home.with_name(OTHER) / take.CONVERSATION, "another-conversation\n")
    assert stuck.tick() == 1


@pytest.mark.parametrize("again", [False, True])
def test_why_a_word_beside_a_request_at_work_does_harm(stand: Stand, again: bool) -> None:
    """What the rule above prevents, on the Coordinator as it is: the word sent while the other's work is checked costs one
    more paid Lead, and a request already sent back once goes to SMD."""
    stand.makes()
    stand.makes("worker again")
    stand.does["lead again"] = lambda: "1. Do it.\nLEAD: NO CHANGE"
    word = stand.seat.message("word", f"{stuck_word.WORDS}\nThanks,", LATER, ours=True)

    def goes() -> None:
        assert stand.seat.sent is not None
        if word not in stand.seat.sent:
            stand.seat.sent.append(word)

    if not again:
        stand.does["checker"] = goes
        assert stand.go() == "filed" and "lead again" in stand.steps()
        return
    first = stand.seat.message("late", "One more thing.", "2026-01-05T11:00:00.000Z")
    stand.does["checker"] = lambda: (
        stand.seat.mail["conv-1"].append(first) if first not in stand.seat.mail["conv-1"] else None
    )
    stand.does["lead again"] = lambda: (goes(), "1. Do it.\nLEAD: NO CHANGE")[1]
    assert stand.go() == f"person:{ANSWERED}"


def test_a_request_taken_after_the_word_went_reads_it_and_is_done(stand: Stand) -> None:
    assert stand.seat.sent is not None
    stand.seat.sent.append(stand.seat.message("word", f"{stuck_word.WORDS}\nThanks,", LATER, ours=True))
    stand.makes()
    assert stand.go() == "filed" and "lead again" not in stand.steps() and len(stand.replies()) == 1


def test_a_request_waiting_behind_the_stuck_one_starts_and_the_word_waits_for_it(
    stuck: Door, monkeypatch: pytest.MonkeyPatch
) -> None:
    started: list[str] = []
    monkeypatch.setattr(supervisor, "start", lambda _place, row: started.append(row))
    stand = stuck.stand
    stand.seat.add_row(OTHER)
    assert take.take(stand.seat, stand.row_home.with_name(OTHER), stand.settings) == take.TAKEN
    (stand.home / "inbox" / f"task-monitor-20260105T110000-{OTHER}.md").write_text("More.\n")
    assert supervisor.look(stand.place) and started == [OTHER]
    assert stuck.tick() == 0
    Record(stand.place, OTHER).close("filed")
    assert stuck.tick() == 1


def test_one_bad_record_holds_up_no_other(stuck: Door) -> None:
    bad = stuck.stand.rec.dir.with_name("01" + "A" * 24)
    bad.mkdir()
    (bad / "state.json").write_text("{")
    assert stuck.tick() == 1


# -- the real broker's note and hand-over ----------------------------------------------------------------------------


class Broker(BrokerSeat):
    def __call__(self, op: str, args: dict[str, Any]) -> dict[str, Any]:
        if not op.startswith("note_"):
            return super().__call__(op, args)
        self.ops.append(op)
        asked = {**args["request"], "action": op} | ({"send": True} if op == "note_preview" else {})
        try:
            return {"ok": True, "reply": self.broker.handle(asked, peer_pid=1, peer_uid=0)}
        except MsGraphTransportError as exc:  # its socket answers so (workspace_broker/server.py)
            return {"ok": True, "reply": {"ok": False, "error": type(exc).__name__}}


@pytest.fixture
def real(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> tuple[FakeMailbox, Broker, Record]:
    """Its Sent Items date a mail a few seconds back: one sent in the very second the work is delivered counts as sent
    after it, and the reply is refused."""
    monkeypatch.setattr(test_reply_binding, "NOW", datetime.now(timezone.utc) - timedelta(seconds=5))
    monkeypatch.setattr(handover, "switched_on", lambda: frozenset({"could_not_reply", "request"}))
    box = FakeMailbox()
    broker = _broker(tmp_path, box)
    owed = seat_row(str(broker.audit_db_path), GRAPH_ID, "request")
    return box, Broker(broker), Record(Place(tmp_path, "hermes-one", "", tmp_path), owed)


def test_the_brokers_own_note_goes_once_and_the_finished_reply_still_goes(
    real: tuple[FakeMailbox, Broker, Record],
) -> None:
    """The seat refuses a finished reply only for what was sent after the work was delivered."""
    box, seat, rec = real
    assert stuck_word.tell(rec, seat) == "sent" and len(box.replies()) == 1
    assert stuck_word.tell(rec, seat) == "sent" and len(box.replies()) == 1
    got = seat.broker.handle(
        {"action": "handover_deliver", "owed_id": rec.row, "form": "answer", "files": [], "message": WORK},
        peer_pid=1,
        peer_uid=0,
    )
    assert got == {"ok": True, "delivered": True}
    sent = seat.broker.handle(
        {"action": "job_note_send", "kind": "handover_job", "job_id": rec.row}, peer_pid=1, peer_uid=0
    )
    assert sent["outcome"] == "sent" and len(box.replies()) == 2


def test_the_brokers_send_with_no_answer_is_never_made_again(real: tuple[FakeMailbox, Broker, Record]) -> None:
    box, seat, rec = real
    box.post_status = 503
    assert stuck_word.tell(rec, seat) == ""
    box.post_status = None
    assert stuck_word.tell(rec, seat) not in ("", "sent") and len(box.replies()) == 1


def test_a_mailbox_the_broker_cannot_read_is_asked_again(real: tuple[FakeMailbox, Broker, Record]) -> None:
    box, seat, rec = real
    box.fail_reply_source_get = True
    assert stuck_word.tell(rec, seat) == "" and not box.replies()
    box.fail_reply_source_get = False
    assert stuck_word.tell(rec, seat) == "sent"
