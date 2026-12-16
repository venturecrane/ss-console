"""What the firm's workspace settles on a hand-over row besides its result (``handover_settle.py``): its own reply
text, the matter, the quiet ending for a thread already answered, the deadline that moves while the workspace
reads the row, one delivery covering a claimed second email, and the no-reply row a hand reply now prevents.

Every value is invented.
"""

from __future__ import annotations

import json
import sqlite3
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

import pytest

from workspace_broker import (
    delivered_matter,
    fixed_wording,
    handover,
    handover_return,
    handover_settle,
    smd_owed,
)
from workspace_broker.handover_return import Refused
from workspace_broker.tests.test_reply_binding import GRAPH_ID, IMID, MAILBOX, FakeMailbox, _broker

SHA = "b" * 64
FILED = [{"file_id": "F-7", "name": "Memo on venue.docx", "bytes": 4100, "sha256": SHA}]
ROOT = {"peer_pid": 1, "peer_uid": 0}
M_ONE = "4c1d9e2a-7b3f-4a5e-9d6c-1f2e3a4b5c6d"
M_TWO = "9a8b7c6d-5e4f-4a3b-8c2d-1e0f9a8b7c6d"
#: A plain legal answer of the kind the laptop process sent: a date, a section, a case, a file. Nothing in the
#: code-sent path may refuse it.
LEGAL = (
    "The opposition is due 9 court days before the hearing, so by March 3, 2031 (Code Civ. Proc. section 1005(b)).\n\n"
    "Harlow v. Venn (2019) 41 Cal.App.5th 118 holds the same for a motion to compel.\n\n"
    'The notice is in the Pleadings folder as "Notice of Motion 2031-02-10.pdf".'
)


@pytest.fixture(autouse=True)
def on(monkeypatch):
    monkeypatch.setattr(handover, "switched_on", lambda: frozenset({"could_not_reply", "no_reply", "request"}))


def _open(path: str, ref: str = GRAPH_ID, conversation: str = "CONV-1") -> str:
    assert smd_owed.owe_not_fulfilled(path, lambda r: "row", ref, "looking_into") is True
    conn = sqlite3.connect(path)
    try:
        owed = conn.execute("SELECT id FROM smd_owed WHERE request_ref = ?", (ref,)).fetchone()[0]
        with conn:
            conn.execute(
                "UPDATE smd_owed SET conversation_id = ?, request_graph_id = ? WHERE id = ?", (conversation, ref, owed)
            )
    finally:
        conn.close()
    return owed


def _row(path: str, owed: str) -> dict:
    conn = sqlite3.connect(path)
    conn.row_factory = sqlite3.Row
    try:
        return dict(conn.execute("SELECT * FROM smd_owed WHERE id = ?", (owed,)).fetchone())
    finally:
        conn.close()


#: The one statement per column these tests move.
_SETS = {
    col: f"UPDATE smd_owed SET {col} = ? WHERE id = ?"  # noqa: S608 - a fixed column name from this literal list
    for col in ("created_at", "claimed_at", "deadline_at", "taker", "matter_number")
}


def _set(path: str, owed: str, **cols: str) -> None:
    conn = sqlite3.connect(path)
    try:
        with conn:
            for k, v in cols.items():
                conn.execute(_SETS[k], (v, owed))
    finally:
        conn.close()


def _deliver(broker, owed: str, **body) -> dict:
    return broker.handle({"action": "handover_deliver", "owed_id": owed, **body}, **ROOT)


def _iso(dt: datetime) -> str:
    return dt.strftime("%Y-%m-%dT%H:%M:%SZ")


def _mail(box: FakeMailbox, n: int, sender: str, at: datetime) -> dict:
    m = {"id": f"AAMkMSG{n:04d}=", "from": {"emailAddress": {"address": sender}}, "conversationId": "CONV-1",
         "receivedDateTime": _iso(at), "isDraft": False, "internetMessageId": f"<m{n}@mail.firm.example>",
         "parentFolderId": "INBOXFOLDERID" if sender != MAILBOX else "SENTITEMSID"}  # fmt: skip
    box.thread.append(m)
    return m


# -- 3. the workspace's own reply ------------------------------------------------------------------------


def test_the_workspaces_message_is_the_reply_sent_word_for_word(tmp_path) -> None:
    """An answer with no files and no matter: the message is recorded and the broker's code-sent reply carries
    exactly it and the sign-off, through the same send check, claim and transmit every hand-over reply takes.
    FALSIFIER: drop ``message`` from the deliver verb and today's fixed frame refuses the call (no answer)."""
    box = FakeMailbox()
    broker = _broker(tmp_path, box)
    owed = _open(broker.audit_db_path)
    assert _deliver(broker, owed, form="answer", files=[], message=LEGAL) == {"ok": True, "delivered": True}
    sent = broker.handle({"action": "job_note_send", "kind": "handover_job", "job_id": owed}, **ROOT)
    assert sent["outcome"] == "sent"
    (body,) = box.bodies
    assert body["comment"] == f"{LEGAL}\n\n{delivered_matter.SIGN_OFF}"
    # A retry after a failed send re-renders from the record: the same words, whatever the second call says.
    assert _deliver(broker, owed, form="answer", files=[], message="Other words.")["delivered"] is False
    row = handover_return.HandoverLedger(broker.audit_db_path).read(owed)
    assert fixed_wording.render("handover_job", row) == [f"{LEGAL}\n\n{delivered_matter.SIGN_OFF}"]


def test_a_document_delivery_carries_the_message_in_place_of_the_fixed_sentence(tmp_path) -> None:
    path = str(tmp_path / "audit.db")
    owed = _open(path)
    words = 'The memo is filed as "Memo on venue.docx".\n\nSection 2 now covers the 2031 amendment.'
    assert handover_return.deliver(path, None, owed, "new_document", FILED, None, message=words)["delivered"]
    assert handover_return.HandoverLedger(path).read(owed)["text"] == words


@pytest.mark.parametrize(
    ("form", "files", "message", "code"),
    [
        ("answer", [], "   \n ", "empty_message"),
        ("answer", [], "", "empty_message"),
        ("answer", [], "Her number is 123-45-6789 on the intake form.", "message_has_ssn"),
        ("new_document", [], "Filed.", "nothing_filed"),
        ("answer", FILED, "Filed.", "unworded"),
        ("a_letter", FILED, "Filed.", "unworded"),
    ],
)
def test_code_refuses_only_an_empty_message_a_full_ssn_and_a_mismatched_form(tmp_path, form, files, message, code):
    path = str(tmp_path / "audit.db")
    owed = _open(path)
    with pytest.raises(Refused) as got:
        handover_return.deliver(path, None, owed, form, files, None, message=message)
    assert got.value.code == code and _row(path, owed)["closed_at"] is None


def test_with_no_message_todays_sentence_goes_out(tmp_path) -> None:
    path = str(tmp_path / "audit.db")
    owed = _open(path)
    assert handover_return.deliver(path, None, owed, "new_document", FILED, [])["delivered"]
    assert (
        handover_return.HandoverLedger(path).read(owed)["text"]
        == 'The document is filed on the matter: "Memo on venue.docx".'
    )


def test_the_row_read_says_what_this_seat_supports(tmp_path) -> None:
    broker = _broker(tmp_path, FakeMailbox())
    owed = _open(broker.audit_db_path)
    got = broker.handle({"action": "handover_row", "owed_id": owed}, **ROOT)
    assert got["supports"] == ["message", "handover_matter", "already_answered"]


# -- 2. the matter -------------------------------------------------------------------------------------


def _matter(broker, owed: str, mid: str, number: str = "31-0042") -> dict:
    return broker.handle({"action": "handover_matter", "owed_id": owed, "id": mid, "number": number}, **ROOT)


def test_the_workspace_sets_a_matter_on_a_row_with_none_and_may_replace_its_own_until_staged(tmp_path) -> None:
    broker = _broker(tmp_path, FakeMailbox())
    path = broker.audit_db_path
    owed = _open(path)
    assert _matter(broker, owed, M_ONE) == {"ok": True, "set": True, "matter_id": M_ONE}
    assert handover_return.read_row(path, owed)["matter_id"] == M_ONE
    assert _row(path, owed)["matter_number"] == "31-0042"
    assert _matter(broker, owed, M_TWO, "31-0077")["matter_id"] == M_TWO
    assert handover_return.read_row(path, owed)["matter_id"] == M_TWO
    handover_return.stage(path, owed)
    assert _matter(broker, owed, M_ONE) == {"ok": False, "error": "staged"}
    assert broker.handle({"action": "handover_matter", "owed_id": owed}, **ROOT) == {"ok": False, "error": "bad_matter"}


def test_a_matter_the_operator_set_is_never_replaced(tmp_path, monkeypatch) -> None:
    """FALSIFIER: drop the ``matter_set_by`` test and the workspace's word replaces the Operator's matter."""
    broker = _broker(tmp_path, FakeMailbox())
    path = broker.audit_db_path
    ref = "<CAsettled1@mail.firm.example>"
    assert smd_owed.record_verb(
        broker, "smd_owed_record",
        {"kind": smd_owed.KIND_NOT_FULFILLED, "request_ref": ref, "code": "looking_into", "matter": {"id": M_ONE}},
        0, None,
    )["smd_told"]  # fmt: skip
    owed = handover_return.read_row(path, _owed_for(path, ref))["id"]
    assert _matter(broker, owed, M_TWO) == {"ok": False, "error": "operator_matter"}
    assert _matter(broker, owed, M_ONE) == {"ok": True, "set": False, "matter_id": M_ONE}
    assert handover_return.read_row(path, owed)["matter_id"] == M_ONE
    # Named only by its number (a job request's envelope): another number is another matter.
    numbered = _open(path, "AAMkNUMBERED000000001=")
    _set(path, numbered, matter_number="31-0042")
    assert _matter(broker, numbered, M_TWO, "31-0099") == {"ok": False, "error": "operator_matter"}
    assert _matter(broker, numbered, M_TWO, "31-0042")["set"] is True


def _owed_for(path: str, ref: str) -> str:
    conn = sqlite3.connect(path)
    try:
        return conn.execute("SELECT id FROM smd_owed WHERE request_ref = ?", (ref,)).fetchone()[0]
    finally:
        conn.close()


# -- 4. one delivery answers a claimed second email of the conversation ------------------------------------


def test_one_delivery_closes_a_claimed_second_email_but_never_one_after_the_last_refresh(tmp_path) -> None:
    """FALSIFIER: keep ``claimed_at = ''`` in the cover and the claimed second email's row stays open."""
    path = str(tmp_path / "audit.db")
    now = datetime.now(timezone.utc)
    first, second, later = (_open(path, f"AAMkCONVMESSAGE{n}00000=", "CONV-5") for n in (1, 2, 3))
    stamp = handover.stamp
    _set(path, first, created_at=stamp(now - timedelta(minutes=40)), claimed_at=stamp(now - timedelta(minutes=5)))
    _set(path, second, created_at=stamp(now - timedelta(minutes=20)), claimed_at=stamp(now - timedelta(minutes=15)))
    _set(path, later, created_at=stamp(now - timedelta(minutes=2)), claimed_at=stamp(now - timedelta(minutes=1)))
    assert handover_return.deliver(path, None, first, "answer", [], None, message="Both are done.")["delivered"]
    assert _row(path, second)["closed_why"] == f"handover_covered:{first}"
    assert _row(path, later)["closed_at"] is None


# -- 5. the deadline moves while the workspace reads the row ---------------------------------------------


def test_each_read_moves_the_deadline_forward_never_back_and_only_for_the_workspaces_row(tmp_path) -> None:
    path = str(tmp_path / "audit.db")
    owed = _open(path)
    soon = handover.stamp(datetime.now(timezone.utc) + timedelta(minutes=5))
    _set(path, owed, deadline_at=soon)
    handover_return.read_row(path, owed)
    moved = _row(path, owed)["deadline_at"]
    assert moved > handover.stamp(datetime.now(timezone.utc) + handover.DEADLINE - timedelta(minutes=1))
    handover_return.stage(path, owed)
    staged = _row(path, owed)["deadline_at"]
    handover_return.read_row(path, owed)
    assert _row(path, owed)["deadline_at"] >= staged  # a staged row keeps the staged clock, never the shorter one
    other = _open(path, "AAMkBACKWITHSMD000001=")
    _set(path, other, deadline_at=soon, taker=handover.TAKER_SMD)
    handover_settle.refresh(path, other)
    assert _row(path, other)["deadline_at"] == soon
    # A workspace that stops reading leaves the clock where it was: the sweep still ends the row.
    _set(path, owed, deadline_at=handover.stamp(datetime.now(timezone.utc) - timedelta(minutes=1)))
    assert handover.sweep(path, lambda r: "row") == [owed]


# -- 6. the quiet ending ------------------------------------------------------------------------------


def test_the_quiet_ending_closes_a_row_the_operators_mailbox_already_answered_and_sends_nothing(tmp_path) -> None:
    box = FakeMailbox()
    broker = _broker(tmp_path, box)
    owed = _open(broker.audit_db_path)
    assert _deliver(broker, owed, form="already_answered") == {"ok": False, "error": "not_answered"}
    _mail(box, 1, MAILBOX, datetime.now(timezone.utc))  # a hand reply: no audit row anywhere
    assert _deliver(broker, owed, form="already_answered") == {"ok": True, "delivered": True}
    assert _row(broker.audit_db_path, owed)["closed_why"] == "handover_already_answered"
    sent = broker.handle({"action": "job_note_send", "kind": "handover_job", "job_id": owed}, **ROOT)
    assert sent["outcome"] == "refused" and box.replies() == []


def test_the_quiet_ending_is_refused_when_the_firm_wrote_last_or_the_last_reply_could_not(tmp_path) -> None:
    box = FakeMailbox()
    broker = _broker(tmp_path, box)
    owed = _open(broker.audit_db_path)
    now = datetime.now(timezone.utc)
    _mail(box, 1, MAILBOX, now - timedelta(minutes=30))
    _mail(box, 2, "admin@firm.example", now - timedelta(minutes=10))  # the firm wrote again after it
    assert _deliver(broker, owed, form="already_answered") == {"ok": False, "error": "not_answered"}
    promise = _mail(box, 3, MAILBOX, now)
    broker.ledger.append({"action_type": "REPLY_SENT", "actor": "operator", "metadata": json.dumps(
        {"in_reply_to": "AAMkMSG0002=", "could_not": "not_found",
         "sent_message_id": promise["internetMessageId"]})})  # fmt: skip
    assert _deliver(broker, owed, form="already_answered") == {"ok": False, "error": "not_answered"}
    assert _deliver(broker, owed, form="already_answered", message="x") == {"ok": False, "error": "unworded"}
    box.inbox_status = 503  # a fresh broker: the Inbox's id is read again, and Graph is busy
    assert _deliver(_broker(tmp_path, box), owed, form="already_answered") == {"ok": False, "error": "mailbox_unread"}
    assert _row(broker.audit_db_path, owed)["closed_at"] is None


# -- 6b. a no-reply row is never opened for a thread already answered by hand ------------------------------


def _no_reply(broker) -> dict:
    return smd_owed.record_verb(
        broker, "smd_owed_record", {"kind": smd_owed.KIND_NO_REPLY, "request_ref": IMID}, 0, None
    )


def test_a_hand_reply_with_no_audit_row_opens_no_no_reply_row(tmp_path) -> None:
    """The live case: replies sent by hand are not in the audit log, so the mailbox is read.
    FALSIFIER: drop ``answered_before_opening`` and a row opens for an answered thread hours later."""
    box = FakeMailbox()
    broker = _broker(tmp_path, box)
    _mail(box, 1, MAILBOX, datetime.now(timezone.utc) - timedelta(hours=1))
    assert _no_reply(broker) == {"ok": True, "smd_told": False, "handed": False, "answered": True}
    smd_owed._connect(broker.audit_db_path).close()
    assert not sqlite3.connect(broker.audit_db_path).execute("SELECT 1 FROM smd_owed").fetchall()


def test_a_hand_reply_earlier_than_the_firms_last_message_still_opens_the_row(tmp_path) -> None:
    box = FakeMailbox()
    broker = _broker(tmp_path, box)
    now = datetime.now(timezone.utc)
    _mail(box, 1, MAILBOX, now - timedelta(hours=4))  # before the request itself (received 3 hours ago)
    assert _no_reply(broker)["handed"] is True


def test_a_mailbox_that_cannot_be_read_opens_the_no_reply_row_as_before(tmp_path) -> None:
    box = FakeMailbox()
    box.inbox_status = 503
    broker = _broker(tmp_path, box)
    _mail(box, 1, MAILBOX, datetime.now(timezone.utc))
    assert _no_reply(broker)["handed"] is True
    assert _no_reply(SimpleNamespace(audit_db_path=str(tmp_path / "other.db"), msgraph=None, ledger=None))["handed"]
