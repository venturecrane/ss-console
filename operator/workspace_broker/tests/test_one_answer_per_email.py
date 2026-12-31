"""Two emails in one conversation are two requests: an answer to one never stops the other's, and
neither gets two (``thread_answered._answers``; 2026-12-16)."""

from __future__ import annotations

import json
import sqlite3
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

from workspace_broker import hand_reply, handover, handover_return, smd_owed, thread_answered
from workspace_broker.tests import test_reply_binding as T
from workspace_broker.tests.test_reply_binding import GRAPH_ID, IMID, LIT_YAML, NOW, FakeMailbox

SIBLING = "AAMkSIBLINGEMAIL00001="


class _Seat:
    """The broker, its mailbox, and a request nothing answered that the workspace has finished."""

    def __init__(self, tmp_path: Path, yaml_text: str = T.YAML) -> None:
        self.box = FakeMailbox()
        self.broker = T._broker(tmp_path, self.box, yaml_text)
        self.db = str(self.broker.audit_db_path)
        assert smd_owed.hand_over_no_reply(self.db, IMID)
        conn = sqlite3.connect(self.db)
        self.row = conn.execute("SELECT id FROM smd_owed").fetchone()[0]
        conn.close()
        handover_return.deliver(self.db, None, self.row, "answer", [], [], message="An invented answer.")

    def sent(self, sent_id: str, *, answered: str | None, outcome: str = "sent") -> None:
        """A message this mailbox sent in the conversation; ``answered``: the email the broker's own
        row says it replied to, None for one with no row (Outlook)."""
        at = T._iso(NOW - timedelta(hours=1))
        self.box.sent.append({"id": sent_id, "conversationId": "CONV-1", "sentDateTime": at})
        if answered is None:
            return
        meta = {"verb": "msgraph_reply", "outcome": outcome, "graph_message_id": sent_id, "in_reply_to": answered}
        conn = sqlite3.connect(self.db)
        with conn:
            conn.execute(
                "INSERT INTO audit_log (id, ts, action_type, actor, metadata) VALUES (?,?,?,?,?)",
                (sent_id, datetime.now(timezone.utc).isoformat(), "CONFIRM_SEND_DISPATCHED", "x", json.dumps(meta)),
            )
        conn.close()

    def workspace_replies(self) -> str:
        request = {"action": "task_note_send", "kind": "handover_job", "job_id": self.row}
        try:
            return str(self.broker.handle(request, peer_pid=1, peer_uid=0))
        except Exception as exc:  # noqa: BLE001 - the refusal's words are what is read
            return str(exc)


@pytest.fixture
def seat(tmp_path, monkeypatch) -> _Seat:
    monkeypatch.setattr(handover, "switched_on", lambda: frozenset({handover.NO_REPLY}))
    return _Seat(tmp_path)


@pytest.mark.parametrize("siblings", [1, 3])
def test_an_answer_to_the_other_email_does_not_stop_this_ones(seat, siblings) -> None:
    for n in range(siblings):
        seat.box.thread.append({"id": f"{SIBLING}{n}", "conversationId": "CONV-1"})
        seat.sent(f"S-{n}", answered=f"{SIBLING}{n}")
    seat.workspace_replies()
    assert len(seat.box.replies()) == 1


@pytest.mark.parametrize(
    "case",
    [
        "this email's",
        "this email's, not in Sent Items yet",
        "this email's, under the id it had before it was moved",
        "from Outlook",
        "one of three is Outlook",
        "not confirmed sent",
    ],
)
def test_this_emails_answer_or_one_nobody_can_place_stops_it(seat, case) -> None:
    seat.box.thread.append({"id": SIBLING, "conversationId": "CONV-1"})
    if case.startswith("this email's, under"):
        seat.sent("S-0", answered="AAMkTHISEMAILSOLDID01=")
    elif case.startswith("this email's"):
        seat.sent("S-0", answered=GRAPH_ID)
        if "not in" in case:
            seat.box.sent.clear()
    elif case == "not confirmed sent":
        seat.sent("S-0", answered=SIBLING, outcome="unknown")
    else:
        seat.sent("S-0", answered=None)
    if case == "one of three is Outlook":
        seat.sent("S-1", answered=SIBLING)
        seat.sent("S-2", answered=SIBLING)
    assert "second completion reply is refused" in seat.workspace_replies()
    assert seat.box.replies() == []


def test_a_task_that_ends_after_the_workspace_answered_sends_no_second_answer(tmp_path, monkeypatch) -> None:
    """The Operator's turn queued a litigation status task, the request was handed meanwhile, and the
    workspace's reply went out before the task ended."""
    monkeypatch.setattr(handover, "switched_on", lambda: frozenset({handover.NO_REPLY}))
    seat = _Seat(tmp_path, LIT_YAML)
    seat.workspace_replies()
    assert len(seat.box.replies()) == 1
    seat.box.sent.clear()  # the task ends later: nothing in the thread is newer than its finish
    task = T._litigation_task(tmp_path, ["running", "delivered"])
    with pytest.raises(Exception, match="already answered by the workspace"):
        T._send(seat.broker, {"kind": "litigation_job", "job_id": task})
    assert len(seat.box.replies()) == 1
    # Not quietly: the task's wake is not closed as answered, so its refused reply pages SMD
    # (``job_reply_undelivered``, or the reply watch), and what it filed stays on its ledger.
    assert hand_reply.thread_status(seat.broker, "litigation_job", task) == {"checked": True, "answered": ""}
    asked = {"action": "delivery_reply_status", "kind": "litigation_job", "job_id": task}
    assert seat.broker.handle(asked, peer_pid=1, peer_uid=0)["workspace_answered"] is True


@pytest.mark.parametrize("why", ["request", "could_not_reply"])
def test_an_email_that_asked_for_two_things_gets_both_answers(tmp_path, monkeypatch, why) -> None:
    """The memo it asked for went to the workspace; the litigation list it asked for ran as its own task."""
    monkeypatch.setattr(handover, "switched_on", lambda: frozenset({handover.REQUEST, handover.COULD_NOT_REPLY}))
    box = FakeMailbox()
    broker = T._broker(tmp_path, box, LIT_YAML)
    db = str(broker.audit_db_path)
    if why == "request":
        env = {"lane": "drafting"}
        kind = handover.KIND_JOB_REQUEST
        assert smd_owed.record(db, None, kind, IMID, "a memo", page=False, document_class="memo", envelope=env)
    else:
        assert smd_owed.owe_not_fulfilled(db, lambda _row: "r", IMID, "looking_into")
    conn = sqlite3.connect(db)
    row = conn.execute("SELECT id FROM smd_owed").fetchone()[0]
    conn.close()
    handover_return.deliver(db, None, row, "answer", [], [], message="The memo part.")
    broker.handle({"action": "task_note_send", "kind": "handover_job", "job_id": row}, peer_pid=1, peer_uid=0)
    box.sent.clear()  # the task ends later: nothing in the thread is newer than its finish
    task = T._litigation_task(tmp_path, ["running", "delivered"])
    T._send(broker, {"kind": "litigation_job", "job_id": task})
    assert len(box.replies()) == 2


def test_the_thread_the_workspace_reads_says_which_email_each_of_ours_answered(seat) -> None:
    messages = [
        {"graph_message_id": "S-0", "ours": True},
        {"graph_message_id": "HAND", "ours": True},
        {"graph_message_id": GRAPH_ID, "ours": False},
    ]
    seat.sent("S-0", answered=SIBLING)
    thread_answered.say_what_each_answered(seat.db, messages)
    assert [m.get("answers") for m in messages] == [SIBLING, "", None]
