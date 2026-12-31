"""The one answer about cost an email gets: who it reaches, and what else the email asked for still being owed."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

from document_deliverables.plumbing.thread import Row, _beside
from workspace_broker import drafting_usage_mail as mail
from workspace_broker import drafting_usage_store as store
from workspace_broker import thread_answered
from workspace_broker.msgraph_ops import MsGraphRefused
from workspace_broker.tests import test_reply_binding as rb
from workspace_broker.tests.drafting_limit_kit import CAP_THREAD, FIRST, SECOND, SMD, STAFF, Firm
from workspace_broker.tests.test_drafting_usage import ONE, TWO, deliver, owe

UNANSWERED = {"updated_at": "2020-01-01T00:00:00Z", "since_request": True}
PRIVATE = "Drafting usage is shared with the firm's administrators. Dana or Robin can ask me for it at any time."


@pytest.fixture
def firm(tmp_path: Path, monkeypatch: Any) -> Firm:
    firm = Firm(tmp_path, monkeypatch)
    firm.spend(1000)
    return firm


def _cost(firm: Firm, ref: str, asks_more: bool) -> bool:
    return firm.call("drafting_usage_read", message_ref=ref, asks_more=asks_more)["sent"]


def _ordinary(firm: Firm) -> None:
    anchor = {"kind": "graph_message", "graph_message_id": rb.GRAPH_ID}
    firm.call("msgraph_reply", payload={"message_id": rb.GRAPH_ID, "comment": "Your memo is coming."}, anchor=anchor)


def _copying(firm: Firm, *who: str) -> None:
    firm.box.message["ccRecipients"] = [{"emailAddress": {"address": a}} for a in who]


def _copied(firm: Firm) -> list[str]:
    return [r["emailAddress"]["address"] for b in firm.box.bodies for r in b["message"].get("ccRecipients") or []]


@pytest.mark.parametrize("cost_first", [True, False])
def test_the_rest_of_an_email_is_answered_before_or_after_its_cost(firm, cost_first):
    """FALSIFIER: send the figures into the thread, and the document asked for beside them is never delivered."""
    ref = firm.writes("Where are we on drafting this month? And where is my memo?")
    if not cost_first:
        _ordinary(firm)
    assert _cost(firm, ref, True)
    ops, db = firm.broker.msgraph, str(firm.broker.audit_db_path)
    refused = thread_answered.after_finish(
        ops, "A", "handover_job", "x", UNANSWERED, CAP_THREAD, email=rb.GRAPH_ID, db_path=db
    )
    if cost_first:
        assert not refused
        _ordinary(firm)
    (one,) = firm.mails()
    assert (one["to"], one["cc"], one["subject"]) == ([FIRST], [], "Drafting for this billing cycle")
    assert "$1,000.00 so far" in one["text"] and len(firm.replies()) == 1
    # What the seat's no-reply check counts as an answer: the ordinary reply alone.
    sent = [
        json.loads(m) for (m,) in firm.rows("SELECT metadata FROM audit_log WHERE action_type LIKE 'CONFIRM_SEND%'")
    ]
    assert len([m for m in sent if m.get("in_reply_to")]) == 1
    assert not _cost(firm, ref, True) and len(firm.mails()) == 1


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
    assert not _cost(firm, ref, second)
    assert len(firm.replies()) + len(firm.mails()) == 1


@pytest.mark.parametrize("sender", [FIRST, STAFF])
@pytest.mark.parametrize("words", ["Where are we on drafting this month?", "Go to $5,000"])
def test_who_an_email_copied_is_never_told(firm, sender, words):
    """FALSIFIER: copy whoever the person copied, and a colleague reads what is the administrators' alone."""
    ref = firm.writes(words, sender=sender)
    _copying(firm, SECOND, "kim@firm.example")
    ask = {"said": "yes", "amount": 5000, "words": words} if "Go" in words else {}
    action = "drafting_usage_approve" if ask else "drafting_usage_read"
    assert firm.call(action, message_ref=ref, **ask)["sent"] is True
    assert len(firm.replies()) == 1 and _copied(firm) == []


def test_an_ordinary_reply_still_copies_who_was_copied(firm):
    """The seat's other bound replies are as they were."""
    ref = firm.writes("Where is my memo?")
    _copying(firm, SECOND)
    binding = {"kind": "message", "internet_message_id": ref}
    firm.call("msgraph_reply_bound", binding=binding, payload={"comment": "Your memo is coming."})
    assert _copied(firm) == [SECOND]


@pytest.mark.parametrize("words, outcome", [("ok with me", "nothing_changes"), ("Make it $6,000", "approved")])
def test_the_other_administrators_yes_sent_before_we_answered_the_first_gets_its_confirmation(firm, words, outcome):
    """Both wrote before our reply to the first went into the thread, which counts as an answer to the second."""
    firm.spend(3500)
    assert firm.approve("Yes, that's fine")["sent"] is True
    ref = firm.writes(words, sender=SECOND, n=2)
    firm.box.sent.append({"id": "SENT-1", "conversationId": CAP_THREAD, "sentDateTime": "2027-01-20T10:05:00Z"})
    amount = 6000 if "6,000" in words else None
    got = firm.call("drafting_usage_approve", message_ref=ref, said="yes", amount=amount, words=words)
    assert got == {"ok": True, "outcome": outcome, "sent": True}
    (one,) = [m for m in firm.mails() if m["to"] == [SECOND]]
    assert one["cc"] == [] and one["text"].startswith("Drafting is approved up to $")


@pytest.mark.parametrize("sender", [STAFF, SMD])
def test_who_is_no_administrator_and_asks_for_more_is_told_in_the_turns_own_reply(firm, sender):
    ref = firm.writes("What has drafting cost? And where is my memo?", sender=sender)
    got = firm.call("drafting_usage_read", message_ref=ref, asks_more=True)
    assert got == {"ok": True, "outcome": "not_an_administrator", "sent": False, "say": PRIVATE}
    assert firm.box.bodies == []


def test_the_workspace_is_told_what_was_delivered_in_the_thread(firm):
    """The same reading the bill goes by. An answer and a records reply are none, and neither is another thread's."""
    kinds = [("4", "drafting", "T-1", "new_document", "Brief.docx"), ("5", "records", "T-1", "carried", "Scan.pdf"),
             ("6", "drafting", "T-2", "new_document", "Other.docx"), ("7", "drafting", "T-1", "answer", "")]  # fmt: skip
    for n, kind, thread, form, name in kinds:
        rid = ONE[:-1] + n
        owe(firm.folder, rid, kind, claimed="2026-12-19T00:00:00Z", thread=thread)
        files = f'[{{"file_id": "F{n}", "name": "{name}", "bytes": 4}}]' if name else "[]"
        deliver(firm.folder, rid, "2027-01-19T00:00:00Z", form, files)
    owe(firm.folder, TWO, "drafting", claimed="", thread="T-1")
    row = firm.call("handed_row", root=True, owed_id=TWO)["row"]
    assert row["delivered_in_thread"] == [
        {"file_id": "F4", "name": "Brief.docx", "delivered_at": "2027-01-19T00:00:00Z"}
    ]
    told: list[str] = []
    ours = Row(TWO, row["request_ref"], "T-1", row["claimed_at"], row["matter_id"], "", row)
    _beside(firm.folder, ours, told.append)
    assert any("already delivered 1 document(s) of ours in this conversation" in line for line in told)
    firm.settings("")
    assert "delivered_in_thread" not in firm.call("handed_row", root=True, owed_id=TWO)["row"]


def test_a_document_delivered_after_a_request_began_is_no_earlier_draft(firm):
    """Two requests at once in one thread. FALSIFIER: count the later delivery, and the first request goes free."""
    owe(firm.folder, TWO, "drafting", claimed="2027-01-19T00:00:00Z", thread="T-1")
    other = ONE[:-1] + "4"
    owe(firm.folder, other, "drafting", claimed="2027-01-19T01:00:00Z", thread="T-1")
    deliver(firm.folder, other, "2027-01-19T02:00:00Z", "new_document", '[{"file_id": "F4", "name": "Brief.docx"}]')
    assert firm.call("handed_row", root=True, owed_id=TWO)["row"]["delivered_in_thread"] == []


def test_two_reports_at_once_send_one_email(firm, monkeypatch):
    """The second read the cycle's emails before the first's was on record."""
    firm.spend(3500)
    sent = len(firm.mails())
    monkeypatch.setattr(store, "events", lambda *_: [])
    mail.send_due(firm.broker)
    assert sent and len(firm.mails()) == sent
