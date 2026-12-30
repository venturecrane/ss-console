"""A hand-over row whose email asks for nothing closes quietly, on the lead's word and the seat's own facts
(nothing_asked.py). Every value is invented; the mailbox is a stand-in for Graph."""

from __future__ import annotations

import json
import sqlite3
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

import pytest

from workspace_broker import handover, nothing_asked, smd_owed
from workspace_broker.tests.test_reply_binding import ADMIN, GRAPH_ID, IMID, MAILBOX, RECEIVED, FakeMailbox, _broker

ROOT = {"peer_pid": 1, "peer_uid": 0}
LOGO = {"@odata.type": "#microsoft.graph.fileAttachment", "id": "ATT-L", "name": "image001.png",
        "contentType": "image/png", "size": 4321, "isInline": True}  # fmt: skip
INVOICE = {**LOGO, "id": "ATT-I", "name": "Invoice.pdf", "contentType": "application/pdf", "isInline": False}


@pytest.fixture(autouse=True)
def on(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(handover, "switched_on", lambda: frozenset({"could_not_reply", "no_reply", "request"}))


def _at(minutes: int) -> str:
    asked = datetime.strptime(RECEIVED, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc)
    return (asked + timedelta(minutes=minutes)).strftime("%Y-%m-%dT%H:%M:%SZ")


def _mail(n: int, sender: str, minutes: int, **over: Any) -> dict[str, Any]:
    return {"id": f"AAMkMSG{n:04d}=", "from": {"emailAddress": {"address": sender}}, "conversationId": "CONV-1",
            "receivedDateTime": _at(minutes), "isDraft": False, "internetMessageId": f"<m{n}@mail.firm.example>",
            "parentFolderId": "INBOXFOLDERID" if sender != MAILBOX else "SENTITEMSID", "hasAttachments": False,
            "attachments": [], **over}  # fmt: skip


def _text(content: str, kind: str = "text") -> dict[str, str]:
    return {"contentType": kind, "content": content}


def _box(words: str, quoted: str = "", ours: str = "The memo is filed.", **over: Any) -> FakeMailbox:
    """The firm's email ``words`` above the quoted thread, after one message of ours, its words ``ours``."""
    email = {"subject": "RE: Venue memo", "body": _text(f"{words}\n\nFrom: Operator\n{quoted}"),
             "uniqueBody": _text(words), "hasAttachments": False, "attachments": []}  # fmt: skip
    box = FakeMailbox(**{**email, **over})
    box.thread = [_mail(1, MAILBOX, -60, subject="Venue memo", uniqueBody=_text(ours), body=_text(ours))]
    return box


def _row(path: str, ref: str = IMID) -> dict[str, Any]:
    conn = sqlite3.connect(path)
    conn.row_factory = sqlite3.Row
    try:
        return dict(conn.execute("SELECT * FROM smd_owed WHERE request_ref = ?", (ref,)).fetchone())
    finally:
        conn.close()


def _unanswered(broker: Any, ref: str = IMID, graph_id: str = GRAPH_ID) -> str:
    """The row the seat opens for an email nothing answered."""
    got = smd_owed.record_verb(broker, "smd_owed_record", {"kind": smd_owed.KIND_NO_REPLY, "request_ref": ref}, 0, None)
    assert got["handed"] is True
    conn = sqlite3.connect(broker.audit_db_path)
    try:
        with conn:
            conn.execute(
                "UPDATE smd_owed SET conversation_id = 'CONV-1', request_graph_id = ? WHERE request_ref = ?",
                (graph_id, ref),
            )
    finally:
        conn.close()
    return str(_row(broker.audit_db_path, ref)["id"])


def _end(broker: Any, owed: str, **more: Any) -> dict[str, Any]:
    return broker.handle({"action": "handover_deliver", "owed_id": owed, "form": "nothing_asked", **more}, **ROOT)


def _closes(tmp_path: Path, box: FakeMailbox) -> str:
    """ "" when the email's row closes as nothing asked, else the seat's code, the row still open."""
    broker = _broker(tmp_path, box)
    owed = _unanswered(broker)
    got = _end(broker, owed)
    row = _row(broker.audit_db_path)
    if got["ok"]:
        assert row["closed_why"] == "handover_nothing_asked" and row["closed_at"]
        return ""
    assert row["closed_at"] is None
    return str(got["error"])


def test_a_thank_you_closes_its_row_and_nobody_is_written_to_or_paged(tmp_path: Path) -> None:
    box = _box("Thanks, this looks good.", quoted="Is the venue right? Let me know.")  # an older question, quoted
    broker = _broker(tmp_path, box)
    owed = _unanswered(broker)
    assert _end(broker, owed) == {"ok": True, "delivered": True}
    row = _row(broker.audit_db_path)
    assert row["closed_why"] == "handover_nothing_asked" and row["taker"] == handover.TAKER_WORKSPACE
    sent = broker.handle({"action": "job_note_send", "kind": "handover_job", "job_id": owed}, **ROOT)
    assert sent["outcome"] == "refused" and box.replies() == [] and box.bodies == []
    later = datetime.now(timezone.utc) + timedelta(days=3)
    assert handover.sweep(broker.audit_db_path, lambda _r: "row", later) == []  # nothing left for SMD to be told
    assert _end(broker, owed)["delivered"] is False  # asked again: already closed, the same


@pytest.mark.parametrize(
    ("ours", "words"),
    [("The memo is filed.", "Thanks, and please add the invoice."), ("I'll file it once you confirm.", "Ok."),
     ("The memo is filed.", "Thanks. We sign these as Invented and Made, PC.")],
)  # fmt: skip
def test_what_the_seats_facts_do_not_catch_is_the_leads_to_judge(tmp_path: Path, ours: str, words: str) -> None:
    """THE LIMIT, said plainly: a request in plain words, an approval of what we proposed without asking, a rule
    stated plainly. Misread by the lead, each closes and nobody is told: only the lead's reading stands in its way."""
    assert _closes(tmp_path, _box(words, ours=ours)) == ""


@pytest.mark.parametrize("words", ["Yes.", "The 14th.", "Go ahead.", "Looks good.", "Thanks!"])
def test_an_answer_to_our_question_is_never_nothing_asked(tmp_path: Path, words: str) -> None:
    """FALSIFIER: check only that we wrote before, and the firm's answer to what we asked is closed in silence."""
    assert _closes(tmp_path, _box(words, ours="Which date should I use?")) == "answers_our_question"


def test_only_our_latest_message_and_only_its_own_words_count_as_our_question(tmp_path: Path) -> None:
    box = _box("Thanks.")
    box.thread.insert(0, _mail(8, MAILBOX, -120, uniqueBody=_text("Which date?"), body=_text("Which date?")))
    box.thread[1]["body"] = _text("The memo is filed.\n\nFrom: A. Partner\nCan you draft it?")  # theirs, quoted
    assert _closes(tmp_path, box) == ""


def test_a_last_message_of_ours_that_cannot_be_read_closes_nothing(tmp_path: Path) -> None:
    assert _closes(tmp_path, _box("Thanks.", ours="")) == "words_unread"


def test_an_empty_own_words_part_is_read_from_the_whole_email_and_none_at_all_is_refused(tmp_path: Path) -> None:
    """FALSIFIER: take an empty read as an email that says nothing, and any request under it closes."""
    cases = [(_text(""), _text("Could you add the invoice?"), "asks_a_question"),
             (_text("<div></div>", "html"), _text("<p>Can it wait?</p>", "html"), "asks_a_question"),
             (_text(" "), _text(""), "words_unread"), (None, None, "words_unread")]  # fmt: skip
    for n, (unique, body, code) in enumerate(cases):
        (tmp_path / str(n)).mkdir()
        assert _closes(tmp_path / str(n), _box("x", uniqueBody=unique, body=body)) == code


def test_a_question_in_a_subject_of_its_own_is_refused_and_one_in_the_subject_replied_to_is_not(tmp_path: Path) -> None:
    assert _closes(tmp_path, _box("Thanks.", subject="Can you send the memo?")) == "asks_a_question"
    (tmp_path / "b").mkdir()
    box = _box("Thanks.", subject="AW: Re: Venue memo ready?")
    box.thread[0]["subject"] = "RE: Venue memo ready?"
    assert _closes(tmp_path / "b", box) == ""


@pytest.mark.parametrize(
    "words",
    ["Thanks. Could you add the invoice?", "Thanks!\n\nAlso, when is it due ?", "Merci？",
     "Thanks. Did you see https://firm.example/doc?", "See https://firm.example/x?Can you send it", "Thanks \u00bfPuede", "\u03cc\u03c4\u03b5;", "Thanks\u037e",
     "Thanks \u2047", "Thanks \u055e", "Thanks. " + "word " * 5000 + "Yes?"],
)  # fmt: skip
def test_a_question_in_the_emails_own_words_is_refused(tmp_path: Path, words: str) -> None:
    assert _closes(tmp_path, _box(words)) == "asks_a_question"


def test_a_question_mark_inside_a_web_address_is_not_a_question(tmp_path: Path) -> None:
    assert _closes(tmp_path, _box("Thanks.\nA. Firm\nhttps://firm.example/map?office=2")) == ""


def test_an_email_whose_unquoted_part_graph_does_not_give_is_read_whole(tmp_path: Path) -> None:
    assert _closes(tmp_path, _box("Thanks.", quoted="Is the venue right?", uniqueBody=None)) == "asks_a_question"


@pytest.mark.parametrize(
    "carried",
    [[INVOICE], [LOGO], [{"@odata.type": "#microsoft.graph.itemAttachment", "id": "ATT-F", "name": "Fwd", "size": 9}],
     [{"@odata.type": "#microsoft.graph.referenceAttachment", "id": "ATT-C", "name": "Link", "size": 9}]],
)  # fmt: skip
def test_an_email_that_carries_anything_is_refused(tmp_path: Path, carried: list[dict[str, Any]]) -> None:
    """A file, a picture in the body never seen before (a photographed page), a forwarded email, a cloud link."""
    assert _closes(tmp_path, _box("Thanks.", hasAttachments=True, attachments=carried)) == "carries_a_file"


def test_the_picture_of_a_signature_seen_before_is_not_a_file(tmp_path: Path) -> None:
    """FALSIFIER: count every picture and no thank-you from a firm with a logo in its signature ever closes."""
    box = _box("Thanks.", attachments=[{**LOGO, "id": "ATT-L2"}])
    box.thread.append(_mail(2, ADMIN, -90, attachments=[LOGO]))
    assert _closes(tmp_path, box) == ""
    (tmp_path / "b").mkdir()
    box.message["attachments"] = [LOGO, INVOICE]
    assert _closes(tmp_path / "b", box) == "carries_a_file"


def test_a_picture_the_email_shows_and_the_mailbox_did_not_list_is_a_file(tmp_path: Path) -> None:
    """FALSIFIER: trust the list alone and a photographed page Graph left out of it closes unseen."""
    photo = _text('<p>Thanks</p><img src="cid:photo1"><img src="cid:photo1">', "html")
    assert _closes(tmp_path, _box("x", uniqueBody=photo)) == "carries_a_file"
    (tmp_path / "b").mkdir()
    box = _box("x", uniqueBody=photo, attachments=[{**LOGO, "id": "ATT-L2"}])  # listed, and the signature's
    box.thread.append(_mail(2, ADMIN, -90, attachments=[LOGO]))
    assert _closes(tmp_path / "b", box) == ""


def test_an_email_with_nothing_of_ours_before_it_is_refused(tmp_path: Path) -> None:
    box = _box("Thanks.")
    box.thread = [_mail(1, "partner@firm.example", -60), _mail(2, MAILBOX, 30)]  # ours came after it
    assert _closes(tmp_path, box) == "no_earlier_message"


def _taken_as(broker: Any, reason: str, code: str = "", envelope: str = "") -> str:
    owed = _unanswered(broker)
    conn = sqlite3.connect(str(broker.audit_db_path))
    try:
        with conn:
            conn.execute(
                "UPDATE smd_owed SET reason = ?, refusal_code = ?, envelope_json = ? WHERE id = ?",
                (reason, code, envelope or None, owed),
            )
    finally:
        conn.close()
    return owed


#: One task the seat accepted for the email, as its row holds it.
TASK = json.dumps({"tasks": [{"id": "t1", "lane": "drafting", "matter_id": None, "envelope": {}}]})


@pytest.mark.parametrize("reason, code, envelope", [
    (handover.REQUEST, "", ""), (handover.COULD_NOT_REPLY, "cannot_attach", ""),
    (handover.COULD_NOT_REPLY, "looking_into", TASK), (handover.NO_REPLY, "", TASK),
])  # fmt: skip
def test_a_row_the_seat_took_as_a_request_never_closes_as_nothing_asked(
    tmp_path: Path, reason: str, code: str, envelope: str
) -> None:
    """ "Please draft the memo" has no question mark: the seat's own record that it was a request is the fact."""
    broker = _broker(tmp_path, _box("Please draft the memo."))
    assert _end(broker, _taken_as(broker, reason, code, envelope)) == {"ok": False, "error": "a_request"}


@pytest.mark.parametrize("ours, code", [("The memo is filed.", ""), ("Shall I file it?", "answers_our_question")])
def test_our_own_look_into_it_does_not_make_an_email_a_request(tmp_path: Path, ours: str, code: str) -> None:
    """FALSIFIER (2026-12-30): "Yes that's fine." got "Let me look into that", and the lead's "nothing asked" was
    refused for our own sentence. The other facts still hold it: a yes to a question of ours is one to act on."""
    broker = _broker(tmp_path, _box("Yes that's fine.", ours=ours))
    got = _end(broker, _taken_as(broker, handover.COULD_NOT_REPLY, "looking_into"))
    assert (got["ok"], got.get("error", "")) == (not code, code)


def test_of_two_emails_in_one_thread_only_the_thank_you_closes(tmp_path: Path) -> None:
    """FALSIFIER: let the quiet ending cover its siblings, as a delivery does, and the real request closes with it."""
    box = _box("Thanks.")
    asked = _mail(3, ADMIN, 10, internetMessageId=IMID.replace("<", "<second-"))
    box.thread.append(asked)
    broker = _broker(tmp_path, box)
    thanks, other = _unanswered(broker), _unanswered(broker, asked["internetMessageId"], asked["id"])
    broker.handle({"action": "handover_row", "owed_id": thanks}, **ROOT)  # claimed: what a delivery would cover from
    assert _end(broker, thanks)["ok"] is True
    assert _row(broker.audit_db_path, asked["internetMessageId"])["closed_at"] is None and other != thanks


def test_a_mailbox_that_cannot_be_read_closes_nothing(tmp_path: Path) -> None:
    box = _box("Thanks.")
    box.inbox_status = 503
    assert _closes(tmp_path, box) == "mailbox_unread"
    unlisted = _box("Thanks.", hasAttachments=True, attachments=[])  # Graph says it has files and lists none
    (tmp_path / "b").mkdir()
    assert _closes(tmp_path / "b", unlisted) == "mailbox_unread"


def test_the_ending_files_and_says_nothing_and_the_seat_says_it_takes_it(tmp_path: Path) -> None:
    broker = _broker(tmp_path, _box("Thanks."))
    owed = _unanswered(broker)
    assert _end(broker, owed, message="You are welcome.")["error"] == "unworded"
    assert nothing_asked.FORM in broker.handle({"action": "handover_row", "owed_id": owed}, **ROOT)["supports"]
