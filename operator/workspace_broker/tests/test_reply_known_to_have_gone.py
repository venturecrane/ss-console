"""A reply is called sent, and has a time, only when it is known to have gone. Through the real broker and the fake
mailbox. Every value is invented."""

from __future__ import annotations

import sqlite3

import pytest

from workspace_broker import handed_return, reply_binding
from workspace_broker.tests.test_handed_return import _delivered
from workspace_broker.tests.test_reply_binding import FakeMailbox, _broker, _call, _drafting_task


def _reply_time(broker) -> str | None:
    conn = sqlite3.connect(str(broker.audit_db_path))
    ((at,),) = conn.execute("SELECT reply_sent_at FROM handed_deliveries").fetchall()
    conn.close()
    return at


class NoAnswer(FakeMailbox):
    """The mail system takes the reply's POST and never answers."""

    def __call__(self, request, timeout=None):
        if request.method == "POST" and request.full_url.endswith("/reply") and self.post_status is None:
            self.calls.append((request.method, request.full_url))
            raise TimeoutError("timed out")
        return super().__call__(request, timeout)


@pytest.mark.parametrize("fault", ["refused with a 503", "no answer", "the broker stopped at the send"])
def test_a_reply_that_may_not_have_gone_is_never_called_sent(tmp_path, monkeypatch, fault) -> None:
    """FALSIFIER: answer already_sent from a claim's being there, and the request closes with no reply; write the
    reply's time before the send, and it reads as replied to."""
    owed = _delivered(tmp_path, monkeypatch)
    box = NoAnswer() if fault == "no answer" else FakeMailbox()
    box.post_status = 503 if "503" in fault else None
    broker = _broker(tmp_path, box)
    send = {"action": "task_note_send", "kind": "handed_task", "task_id": owed}
    if "stopped" in fault:
        with monkeypatch.context() as dying:
            real = FakeMailbox.__call__

            def dies(self, request, timeout=None):
                if request.method == "POST" and request.full_url.endswith("/reply"):
                    raise SystemExit
                return real(self, request, timeout)

            dying.setattr(FakeMailbox, "__call__", dies)
            with pytest.raises(SystemExit):
                broker.handle(send, peer_pid=1, peer_uid=0)
    else:
        assert broker.handle(send, peer_pid=1, peer_uid=0)["outcome"] == "unknown"
    posts = len(box.replies())
    assert _reply_time(broker) is None
    again = _broker(tmp_path, FakeMailbox())  # started again, and the mail system is well
    for _ in range(2):
        assert again.handle(send, peer_pid=1, peer_uid=0)["outcome"] == "unknown"
    assert len(box.replies()) == posts <= 1 and again.msgraph._opener.replies() == []
    assert _reply_time(again) is None


def test_a_reply_that_went_has_its_time_and_a_repeat_is_already_sent(tmp_path, monkeypatch) -> None:
    owed = _delivered(tmp_path, monkeypatch)
    broker = _broker(tmp_path, FakeMailbox())
    send = {"action": "task_note_send", "kind": "handed_task", "task_id": owed}
    assert _reply_time(broker) is None
    assert broker.handle(send, peer_pid=1, peer_uid=0)["outcome"] == "sent"
    at = _reply_time(broker)
    assert at and broker.handle(send, peer_pid=1, peer_uid=0)["outcome"] == "already_sent"
    assert _reply_time(broker) == at


def test_a_time_that_cannot_be_written_never_makes_a_sent_reply_a_failed_one(tmp_path, monkeypatch) -> None:
    owed = _delivered(tmp_path, monkeypatch)
    box = FakeMailbox()
    broker = _broker(tmp_path, box)
    real, asked = handed_return.HandedLedger.mark_replied, []

    def once(self, *a):
        asked.append(a)
        if len(asked) > 1:
            raise sqlite3.OperationalError("database is locked")
        return real(self, *a)

    monkeypatch.setattr(handed_return.HandedLedger, "mark_replied", once)
    send = {"action": "task_note_send", "kind": "handed_task", "task_id": owed}
    assert broker.handle(send, peer_pid=1, peer_uid=0)["outcome"] == "sent"
    assert broker.handle(send, peer_pid=1, peer_uid=0)["outcome"] == "already_sent" and len(box.replies()) == 1


def test_a_drafting_tasks_reply_that_may_not_have_gone_is_never_called_sent(tmp_path) -> None:
    """The variation: another kind, on its own ledger, asked by the runner, by the gateway's turn and by a rewake."""
    task = _drafting_task(tmp_path, ["running", "delivered"])
    box = FakeMailbox()
    box.post_status = 502
    broker = _broker(tmp_path, box)
    send = {"action": "task_note_send", "kind": "drafting_task", "task_id": task}
    assert broker.handle(send, peer_pid=1, peer_uid=0)["outcome"] == "unknown"
    box.post_status = None
    assert broker.handle(send, peer_pid=1, peer_uid=0)["outcome"] == "unknown" and len(box.replies()) == 1
    bound = _call(broker, "msgraph_reply_bind", {"kind": "drafting_task", "task_id": task})
    assert (bound["bound"], bound["code"]) == (False, "reply_unknown")
    status = {"action": "delivery_reply_status", "kind": "drafting_task", "task_id": task, "thread": True}
    assert broker.handle(status, peer_pid=1, peer_uid=0)["thread"] == {"checked": False, "answered": ""}
    assert reply_binding.task_ledger(broker, "drafting_task").read(task)["reply_sent_at"] is None
