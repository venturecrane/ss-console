"""What the firm's workspace settles on a handed request row besides its result (``handed_settle.py``): its own reply
text, the matter, the quiet ending naming the reply that answered, the deadline its first claim sets once, and
that a delivery closes only its own row.

Every value is invented.
"""

from __future__ import annotations

import ast
import json
import sqlite3
from datetime import datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace

import pytest
from records_contract import both_names

from workspace_broker import (
    delivered_matter,
    fixed_wording,
    handed,
    handed_return,
    handed_settle,
    smd_owed,
)
from workspace_broker.handed_return import Refused
from workspace_broker.html_canon import plain_html
from workspace_broker.tests.test_reply_binding import GRAPH_ID, IMID, MAILBOX, RECEIVED, FakeMailbox, _broker, ledger_at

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
    monkeypatch.setattr(handed, "switched_on", lambda: frozenset({"could_not_reply", "no_reply", "request"}))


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
    for col in ("created_at", "claimed_at", "deadline_at", "taker", "matter_number", "envelope_json")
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
    return broker.handle({"action": "handed_deliver", "owed_id": owed, **body}, **ROOT)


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
    exactly it and the sign-off, through the same send check, claim and transmit every handed request reply takes.
    FALSIFIER: drop ``message`` from the deliver verb and today's fixed frame refuses the call (no answer)."""
    box = FakeMailbox()
    broker = _broker(tmp_path, box)
    owed = _open(broker.audit_db_path)
    assert _deliver(broker, owed, form="answer", files=[], message=LEGAL) == {"ok": True, "delivered": True}
    sent = broker.handle({"action": "task_note_send", "kind": "handed_task", "task_id": owed}, **ROOT)
    assert sent["outcome"] == "sent"
    (body,) = box.bodies
    assert body["message"]["body"]["content"] == plain_html(f"{LEGAL}\n\n{delivered_matter.SIGN_OFF}")
    # A retry after a failed send re-renders from the record: the same words, whatever the second call says.
    assert _deliver(broker, owed, form="answer", files=[], message="Other words.")["delivered"] is False
    row = handed_return.HandedLedger(broker.audit_db_path).read(owed)
    assert fixed_wording.render("handed_task", row) == [f"{LEGAL}\n\n{delivered_matter.SIGN_OFF}"]


def test_a_document_delivery_carries_the_message_in_place_of_the_fixed_sentence(tmp_path) -> None:
    path = ledger_at(tmp_path)
    owed = _open(path)
    words = 'The memo is filed as "Memo on venue.docx".\n\nSection 2 now covers the 2031 amendment.'
    assert handed_return.deliver(path, None, owed, "new_document", FILED, None, message=words)["delivered"]
    assert handed_return.HandedLedger(path).read(owed)["text"] == words


@pytest.mark.parametrize(
    ("form", "files", "message", "code"),
    [
        ("answer", [], "   \n ", "empty_message"),
        ("answer", [], "", "empty_message"),
        ("answer", [], "Her number is 123-45-6789 on the intake form.", "message_has_ssn"),
        ("answer", [], "Her number is 123\u201445\u20146789 on the intake form.", "message_has_ssn"),
        ("new_document", [], "Filed.", "nothing_filed"),
        ("answer", FILED, "Filed.", "unworded"),
        ("a_letter", FILED, "Filed.", "unworded"),
    ],
)
def test_code_refuses_only_an_empty_message_a_full_ssn_and_a_mismatched_form(tmp_path, form, files, message, code):
    path = ledger_at(tmp_path)
    owed = _open(path)
    with pytest.raises(Refused) as got:
        handed_return.deliver(path, None, owed, form, files, None, message=message)
    assert got.value.code == code and _row(path, owed)["closed_at"] is None


def test_with_no_message_todays_sentence_goes_out(tmp_path) -> None:
    path = ledger_at(tmp_path)
    owed = _open(path)
    assert handed_return.deliver(path, None, owed, "new_document", FILED, [])["delivered"]
    assert (
        handed_return.HandedLedger(path).read(owed)["text"]
        == 'The document is filed on the matter: "Memo on venue.docx".'
    )


def test_the_row_read_says_what_this_seat_supports(tmp_path) -> None:
    broker = _broker(tmp_path, FakeMailbox())
    owed = _open(broker.audit_db_path)
    got = broker.handle({"action": "handed_row", "owed_id": owed}, **ROOT)
    assert got["supports"] == [
        "message",
        "handed_matter",
        "handover_matter",  # the word the workspace looks for until its programs change
        "already_answered",
        "sent",
        "direct_upload",
        "nothing_asked",
        "left",
    ]


def test_the_seat_says_direct_upload_only_because_its_connector_has_the_halves() -> None:
    """FALSIFIER: remove or rename a half in the connector and this seat would promise an upload it cannot end."""
    src = Path(__file__).resolve().parents[2] / "connectors/smokeball/smokeball_connector/uploads.py"
    defined = {n.name for n in ast.walk(ast.parse(src.read_text())) if isinstance(n, ast.FunctionDef)}
    assert "direct_upload" in handed_settle.SUPPORTS
    assert {"begin_add_file", "begin_add_file_version", "end_upload"} <= defined


# -- 2. the matter -------------------------------------------------------------------------------------


def _matter(broker, owed: str, mid: str, number: str = "31-0042") -> dict:
    return broker.handle({"action": "handed_matter", "owed_id": owed, "id": mid, "number": number}, **ROOT)


def _owed_for(path: str, ref: str) -> str:
    conn = sqlite3.connect(path)
    try:
        return conn.execute("SELECT id FROM smd_owed WHERE request_ref = ?", (ref,)).fetchone()[0]
    finally:
        conn.close()


def test_the_workspace_sets_a_matter_on_a_row_with_none_and_may_replace_its_own_until_staged(tmp_path) -> None:
    broker = _broker(tmp_path, FakeMailbox())
    path = broker.audit_db_path
    owed = _open(path)
    assert _matter(broker, owed, M_ONE) == {"ok": True, "set": True, "matter_id": M_ONE}
    assert handed_return.read_row(path, owed)["matter_id"] == M_ONE
    assert _row(path, owed)["matter_number"] == "31-0042"
    assert _matter(broker, owed, M_TWO, "31-0077")["matter_id"] == M_TWO
    assert handed_return.read_row(path, owed)["matter_id"] == M_TWO
    handed_settle.stage(path, owed)
    assert _matter(broker, owed, M_ONE) == {"ok": False, "error": "staged"}
    assert broker.handle({"action": "handed_matter", "owed_id": owed}, **ROOT) == {"ok": False, "error": "bad_matter"}


def _inferred_row(broker, ref: str = "<CAinferred1@mail.firm.example>") -> str:
    request = {"kind": smd_owed.KIND_NOT_FULFILLED, "request_ref": ref, "code": "looking_into",
               "matter": {"id": M_ONE, "number": "31-0042"}}  # fmt: skip
    assert smd_owed.record_verb(broker, "smd_owed_record", request, 0, None)["smd_told"]
    return _owed_for(broker.audit_db_path, ref)


def test_a_guessed_matter_is_never_read_or_filed_on_until_the_workspace_confirms_it(tmp_path) -> None:
    """Every reader comes through ``_matter_id``: a guess reads as no matter (apart, as ``inferred_matter_id``),
    so the file check has no matter to prove on; confirmed, it is read and filed on. FALSIFIER: return the guess as
    ``matter_id`` and today's workspace prepares from and files on it."""
    broker = _broker(tmp_path, FakeMailbox())
    path = broker.audit_db_path
    owed = _inferred_row(broker)
    row = handed_return.read_row(path, owed)
    assert (row["matter_id"], row["matter_number"], "matter" in row["envelope"]) == ("", "", False)
    assert (row["inferred_matter_id"], row["inferred_matter_number"]) == (M_ONE, "31-0042")
    assert _matter(broker, owed, M_ONE) == {"ok": True, "set": True, "matter_id": M_ONE}
    row = handed_return.read_row(path, owed)
    assert (row["matter_id"], row["inferred_matter_id"]) == (M_ONE, "")
    assert handed_settle.stage(path, owed)["staged"] is True
    assert _matter(broker, owed, M_TWO) == {"ok": False, "error": "staged"}


def test_a_plain_answer_on_a_guessed_row_stages_and_delivers(tmp_path) -> None:
    """An answer with no file goes through staging too (``handed_staged.stage``): a guessed matter never stops
    it, as a row with no matter never did on main. Only a filing needs a confirmed matter (the file check)."""
    broker = _broker(tmp_path, FakeMailbox())
    path = broker.audit_db_path
    owed = _inferred_row(broker, "<CAplain1@mail.firm.example>")
    assert handed_settle.stage(path, owed)["staged"] is True
    got = _deliver(broker, owed, form="answer", files=[], message="The hearing is on the calendar.")
    assert got == {"ok": True, "delivered": True}
    assert _row(path, owed)["closed_why"] == "handed_delivered"


def test_a_wrong_matter_the_seat_inferred_is_replaced_by_the_workspace(tmp_path) -> None:
    """A could-not row's matter is the seat's inference (the matter the turn read or the reply cited), not the
    person's word. FALSIFIER: lock every matter the Operator sent and a wrong inference is never corrected."""
    broker = _broker(tmp_path, FakeMailbox())
    path = broker.audit_db_path
    ref = "<CAinferred1@mail.firm.example>"
    request = {"kind": smd_owed.KIND_NOT_FULFILLED, "request_ref": ref, "code": "looking_into",
               "matter": {"id": M_ONE, "number": ""}}  # fmt: skip
    assert smd_owed.record_verb(broker, "smd_owed_record", request, 0, None)["smd_told"]
    owed = _owed_for(path, ref)
    assert _matter(broker, owed, M_TWO, "31-0077") == {"ok": True, "set": True, "matter_id": M_TWO}
    assert handed_return.read_row(path, owed)["matter_id"] == M_TWO
    handed_settle.stage(path, owed)
    assert _matter(broker, owed, M_ONE) == {"ok": False, "error": "staged"}


def test_a_matter_a_task_settled_is_never_replaced(tmp_path, monkeypatch) -> None:
    """FALSIFIER: drop the ``matter_set_by`` test and the workspace's word replaces a task's matter."""
    monkeypatch.setattr(handed, "switched_on", lambda: frozenset({"change_to_filed"}))
    broker = _broker(tmp_path, FakeMailbox())
    path = broker.audit_db_path
    env = {"request_ref": "AAMkJOBREQUEST0000001=", "document_class": "legal_memo",
           "matter": {"id": M_ONE, "number": "31-0042"}}  # fmt: skip
    assert smd_owed.owe_drafting(path, lambda r: "row", env, "prior_filed_by_smd") is True
    owed = _owed_for(path, "AAMkJOBREQUEST0000001=")
    assert _matter(broker, owed, M_TWO, "31-0077") == {"ok": False, "error": "operator_matter"}
    assert _matter(broker, owed, M_ONE) == {"ok": True, "set": False, "matter_id": M_ONE}
    assert handed_return.read_row(path, owed)["matter_id"] == M_ONE


def test_a_number_the_row_named_stays_settled_after_the_workspace_matches_it(tmp_path) -> None:
    """The review's reproduction: a row named only by its number takes the matching id, and is then still that
    number's. FALSIFIER: stamp the workspace on that first set and the next call puts another matter on it."""
    broker = _broker(tmp_path, FakeMailbox())
    path = broker.audit_db_path
    owed = _open(path, "AAMkNUMBERED000000001=")
    _set(path, owed, matter_number="31-0042")
    assert _matter(broker, owed, M_TWO, "31-0099") == {"ok": False, "error": "operator_matter"}
    assert _matter(broker, owed, M_ONE, "31-0042")["set"] is True
    assert _matter(broker, owed, M_TWO, "31-0099") == {"ok": False, "error": "operator_matter"}
    assert handed_return.read_row(path, owed)["matter_id"] == M_ONE


# -- 4. one delivery closes only its own row ------------------------------------------------------------


def test_of_two_claimed_rows_one_delivers_and_the_other_stays_open(tmp_path) -> None:
    """A claimed sibling is its own work: it ends by its own delivery or its own quiet ending.
    FALSIFIER: close the conversation's other rows on a delivery and the second email's row closes unanswered."""
    path = ledger_at(tmp_path)
    now = datetime.now(timezone.utc)
    first, second = (_open(path, f"AAMkCONVMESSAGE{n}00000=", "CONV-5") for n in (1, 2))
    stamp = handed.stamp
    _set(path, first, created_at=stamp(now - timedelta(minutes=40)), claimed_at=stamp(now - timedelta(minutes=5)))
    _set(path, second, created_at=stamp(now - timedelta(minutes=20)), claimed_at=stamp(now - timedelta(minutes=15)))
    assert handed_return.deliver(path, None, first, "answer", [], None, message="The first is done.")["delivered"]
    assert _row(path, second)["closed_at"] is None
    handed_settle.stage(path, second)
    assert handed_return.deliver(path, None, first, "answer", [], None, message="x")["delivered"] is False
    assert _row(path, second)["closed_at"] is None  # nor a staged one


def _two_requests(path: str) -> tuple[str, str]:
    """Request A, and B in the same conversation arriving after A's answer and before A's claim."""
    now = datetime.now(timezone.utc)
    a, b = (_open(path, f"AAMkSIBLING{n}0000000=", "CONV-6") for n in "AB")
    stamp = handed.stamp
    _set(path, a, created_at=stamp(now - timedelta(minutes=30)))
    _set(path, b, created_at=stamp(now - timedelta(minutes=15)))
    handed_return.read_row(path, a)  # A claimed now: B arrived before the claim and is unclaimed
    return a, b


def test_a_quiet_ending_never_closes_a_sibling(tmp_path, monkeypatch) -> None:
    """A answered at 10:10, B arrived 10:15, A claimed 10:20 and ended quietly naming the 10:10 reply: that reply
    never saw B, so B stays open. FALSIFIER: close the conversation's other rows on the quiet ending and B is
    closed, never answered."""
    path = ledger_at(tmp_path)
    a, b = _two_requests(path)
    monkeypatch.setattr(handed_settle, "quiet_ok", lambda *a, **k: None)  # the named reply is the Operator's
    assert handed_return.deliver(path, None, a, "already_answered", [], None, answered_by="AAMkR=")["delivered"]
    assert _row(path, b)["closed_at"] is None


def test_a_real_delivery_leaves_an_unclaimed_sibling_open(tmp_path) -> None:
    """B arrived before A's claim and no lead was given B: A's reply is not B's answer until B's own ending says so
    (test_handed_sibling.py). FALSIFIER: close B with A's delivery and B's request is dropped unanswered."""
    path = ledger_at(tmp_path)
    a, b = _two_requests(path)
    assert handed_return.deliver(path, None, a, "answer", [], None, message="Both are done.")["delivered"]
    assert _row(path, b)["closed_at"] is None


# -- 5. the deadline: at the first claim, then kept ahead while the row is read ------------------------------------------------------


@pytest.mark.parametrize("work_kind", ["medchron", "litigation", "drafting"])
def test_a_row_the_workspace_still_works_on_is_not_ended_by_the_clock(tmp_path, work_kind) -> None:
    """The first read gives it the working deadline; every later one, whatever the work, three hours more at least."""
    path = ledger_at(tmp_path)
    owed = _open(path)
    _set(path, owed, envelope_json=json.dumps({"work_kind": work_kind}))
    opened = _row(path, owed)["deadline_at"]
    handed_return.read_row(path, owed)
    claimed = _row(path, owed)["deadline_at"]
    assert claimed > opened and claimed > _in(handed.REQUEST_DEADLINE - timedelta(minutes=1))
    handed_return.read_row(path, owed)
    assert _row(path, owed)["deadline_at"] == claimed  # never moved nearer
    _set(path, owed, deadline_at=_in(timedelta(minutes=1)))  # many hours on, and it is still read
    handed_return.read_row(path, owed)
    now = datetime.now(timezone.utc)
    assert handed.sweep(path, lambda r: "row", now + handed.DEADLINE - timedelta(minutes=1)) == []
    assert handed.sweep(path, lambda r: "row", now + handed.DEADLINE + timedelta(minutes=1)) == [owed]  # unread


def test_a_thirteen_hour_build_read_now_and_then_is_never_ended(tmp_path, monkeypatch) -> None:
    """The Coordinator reads the row while it waits for a run (document_deliverables/coordinator/coordinator.py ``step``)."""
    path, start = ledger_at(tmp_path), datetime.now(timezone.utc)
    owed = _open(path)

    class Clock(datetime):
        at = start

        @classmethod
        def now(cls, tz=None):
            return cls.at

    monkeypatch.setattr(handed_settle, "datetime", Clock)
    for tenth in range(13 * 6):
        Clock.at = start + timedelta(minutes=10 * tenth)
        handed_return.read_row(path, owed)
        assert handed.sweep(path, lambda r: "row", Clock.at) == []
    assert Clock.at - start > handed.REQUEST_DEADLINE
    assert handed.sweep(path, lambda r: "row", Clock.at + handed.DEADLINE + timedelta(minutes=1)) == [owed]


def _in(length: timedelta) -> str:
    return handed.stamp(datetime.now(timezone.utc) + length)


def test_a_row_past_its_deadline_is_never_revived_by_its_claim(tmp_path) -> None:
    """FALSIFIER: set the claim's deadline unconditionally and a row the sweep was about to end lives again."""
    path = ledger_at(tmp_path)
    owed = _open(path)
    past = handed.stamp(datetime.now(timezone.utc) - timedelta(hours=1))
    _set(path, owed, deadline_at=past)
    handed_return.read_row(path, owed)
    assert _row(path, owed)["deadline_at"] == past
    assert handed.sweep(path, lambda r: "row") == [owed]


def test_an_unclaimed_row_still_ends_at_its_short_deadline(tmp_path) -> None:
    """A workspace that is down never claims: the row ends at the unclaimed deadline and SMD is told."""
    path = ledger_at(tmp_path)
    owed = _open(path)
    later = datetime.now(timezone.utc) + handed.DEADLINE + timedelta(minutes=1)
    assert handed.sweep(path, lambda r: "row", later) == [owed]


# -- 6. the quiet ending: the workspace names the reply that answered --------------------------------------


def _received() -> datetime:
    return datetime.strptime(RECEIVED, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc)


def _quiet(broker, owed: str, answered_by: str | None) -> dict:
    body = {"form": "already_answered", **({"answered_by": answered_by} if answered_by is not None else {})}
    return _deliver(broker, owed, **body)


def test_a_hand_reply_with_no_audit_row_ends_the_row_quietly_and_sends_nothing(tmp_path) -> None:
    box = FakeMailbox()
    broker = _broker(tmp_path, box)
    owed = _open(broker.audit_db_path)
    reply = _mail(box, 1, MAILBOX, _received() + timedelta(minutes=30))  # sent by hand: no audit row anywhere
    assert _quiet(broker, owed, reply["id"]) == {"ok": True, "delivered": True}
    assert _row(broker.audit_db_path, owed)["closed_why"] == "handed_already_answered"
    sent = broker.handle({"action": "task_note_send", "kind": "handed_task", "task_id": owed}, **ROOT)
    assert sent["outcome"] == "refused" and box.replies() == []


def test_two_questions_in_one_thread_the_first_reply_never_ends_the_second(tmp_path) -> None:
    """The first question was answered; the second came after that reply. Its row opens, and naming the
    first's reply cannot end it. A later email from the firm never blocks a quiet ending: it has its own row."""
    box = FakeMailbox()
    broker = _broker(tmp_path, box)
    path = broker.audit_db_path
    first = _open(path)
    answer = _mail(box, 1, MAILBOX, _received() + timedelta(minutes=20))
    second_mail = _mail(box, 2, "admin@firm.example", _received() + timedelta(minutes=40))
    second = _open(path, second_mail["id"])
    assert _quiet(broker, second, answer["id"]) == {"ok": False, "error": "not_answered"}
    assert _quiet(broker, first, answer["id"]) == {"ok": True, "delivered": True}
    assert _row(path, second)["closed_at"] is None


def test_the_quiet_ending_is_refused_for_what_is_not_the_operators_reply(tmp_path) -> None:
    box = FakeMailbox()
    broker = _broker(tmp_path, box)
    owed = _open(broker.audit_db_path)
    firm = _mail(box, 1, "admin@firm.example", _received() + timedelta(minutes=10))
    early = _mail(box, 2, MAILBOX, _received() - timedelta(minutes=10))  # before the request
    for named in (firm["id"], early["id"], "AAMkNOSUCH0000=", GRAPH_ID):
        assert _quiet(broker, owed, named) == {"ok": False, "error": "not_answered"}, named
    assert _quiet(broker, owed, None) == {"ok": False, "error": "unworded"}
    assert _deliver(broker, owed, form="already_answered", answered_by="x", message="x")["error"] == "unworded"
    late = _mail(box, 4, MAILBOX, _received() + timedelta(minutes=50))
    box.inbox_status = 503  # a fresh broker: the Inbox's id is read again, and Graph is busy
    assert _quiet(_broker(tmp_path, box), owed, late["id"]) == {"ok": False, "error": "mailbox_unread"}
    assert _row(broker.audit_db_path, owed)["closed_at"] is None
    box.inbox_status = None
    assert _quiet(_broker(tmp_path, box), owed, late["internetMessageId"]) == {"ok": True, "delivered": True}


@pytest.mark.parametrize("code", ["looking_into", "cannot_find"])
def test_a_reply_that_answers_and_also_promises_can_close_the_request(tmp_path, code) -> None:
    """FALSIFIER (2026-12-30): a full answer that also said "Let me look into that" could never be named as the answer,
    so a request with nothing owed went to SMD as stuck. The words' code decides nothing: the workspace read them."""
    box = FakeMailbox()
    broker = _broker(tmp_path, box)
    path = str(broker.audit_db_path)
    owed = _open(path)
    sent = _mail(box, 1, MAILBOX, _received() + timedelta(minutes=1))
    broker.ledger.append({"action_type": "REPLY_SENT", "actor": "operator", "metadata": json.dumps(
        {"in_reply_to": GRAPH_ID, "could_not": code, "sent_message_id": sent["internetMessageId"]})})  # fmt: skip
    assert _quiet(broker, owed, sent["id"]) == {"ok": True, "delivered": True}
    assert _row(path, owed)["closed_at"]


# -- a no-reply row opens as before: whether the thread was answered is the workspace's call ---------------


def _no_reply(broker) -> dict:
    return smd_owed.record_verb(
        broker, "smd_owed_record", {"kind": smd_owed.KIND_NO_REPLY, "request_ref": IMID}, 0, None
    )


def test_a_no_reply_row_opens_whatever_the_operator_sent_last(tmp_path) -> None:
    """A task's question to the attorney, or a hand reply, is not "answered" by time order: the row opens and
    the workspace ends it quietly, naming the reply, if that reply answered."""
    box = FakeMailbox()
    broker = _broker(tmp_path, box)
    _mail(box, 1, MAILBOX, _received() + timedelta(minutes=30))  # a task's question to the attorney
    assert _no_reply(broker) == {"ok": True, "smd_told": False, "handed": True}


def test_how_a_quiet_ending_is_stored() -> None:
    """MUTATION: build it from the word before, and a thread's thank-you counts as work the workspace still holds."""
    from document_deliverables.support import rehearse_quiet

    said = {handed_settle.closed_why(form) for form in (*handed_settle.QUIETS, "")}
    assert said == {f"handed_{form}" for form in handed_settle.QUIETS} | {"handed_delivered"}
    assert said <= set(both_names.WORDS)
    closed: list[str] = []
    seat = SimpleNamespace(_close=lambda why, _form: closed.append(why))
    with pytest.MonkeyPatch.context() as mp:
        mp.setattr(rehearse_quiet, "_refusal", lambda _seat: "")
        assert rehearse_quiet.close(seat, [], None)["ok"]
    assert closed == ["handed_nothing_asked"]
