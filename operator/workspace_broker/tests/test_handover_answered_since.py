"""What counts as a reply in a handed request row's thread after its claim (``answered_since.py``), read by the
workspace's finish through ``handed_answered`` before anything is filed or sent. Code never closes a row on it:
the claim is untouched by a read, and a row is closed only by its delivery or its ending.

2026-12-15: a request was answered by hand through the broker's own bound reply (CONFIRM_SEND_DISPATCHED, no
REPLY_SENT) while its handed request row was worked; filing the work would have sent a second answer. Every value is
invented.
"""

from __future__ import annotations

import json
import sqlite3
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

from workspace_broker import answered_since, handover, handover_return, smd_owed
from workspace_broker.tests.test_reply_binding import (
    BY_GRAPH_ID,
    GRAPH_ID,
    MAILBOX,
    FakeMailbox,
    _broker,
    _rows,
    _send,
)

ANSWER = [{"sentence": "The deposition is set for March 4.", "file_name": "Notice.pdf", "page": 2}]
_NOW = datetime.now(timezone.utc)
#: Before any audit row these tests write (each stamped now): the rows' order, never a fixed date.
OPENED, CLAIMED = (handover.stamp(_NOW - timedelta(hours=h)) for h in (2, 1))
ROOT = {"peer_pid": 1, "peer_uid": 0}


def _could_not_row(tmp_path: Path, monkeypatch, ref: str = GRAPH_ID) -> tuple[str, str]:
    """A could_not_reply row (a "Let me look into that" reply on the email), opened and claimed before the tests'
    audit rows."""
    monkeypatch.setattr(handover, "switched_on", lambda: frozenset({"could_not_reply"}))
    path = str(tmp_path / "audit.db")
    assert smd_owed.owe_not_fulfilled(path, lambda r: "row", ref, "looking_into") is True
    conn = sqlite3.connect(path)
    try:
        owed = conn.execute("SELECT id FROM smd_owed WHERE request_ref = ?", (ref,)).fetchone()[0]
        with conn:
            conn.execute(
                "UPDATE smd_owed SET created_at = ?, claimed_at = ?, conversation_id = 'CONV-1', "
                "request_graph_id = ? WHERE id = ?",
                (OPENED, CLAIMED, ref, owed),
            )
    finally:
        conn.close()
    return path, owed


def _sent(box: FakeMailbox, n: int, *, after_claim: bool = True) -> dict:
    """A message the Operator's mailbox sent in the conversation, as Graph lists it (Sent Items), recorded by no
    audit row of the seat's: a hand reply, or one sent before the seat recorded what a reply answered."""
    at = datetime.now(timezone.utc) if after_claim else _NOW - timedelta(hours=3)
    m = {"id": f"AAMkSENT{n:04d}=", "from": {"emailAddress": {"address": MAILBOX}}, "conversationId": "CONV-1",
         "receivedDateTime": at.strftime("%Y-%m-%dT%H:%M:%SZ"), "isDraft": False,
         "internetMessageId": f"<sent{n}@mail.firm.example>", "parentFolderId": "SENTITEMSID"}  # fmt: skip
    box.thread.append(m)
    return m


def _asked(broker, owed: str) -> dict:
    return broker.handle({"action": "handed_answered", "owed_id": owed}, **ROOT)


def _claimed_at(path: str, owed: str) -> str:
    conn = sqlite3.connect(path)
    try:
        return conn.execute("SELECT claimed_at FROM smd_owed WHERE id = ?", (owed,)).fetchone()[0]
    finally:
        conn.close()


def test_a_hand_reply_sent_after_the_claim_is_found_and_nothing_is_closed(tmp_path, monkeypatch) -> None:
    """FALSIFIER: count only REPLY_SENT and the broker's own bound reply (which writes none) is never seen."""
    path, owed = _could_not_row(tmp_path, monkeypatch)
    box = FakeMailbox()
    broker = _broker(tmp_path, box)
    assert _asked(broker, owed) == {"ok": True, "answered": False}
    _send(broker, BY_GRAPH_ID)  # the hand answer, through the broker's own bound reply
    (sent,) = _rows(broker, "CONFIRM_SEND_DISPATCHED")
    assert (sent["in_reply_to"], sent["conversation_id"]) == (GRAPH_ID, "CONV-1") and _rows(broker, "REPLY_SENT") == []
    assert _asked(broker, owed) == {"ok": True, "answered": True}
    assert _claimed_at(path, owed) == CLAIMED  # a read moves nothing
    assert handover_return.read_open(path, owed)["closed_at"] is None  # and closes nothing: the agent judges
    moved = broker.handle({"action": "handed_answered", "owed_id": owed, "reclaim": True}, **ROOT)
    assert moved["ok"] and _claimed_at(path, owed) == moved["claimed_at"] > CLAIMED
    assert _asked(broker, owed) == {"ok": True, "answered": False}  # the reply is now before the claim


def test_a_hand_reply_sent_before_the_claim_does_not_stop_the_row(tmp_path, monkeypatch) -> None:
    """The agent read that reply in its thread at the claim: only a reply after the claim stops a finish."""
    path, owed = _could_not_row(tmp_path, monkeypatch)
    broker = _broker(tmp_path, FakeMailbox())
    _send(broker, BY_GRAPH_ID)
    conn = sqlite3.connect(path)
    try:
        with conn:
            conn.execute("UPDATE smd_owed SET claimed_at = '9999-12-31T00:00:00.000Z' WHERE id = ?", (owed,))
    finally:
        conn.close()
    assert _asked(broker, owed) == {"ok": True, "answered": False}


def test_a_looking_into_reply_is_not_counted(tmp_path, monkeypatch) -> None:
    path, owed = _could_not_row(tmp_path, monkeypatch)
    broker = _broker(tmp_path, FakeMailbox())
    broker.ledger.append(
        {
            "action_type": "REPLY_SENT",
            "actor": "operator",
            "metadata": json.dumps({"in_reply_to": GRAPH_ID, "could_not": "looking_into", "session_id": "s-1"}),
        }
    )
    assert _asked(broker, owed) == {"ok": True, "answered": False}


def test_a_rows_own_reply_is_not_counted(tmp_path, monkeypatch) -> None:
    """FALSIFIER: count every bound reply and a row's own delivery reply stops the row it delivered."""
    _path, owed = _could_not_row(tmp_path, monkeypatch)
    own = {"verb": "msgraph_reply_bound", "outcome": "sent", "in_reply_to": GRAPH_ID,
           "reply_binding": f"handover_job:{owed}:1:delivered"}  # fmt: skip
    other = {**own, "reply_binding": "handover_job:01JOTHERROW000000000000000:1:delivered"}
    row = {"id": owed, "conversation_id": "CONV-1"}
    assert answered_since.answer("CONFIRM_SEND_DISPATCHED", own, row, frozenset({GRAPH_ID})) is False
    assert answered_since.answer("CONFIRM_SEND_DISPATCHED", other, row, frozenset({GRAPH_ID})) is True


def test_one_hand_reply_to_the_later_email_stops_both_emails_open_rows(tmp_path, monkeypatch) -> None:
    """Two firm emails in one thread, each with its own open row (the first a could_not_reply), and ONE later hand
    reply whose target is the later email only: both rows' finish reads find it.
    FALSIFIER: match a reply only to the row whose email is its target and the earlier row files beside it."""
    earlier = "AAMkEARLIEREMAIL00001="
    path, first = _could_not_row(tmp_path, monkeypatch, earlier)
    _path, later = _could_not_row(tmp_path, monkeypatch, GRAPH_ID)
    conn = sqlite3.connect(path)
    try:
        with conn:
            conn.execute("UPDATE smd_owed SET reason = 'request' WHERE id = ?", (later,))
    finally:
        conn.close()
    broker = _broker(tmp_path, FakeMailbox())
    _send(broker, BY_GRAPH_ID)  # to the later email only
    assert _asked(broker, first) == {"ok": True, "answered": True}
    assert _asked(broker, later) == {"ok": True, "answered": True}
    # Joined by the emails the seat recorded in the conversation, even with no conversation on the reply itself.
    meta = {"verb": "msgraph_reply_bound", "outcome": "sent", "in_reply_to": GRAPH_ID}
    conn = sqlite3.connect(path)
    conn.row_factory = sqlite3.Row
    try:
        row = handover_return.read_open(path, first)
        assert answered_since.answer("CONFIRM_SEND_DISPATCHED", meta, row, answered_since.targets(conn, row))
    finally:
        conn.close()


def test_a_closed_row_is_refused_and_an_unread_ledger_files_nothing(tmp_path, monkeypatch) -> None:
    path, owed = _could_not_row(tmp_path, monkeypatch)
    broker = _broker(tmp_path, FakeMailbox())
    assert handover_return.deliver(path, None, owed, "answer", [], ANSWER)["delivered"] is True
    assert _asked(broker, owed) == {"ok": False, "error": "already_delivered"}
    _path, other = _could_not_row(tmp_path, monkeypatch, "AAMkANOTHERROW000001=")
    conn = sqlite3.connect(path)
    try:
        with conn:
            conn.execute("ALTER TABLE audit_log RENAME TO audit_log_gone")
    finally:
        conn.close()
    assert _asked(broker, other) == {"ok": False, "error": "ledger_unread"}


@pytest.mark.parametrize(
    ("action_type", "meta", "answers"),
    [
        ("REPLY_SENT", {"in_reply_to": GRAPH_ID}, True),
        ("REPLY_SENT", {"message_id": GRAPH_ID, "could_not": "not_found"}, True),
        ("REPLY_SENT", {"in_reply_to": GRAPH_ID, "could_not": "looking_into"}, False),
        ("REPLY_SENT", {"in_reply_to": "AAMkANOTHEREMAIL0002="}, False),
        ("CONFIRM_SEND_DISPATCHED", {"verb": "msgraph_reply_bound", "outcome": "sent", "in_reply_to": GRAPH_ID}, True),
        ("CONFIRM_SEND_DISPATCHED", {"verb": "msgraph_reply_bound", "outcome": "sent",
                                     "in_reply_to": "AAMkUNSEEN0003=", "conversation_id": "CONV-1"}, True),
        ("CONFIRM_SEND_DISPATCHED", {"verb": "msgraph_reply_bound", "outcome": "sent",
                                     "in_reply_to": "AAMkUNSEEN0003=", "conversation_id": "CONV-2"}, False),
        ("CONFIRM_SEND_DISPATCHED", {"verb": "msgraph_reply", "outcome": "sent", "in_reply_to": GRAPH_ID}, False),
        ("CONFIRM_SEND_DISPATCHED", {"verb": "msgraph_reply_bound", "outcome": "error", "in_reply_to": GRAPH_ID}, False),
        ("REPLY_HELD", {"message_id": GRAPH_ID}, False),
    ],
)  # fmt: skip
def test_what_counts_as_a_reply(action_type: str, meta: dict, answers: bool) -> None:
    """The overlay's own reply verb (msgraph_reply) always writes REPLY_SENT too, which carries its could_not
    stamp: only the broker's bound reply is read from its dispatched row."""
    row = {"id": "01JR0W0000000000000000000A", "conversation_id": "CONV-1"}
    assert answered_since.answer(action_type, meta, row, frozenset({GRAPH_ID})) is answers


def test_a_reply_recorded_without_the_email_it_answered_is_found_in_the_mailbox(tmp_path, monkeypatch) -> None:
    """Today's shape: a reply the seat sent before it recorded ``in_reply_to`` (a bound reply's dispatched row
    names neither the email nor the conversation), or one no audit row names at all. The mailbox shows it sent
    in the row's conversation after the claim: it counts. FALSIFIER: read only the audit log and it is missed."""
    _path, owed = _could_not_row(tmp_path, monkeypatch)
    box = FakeMailbox()
    broker = _broker(tmp_path, box)
    broker.ledger.append({"action_type": "CONFIRM_SEND_DISPATCHED", "actor": "broker", "metadata": json.dumps(
        {"verb": "msgraph_reply_bound", "outcome": "sent", "reply_binding": "message:invented:1"})})  # fmt: skip
    assert _asked(broker, owed) == {"ok": True, "answered": False}  # the audit row alone says nothing
    _sent(box, 1, after_claim=False)
    assert _asked(broker, owed) == {"ok": True, "answered": False}  # sent before the claim: the agent read it
    _sent(box, 2)
    assert _asked(broker, owed) == {"ok": True, "answered": True}
    assert handover_return.read_open(_path, owed)["closed_at"] is None


def test_the_look_into_promise_and_the_rows_own_reply_in_the_mailbox_do_not_count(tmp_path, monkeypatch) -> None:
    """The mailbox shows two messages sent after the claim: the Operator's "Let me look into that" (its REPLY_SENT
    names the sent message) and the row's own delivery reply. Neither answers: the row proceeds.
    FALSIFIER: count every message the mailbox sent and the promise sends the work back."""
    _path, owed = _could_not_row(tmp_path, monkeypatch)
    box = FakeMailbox()
    broker = _broker(tmp_path, box)
    promise, own = _sent(box, 1), _sent(box, 2)
    broker.ledger.append({"action_type": "REPLY_SENT", "actor": "operator", "metadata": json.dumps(
        {"in_reply_to": "AAMkELSEWHERE0001=", "could_not": "looking_into",
         "sent_message_id": promise["internetMessageId"]})})  # fmt: skip
    broker.ledger.append({"action_type": "CONFIRM_SEND_DISPATCHED", "actor": "broker", "metadata": json.dumps(
        {"verb": "msgraph_reply_bound", "outcome": "sent", "reply_binding": f"handover_job:{owed}:1:delivered",
         "in_reply_to": "AAMkELSEWHERE0001=", "graph_message_id": own["id"]})})  # fmt: skip
    assert _asked(broker, owed) == {"ok": True, "answered": False}
    _sent(box, 3)
    assert _asked(broker, owed) == {"ok": True, "answered": True}


def test_one_reply_in_the_mailbox_answers_both_emails_open_rows(tmp_path, monkeypatch) -> None:
    """Two firm emails in one thread, each with an open row, and ONE later reply that no audit row names: both
    rows' finish reads find it in the conversation."""
    path, first = _could_not_row(tmp_path, monkeypatch, "AAMkEARLIEREMAIL00001=")
    _path, later = _could_not_row(tmp_path, monkeypatch, GRAPH_ID)
    box = FakeMailbox()
    broker = _broker(tmp_path, box)
    assert (_asked(broker, first), _asked(broker, later)) == ({"ok": True, "answered": False},) * 2
    _sent(box, 1)
    assert (_asked(broker, first), _asked(broker, later)) == ({"ok": True, "answered": True},) * 2
    assert handover_return.read_open(path, first)["closed_at"] is None


def test_a_mailbox_that_cannot_be_read_is_no_answer(tmp_path, monkeypatch) -> None:
    """The thread cannot be read (Graph busy) or the seat has no mailbox: refused, so the finish files nothing."""
    _path, owed = _could_not_row(tmp_path, monkeypatch)
    box = FakeMailbox()
    box.inbox_status = 503
    assert _asked(_broker(tmp_path, box), owed) == {"ok": False, "error": "mailbox_unread"}
    broker = _broker(tmp_path, FakeMailbox())
    broker.msgraph = None
    assert _asked(broker, owed) == {"ok": False, "error": "no_mailbox"}
