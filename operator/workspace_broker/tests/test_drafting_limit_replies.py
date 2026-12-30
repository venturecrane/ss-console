"""One reply about cost to an email, and the rest of that email still answered."""

from __future__ import annotations

import sqlite3
from contextlib import closing
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

import pytest

from workspace_broker import answered_since, thread_answered
from workspace_broker import drafting_usage_store as store
from workspace_broker.msgraph_ops import MsGraphRefused
from workspace_broker.tests import test_reply_binding as rb
from workspace_broker.tests.drafting_limit_kit import CAP_THREAD, LIMIT, Firm
from workspace_broker.tests.test_drafting_usage import TWO, owe

LONG_AGO = "2020-01-01T00:00:00Z"
TASK = {"updated_at": LONG_AGO}
UNANSWERED = {"updated_at": LONG_AGO, "since_request": True}


@pytest.fixture
def firm(tmp_path: Path, monkeypatch: Any) -> Firm:
    """Its Sent Items hold what was sent, each message under an id of its own that the send finds it by."""
    firm = Firm(tmp_path, monkeypatch)
    firm.spend(1000)

    def locate(_token: str, **_kw: Any) -> dict[str, str]:
        gid, thread = f"SENT-{len(firm.box.bodies)}", firm.box.message["conversationId"]
        firm.box.sent[-1] |= {
            "id": gid,
            "conversationId": thread,
            "sentDateTime": rb._iso(datetime.now(timezone.utc) + timedelta(seconds=2)),
        }
        return {"lookup": "ok", "graph_message_id": gid, "conversation_id": thread}

    assert firm.broker.msgraph is not None
    firm.broker.msgraph._locate_sent = locate  # type: ignore[method-assign]
    return firm


def _cost(firm: Firm, ref: str, asks_more: bool) -> bool:
    return firm.call("drafting_usage_read", message_ref=ref, asks_more=asks_more)["sent"]


def _ordinary(firm: Firm) -> None:
    anchor = {"kind": "graph_message", "graph_message_id": rb.GRAPH_ID}
    firm.call("msgraph_reply", payload={"message_id": rb.GRAPH_ID, "comment": "Your memo is coming."}, anchor=anchor)


def _refused(firm: Firm, row: dict[str, Any]) -> bool:
    """Whether a finished task's own reply, or a handed request's, is refused as answered already."""
    ops, db = firm.broker.msgraph, str(firm.broker.audit_db_path)
    assert ops is not None
    return bool(
        thread_answered.after_finish(ops, "A", "drafting_job", "x", row, CAP_THREAD, email=rb.GRAPH_ID, db_path=db)
    )


@pytest.mark.parametrize("cost_first", [True, False])
def test_the_rest_of_an_email_is_answered_before_or_after_its_cost(firm, cost_first):
    """FALSIFIER: count the cost reply as the email's answer, or refuse it once the email has one."""
    ref = firm.writes("Where are we on drafting this month? And where is my memo?")
    if cost_first:
        assert _cost(firm, ref, True)
        _ordinary(firm)
    else:
        _ordinary(firm)
        assert _cost(firm, ref, True)
    assert len(firm.replies()) == 2


def test_a_cost_reply_that_is_the_whole_answer_leaves_no_second(firm):
    ref = firm.writes("Where are we on drafting this month?")
    assert _cost(firm, ref, False)
    with pytest.raises(MsGraphRefused, match="already had its bound reply"):
        _ordinary(firm)
    assert len(firm.replies()) == 1


@pytest.mark.parametrize("first", [True, False])
@pytest.mark.parametrize("second", [True, False])
def test_an_email_never_gets_its_figures_twice(firm, first, second):
    ref = firm.writes("Where are we on drafting this month?")
    assert _cost(firm, ref, first)
    firm.box.sent.clear()  # as when Sent Items is slow to show it: the record alone refuses
    assert not _cost(firm, ref, second)
    assert len(firm.replies()) == 1


@pytest.mark.parametrize("row", [TASK, UNANSWERED])
def test_a_tasks_own_reply_still_goes_after_a_cost_reply(firm, row):
    ref = firm.writes("Where are we on drafting this month? And I need the memo.")
    assert _cost(firm, ref, True)
    assert not _refused(firm, row)
    _ordinary(firm)
    assert _refused(firm, row)


@pytest.mark.parametrize("claimed_after", [True, False])
def test_the_workspace_does_not_take_its_request_for_answered(firm, claimed_after):
    ref = firm.writes("Where are we on drafting this month? And I need the memo.")
    if claimed_after:
        assert _cost(firm, ref, True)
    owe(firm.folder, TWO, "drafting", thread=CAP_THREAD, claimed="2020-01-01T00:00:00.000Z", request_ref=ref)
    if not claimed_after:
        assert _cost(firm, ref, True)
    with closing(store.connect(firm.folder / "audit.db")) as conn:
        row = conn.execute("SELECT * FROM smd_owed WHERE id = ?", (TWO,)).fetchone()
        assert not answered_since.since_claim(conn, row)
        assert "SENT-1" in answered_since.ignored(conn, row)


def test_what_the_mailbox_sent_since_is_listed_without_the_cost_reply(firm, monkeypatch):
    from workspace_broker import firm_answer

    ref = firm.writes("Where are we on drafting this month? And I need the memo.")
    assert _cost(firm, ref, True)
    sent = [{"graph_message_id": "SENT-1"}, {"graph_message_id": "SENT-9"}]
    monkeypatch.setattr(firm_answer, "thread_after", lambda *_a: {"ok": True, "messages": [], "sent": sent})
    got = firm_answer.verb(firm.broker, "firm_answer_thread", {"request_ref": ref, "since": LONG_AGO}, 0, 0)
    assert [m["graph_message_id"] for m in got["sent"]] == ["SENT-9"]


def test_an_old_email_gets_no_cost_reply(firm):
    ref = firm.writes("Where are we on drafting this month?")
    firm.box.message["receivedDateTime"] = "2020-01-01T00:00:00Z"
    assert not _cost(firm, ref, True) and firm.replies() == []


@pytest.mark.parametrize("value", ["yes", 1, None])
def test_whether_an_email_asks_for_more_is_true_or_false(firm, value):
    ref = firm.writes("Where are we on drafting this month?")
    with pytest.raises(ValueError, match="asks_more"):
        firm.call("drafting_usage_read", message_ref=ref, asks_more=value)


def test_a_plain_yes_approves_the_amount_the_email_asked_for(firm):
    """FALSIFIER: work the amount out again from the setting, and a yes to $4,500 approves $5,500."""
    firm.spend(3500)
    with closing(sqlite3.connect(firm.folder / "audit.db")) as conn, conn:
        conn.execute("UPDATE drafting_usage_events SET conversation_id = ?", (CAP_THREAD,))
    firm.settings(LIMIT.replace("ask_step_usd: 1000", "ask_step_usd: 2000"))
    assert firm.approve("Yes")["outcome"] == "approved"
    assert firm.rows("SELECT usd FROM drafting_usage_events WHERE what = 'approval'") == [(4500.0,)]


def test_the_emails_one_bound_reply_still_goes_after_a_cost_reply(firm):
    ref = firm.writes("Where are we on drafting this month? And where is my memo?")
    assert _cost(firm, ref, True)
    binding = {"kind": "message", "internet_message_id": ref}
    firm.call("msgraph_reply_bound", binding=binding, payload={"comment": "Your memo is coming."})
    assert len(firm.replies()) == 2


def test_an_email_moved_after_its_cost_reply_is_still_owed_the_rest(firm):
    """Graph gives a moved email a new id, so nothing in the thread has the id the cost reply was placed on."""
    ref = firm.writes("Where are we on drafting this month? And I need the memo.")
    assert _cost(firm, ref, True)
    firm.box.message["id"] = "MOVED"
    ops, db = firm.broker.msgraph, str(firm.broker.audit_db_path)
    assert ops is not None
    assert not thread_answered.after_finish(
        ops, "A", "handover_job", "x", UNANSWERED, CAP_THREAD, email="MOVED", db_path=db
    )
