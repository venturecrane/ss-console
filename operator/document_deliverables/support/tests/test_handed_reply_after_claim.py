"""A reply sent in a handed request row's thread after the workspace claimed it, which the runner's agent could not
have seen, stops the finish before anything is filed or sent (handover_finish ``answered_since``): the row runs again
once with that reply in its thread, a second such reply ends it ``work_not_finished``, and an Operator that does not
know the check holds the finish. The seat here is the real broker for every handed request verb; filing and the delivery
are recorded, never done. Every value is invented.

2026-12-15: a second email in a thread was answered by hand while the first email's task ran; the finish would have
filed and replied beside that answer.
"""

from __future__ import annotations

import json
import sqlite3
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

import pytest

from workspace_broker import handed, smd_owed
from workspace_broker.tests.test_reply_binding import (
    ADMIN,
    BY_GRAPH_ID,
    GRAPH_ID,
    INBOX,
    MAILBOX,
    FakeMailbox,
    _broker,
    _send,
)

from document_deliverables.support import finish_from, handed_finish, handed_task, handed_staged

NOW = datetime.now(timezone.utc)
OPENED, CLAIMED = (handed.stamp(NOW - timedelta(hours=h)) for h in (2, 1))
SHA = "e" * 64
ROOT = {"peer_pid": 1, "peer_uid": 0}
HAND_REPLY = "The invented notice was filed this morning; nothing else is needed."
DONE = ("file", "handover_deliver", "read_sha")


class BrokerSeat:
    """Every handed request verb answered by the real broker; a filing or a delivery only recorded."""

    def __init__(self, broker: Any) -> None:
        self.broker, self.ops = broker, []

    def __call__(self, op: str, args: dict[str, Any]) -> dict[str, Any]:
        self.ops.append(op)
        if op.startswith("handover_") and op != "handover_deliver":
            # ``tasks.handed_seat`` on the Operator asks the broker for it by this name.
            action = op.replace("handover_", "handed_", 1)
            got = self.broker.handle({"action": action, **args}, **ROOT)
            # A seat released with the lead's own reply (#4722 adds this to every row read).
            return {"supports": ["message"], **got} if op == "handover_row" else got
        if op == "matter_folders":  # each folder named is made (matter_folders.py)
            return {"ok": True, "folders": [], "files": []}
        return {"ok": True, "reply": "sent", "folder_id": "fo-1", "file_id": "fi-1", "bytes": 5, "sha256": SHA}


def _row(path: str, ref: str, reason: str = "could_not_reply") -> str:
    """An open row on the email ``ref`` in thread CONV-1, opened and claimed an hour before now."""
    assert smd_owed.owe_not_fulfilled(path, lambda r: "row", ref, "looking_into") is True
    conn = sqlite3.connect(path)
    try:
        owed = conn.execute("SELECT id FROM smd_owed WHERE request_ref = ?", (ref,)).fetchone()[0]
        with conn:
            conn.execute(
                "UPDATE smd_owed SET reason = ?, created_at = ?, claimed_at = ?, conversation_id = 'CONV-1', "
                "request_graph_id = ? WHERE id = ?",
                (reason, OPENED, CLAIMED, ref, owed),
            )
    finally:
        conn.close()
    return owed


def _hand_reply_in_sent_items(box: FakeMailbox, at: datetime) -> None:
    box.thread.append(
        {"id": "AAMkHANDREPLY000001=", "conversationId": "CONV-1", "parentFolderId": "SENTITEMSID", "isDraft": False,
         "from": {"emailAddress": {"address": MAILBOX}}, "subject": "Re: invented notice",
         "receivedDateTime": at.strftime("%Y-%m-%dT%H:%M:%SZ"), "body": {"contentType": "text", "content": HAND_REPLY}}
    )  # fmt: skip


@pytest.fixture
def world(tmp_path: Path, monkeypatch):
    monkeypatch.setattr(handed, "switched_on", lambda: frozenset({"could_not_reply"}))
    monkeypatch.setenv(handed_staged.INBOX_ENV, str(tmp_path / "inbox"))
    box = FakeMailbox()
    broker = _broker(tmp_path, box)
    return tmp_path, box, broker


def _finish(tmp_path: Path, monkeypatch, owed: str, seat: Any) -> str:
    home, out = tmp_path / "homes" / owed, tmp_path / "homes" / owed / "staged"
    if not out.exists():
        (out / "filed").mkdir(parents=True)
        (out / "filed" / "letter.docx").write_bytes(b"inven")
        (out / "record.json").write_text(json.dumps({"files": [{"file_id": "held-1", "name": "Invented.docx"}]}))
        (home / handed_finish.CHECK_JSON).write_text(json.dumps({"ok": True, "sha256": [SHA]}))
    manifest = {"matter_id": "", "filings": [{"kind": "new", "name": "Invented.docx", "sha256": SHA, "bytes": 5,
                "kept": "letter.docx", "dry_file_id": "held-1", "folder_name": "Invented Folder"}]}  # fmt: skip
    monkeypatch.setattr(finish_from, "check_outputs", lambda _o, _out: json.loads(json.dumps(manifest)))
    monkeypatch.setattr(finish_from, "before_filing", lambda *_a: "")
    return handed_finish.finish_handed(owed, out=out, home=home, seat=seat, claims=tmp_path / "claims")


def _thread(tmp_path: Path, owed: str) -> str:
    return (tmp_path / "homes" / owed / "inputs" / "request" / "thread.txt").read_text()


@pytest.mark.parametrize("recorded", [True, False], ids=["bound_reply_recorded", "recorded_nowhere_but_the_mailbox"])
def test_a_hand_reply_sent_after_the_claim_files_and_sends_nothing_and_the_row_runs_again(
    world, monkeypatch, recorded
) -> None:
    """(d) FALSIFIER (origin/main): the finish never asks, and files and replies beside the person's hand answer.
    Recorded nowhere but the mailbox is today's Operator: a reply sent before the seat recorded what it answered."""
    tmp_path, box, broker = world
    owed = _row(str(broker.audit_db_path), GRAPH_ID)
    if recorded:
        _send(broker, BY_GRAPH_ID)  # the hand answer, after the claim, through the broker's own bound reply
    _hand_reply_in_sent_items(box, NOW - timedelta(minutes=30))
    seat = BrokerSeat(broker)
    assert _finish(tmp_path, monkeypatch, owed, seat) == handed_finish.ANSWERED
    assert not set(DONE) & set(seat.ops) and "handover_end" not in seat.ops  # nothing filed, nothing sent
    assert HAND_REPLY in _thread(tmp_path, owed)  # queued again, with the reply in the thread it is read from
    home = tmp_path / "homes" / owed
    assert not (home / handed_staged.FINISH_HOME).exists()
    # Run again with that reply read: nothing new after the new claim, so the finish goes on to file.
    seat = BrokerSeat(broker)
    assert _finish(tmp_path, monkeypatch, owed, seat) not in (handed_finish.ANSWERED, handed_finish.UNREAD)
    assert "handover_answered" in seat.ops and "file" in seat.ops


def test_a_second_hand_reply_after_the_row_ran_again_ends_it_work_not_finished(world, monkeypatch) -> None:
    tmp_path, box, broker = world
    owed = _row(str(broker.audit_db_path), GRAPH_ID)
    _send(broker, BY_GRAPH_ID)
    _hand_reply_in_sent_items(box, NOW - timedelta(minutes=30))
    assert _finish(tmp_path, monkeypatch, owed, BrokerSeat(broker)) == handed_finish.ANSWERED
    conn = sqlite3.connect(broker.audit_db_path)
    try:
        with conn:  # the work ran again from a claim before a second hand answer
            conn.execute("UPDATE smd_owed SET claimed_at = ? WHERE id = ?", (CLAIMED, owed))
    finally:
        conn.close()
    seat = BrokerSeat(broker)
    assert _finish(tmp_path, monkeypatch, owed, seat).startswith("finish_refused:answered_again")
    assert not set(DONE) & set(seat.ops) and "handover_end" in seat.ops


def test_a_hand_reply_sent_before_the_claim_lets_the_row_run_with_that_reply_in_its_thread(world, monkeypatch) -> None:
    """The agent judges from the thread: a reply before the claim is in its inputs, and the finish is not stopped.
    FALSIFIER (origin/main): the thread keeps only messages the mailbox received, and the agent never sees it."""
    tmp_path, box, broker = world
    owed = _row(str(broker.audit_db_path), GRAPH_ID)
    _hand_reply_in_sent_items(box, NOW - timedelta(hours=1, minutes=30))
    conn = sqlite3.connect(broker.audit_db_path)
    try:
        with conn:
            conn.execute("UPDATE smd_owed SET claimed_at = '' WHERE id = ?", (owed,))
    finally:
        conn.close()
    seat = BrokerSeat(broker)
    _send(broker, BY_GRAPH_ID)  # the hand answer, before the workspace's claim
    row = seat("handover_row", {"owed_id": owed})["row"]  # the claim
    request, thread = handed_task.read_request(seat, row)
    assert HAND_REPLY in thread and MAILBOX in thread  # the agent's inputs hold the reply already given
    assert handed_finish.answered_since(seat, tmp_path / "homes" / owed, row) == ""  # the row runs


@pytest.mark.parametrize("recorded", [True, False], ids=["bound_reply_recorded", "recorded_nowhere_but_the_mailbox"])
def test_one_hand_reply_in_a_two_email_thread_stops_both_rows_finishes(world, monkeypatch, recorded) -> None:
    """Two firm emails in one thread, each its own open row (the first a could_not_reply), and one later hand reply
    sent to the later email only: neither row files nor sends.
    FALSIFIER: count a reply only for the row whose email it answered and the earlier row files beside it."""
    tmp_path, box, broker = world
    first = _row(str(broker.audit_db_path), "AAMkEARLIEREMAIL00001=")
    box.thread.append(
        {"id": "AAMkEARLIEREMAIL00001=", "conversationId": "CONV-1", "parentFolderId": INBOX, "isDraft": False,
         "from": {"emailAddress": {"address": ADMIN}}, "subject": "invented notice",
         "receivedDateTime": (NOW - timedelta(hours=3)).strftime("%Y-%m-%dT%H:%M:%SZ"),
         "body": {"contentType": "text", "content": "Please draft the invented memo."}}
    )  # fmt: skip
    later = _row(str(broker.audit_db_path), GRAPH_ID, reason="request")
    if recorded:
        _send(broker, BY_GRAPH_ID)  # one hand reply, its target the later email
    _hand_reply_in_sent_items(box, NOW - timedelta(minutes=30))
    for owed in (first, later):
        seat = BrokerSeat(broker)
        assert _finish(tmp_path, monkeypatch, owed, seat) == handed_finish.ANSWERED, owed
        assert not set(DONE) & set(seat.ops) and "handover_end" not in seat.ops  # (e) and code closes neither
        assert HAND_REPLY in _thread(tmp_path, owed)  # each row's agent reads the reply and judges what is left


@pytest.mark.parametrize(
    "refusal",
    [{"ok": False, "error": "usage"}, {"ok": False, "error": "unknown_action"}, {"ok": False, "error": "no_such_op"},
     {"ok": True}],
    ids=["seat_runner_without_it", "broker_without_it", "workspace_seat_without_it", "no_answer"],
)  # fmt: skip
def test_an_operator_without_the_answered_check_files_and_sends_nothing(world, monkeypatch, refusal) -> None:
    """Workspace code goes live at merge; the Operator follows within the hour. Until it knows ``handover_answered``
    the finish is held, never run: nothing filed or sent, nothing ended, tried again next tick."""
    tmp_path, _box, broker = world
    owed = _row(str(broker.audit_db_path), GRAPH_ID)

    class OldSeat(BrokerSeat):
        def __call__(self, op: str, args: dict[str, Any]) -> dict[str, Any]:
            if op == "handover_answered":
                self.ops.append(op)
                return dict(refusal)
            return super().__call__(op, args)

    seat = OldSeat(broker)
    assert _finish(tmp_path, monkeypatch, owed, seat) == handed_finish.UNREAD
    assert not set(DONE) & set(seat.ops) and "handover_end" not in seat.ops
    assert handed_finish.UNREAD.startswith("handover_row_")  # bin/ops-supervisor: held, tried again next tick


def test_an_operator_whose_mailbox_cannot_be_read_waits_files_nothing_and_closes_nothing(world, monkeypatch) -> None:
    """(a) At the finish: the thread cannot be read, so whether a person answered meanwhile is unknown. Nothing is
    filed or sent, the row is not ended, and the finish is held to be tried again next tick."""
    tmp_path, box, broker = world
    owed = _row(str(broker.audit_db_path), GRAPH_ID)
    box.inbox_status = 503
    seat = BrokerSeat(broker)
    assert _finish(tmp_path, monkeypatch, owed, seat) == handed_finish.UNREAD
    assert not set(DONE) & set(seat.ops) and "handover_end" not in seat.ops
    conn = sqlite3.connect(broker.audit_db_path)
    try:
        assert conn.execute("SELECT closed_at FROM smd_owed WHERE id = ?", (owed,)).fetchone()[0] is None
    finally:
        conn.close()
