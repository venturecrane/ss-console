"""The firm's reply to a job's fixed question, read from the mailbox for the firm's workspace
(``firm_answer.py``): the thread after the question, its files, and which emails the seat took as requests.
Every value is invented."""

from __future__ import annotations

import base64
import hashlib
import json
import sqlite3
import urllib.error

import pytest

from workspace_broker import firm_answer
from workspace_broker.tests.test_reply_binding import ADMIN, GRAPH_ID, INBOX, IMID, FakeMailbox, _broker, _Response

REPLY_ID = "AAMkREPLYMESSAGE0002="
NEW_ID = "AAMkNEWREQUEST00003="
PDF = b"%PDF-1.4 served papers, invented"


FILES = [
    {"@odata.type": "#microsoft.graph.fileAttachment", "id": "ATT-1", "name": "Served RFAs.pdf",
     "contentType": "application/pdf", "size": len(PDF), "isInline": False},
    {"@odata.type": "#microsoft.graph.itemAttachment", "id": "ATT-2", "name": "an email", "size": 9},
]  # fmt: skip


class Mailbox(FakeMailbox):
    """The fake mailbox, with each message's file attachments and their bytes; a message read that expands the
    attachments lists them on each message, as Graph does (``refuse_expand``: Graph refuses that query)."""

    refuse_expand = False

    def __call__(self, request, timeout=None):
        url = request.full_url
        if self.refuse_expand and "$expand=" in url:
            self.calls.append((request.method, url))
            raise urllib.error.HTTPError(url, 400, "bad expand", {}, None)  # type: ignore[arg-type]
        if request.method == "GET" and f"/messages/{REPLY_ID}/attachments" in url:
            self.calls.append((request.method, url))
            if url.endswith("/$value"):
                return _Response(PDF.decode("latin-1"))
            return _Response(json.dumps({"value": FILES}))
        if request.method == "GET" and "/messages/" in url and "/attachments?" in url:
            self.calls.append((request.method, url))
            return _Response(json.dumps({"value": []}))
        return super().__call__(request, timeout)


def _message(gid: str, imid: str, at: str, text: str, *, files: list[dict] | None = None) -> dict:
    return {
        "id": gid,
        "internetMessageId": imid,
        "from": {"emailAddress": {"address": ADMIN}},
        "conversationId": "CONV-1",
        "receivedDateTime": at,
        "isDraft": False,
        "parentFolderId": INBOX,
        "hasAttachments": bool(files),
        "attachments": files or [],
        "uniqueBody": {"contentType": "text", "content": text},
        "body": {"contentType": "text", "content": text + "\n> the question, quoted"},
    }


def _mailbox() -> Mailbox:
    box = Mailbox()
    box.thread = [
        _message("AAMkEARLIER00000004=", "<early@firm.example>", "2026-03-02T09:00:00Z", "before the question"),
        _message(REPLY_ID, "<answer@firm.example>", "2026-03-02T11:00:00Z", "The papers are attached.", files=FILES),
        _message(NEW_ID, "<new@firm.example>", "2026-03-02T12:00:00Z", "Also prepare a demand."),
    ]
    return box


def _queue(path: str, ref: str) -> None:
    conn = sqlite3.connect(path)
    try:
        with conn:
            conn.execute("CREATE TABLE IF NOT EXISTS demand_jobs (id TEXT, request_ref TEXT)")
            conn.execute("INSERT INTO demand_jobs VALUES ('J-1', ?)", (ref,))
    finally:
        conn.close()


def test_the_thread_after_the_question_carries_each_reply_its_files_and_whether_the_seat_queued_it(tmp_path) -> None:
    """FALSIFIER: drop the ``since`` filter and the email before the question is read as the answer."""
    broker = _broker(tmp_path, _mailbox())
    _queue(broker.audit_db_path, "new@firm.example")
    got = firm_answer.verb(broker, "firm_answer_thread", {"request_ref": IMID, "since": "2026-03-02T10:00:00Z"}, 1, 0)
    assert got["ok"] and got["requester"] == ADMIN
    assert [m["graph_message_id"] for m in got["messages"]] == [REPLY_ID, NEW_ID]
    reply, new = got["messages"]
    assert reply["text"] == "The papers are attached."  # its own words, not the quoted question
    assert [a["attachment_id"] for a in reply["attachments"]] == ["ATT-1"]  # an attached email is not a file
    assert (reply["queued"], new["queued"]) == (False, True)
    assert GRAPH_ID not in [m["graph_message_id"] for m in got["messages"]]  # the request itself is not a reply


def test_a_files_bytes_come_back_with_their_sha256_and_a_non_file_is_refused(tmp_path) -> None:
    broker = _broker(tmp_path, _mailbox())
    got = firm_answer.verb(broker, "firm_answer_file", {"graph_message_id": REPLY_ID, "attachment_id": "ATT-1"}, 1, 0)
    assert got["ok"] and base64.b64decode(got["b64"]) == PDF and got["sha256"] == hashlib.sha256(PDF).hexdigest()
    refused = firm_answer.verb(
        broker, "firm_answer_file", {"graph_message_id": REPLY_ID, "attachment_id": "ATT-2"}, 1, 0
    )
    assert refused == {"ok": False, "error": "not_a_file"}


def test_a_request_not_in_the_mailbox_is_refused(tmp_path) -> None:
    box = _mailbox()
    box.present = False
    broker = _broker(tmp_path, box)
    got = firm_answer.verb(broker, "firm_answer_thread", {"request_ref": IMID, "since": "2026-03-02T10:00:00Z"}, 1, 0)
    assert got == {"ok": False, "error": "request_not_found"}


def test_only_the_closed_list_of_lane_ledgers_is_ever_queried(tmp_path) -> None:
    """A table outside LANE_REQUESTS is never read, whatever it is named or holds: every statement run is a
    fixed string or binds the table name as a parameter, and none names the stray table."""
    path = str(tmp_path / "audit.db")
    conn = sqlite3.connect(path)
    with conn:
        conn.execute('CREATE TABLE "x_jobs; DROP TABLE drafting_jobs" (request_ref TEXT)')
        conn.execute("INSERT INTO \"x_jobs; DROP TABLE drafting_jobs\" VALUES ('stray@firm.example')")
        conn.execute("CREATE TABLE stray_jobs (request_ref TEXT)")
        conn.execute("INSERT INTO stray_jobs VALUES ('stray2@firm.example')")
        conn.execute("CREATE TABLE drafting_jobs (id TEXT, request_ref TEXT)")
        conn.execute("INSERT INTO drafting_jobs VALUES ('J-1', '<lane@firm.example>')")
        conn.execute("CREATE TABLE records_jobs (id TEXT)")  # a ledger with no request_ref column: skipped
    conn.close()
    seen: list[str] = []
    real = sqlite3.connect

    def traced(*a, **k):
        c = real(*a, **k)
        c.set_trace_callback(seen.append)
        return c

    sqlite3.connect = traced  # type: ignore[assignment]
    try:
        assert firm_answer.queued_refs(path) == frozenset({"lane@firm.example"})
    finally:
        sqlite3.connect = real  # type: ignore[assignment]
    assert seen and not any("stray" in s or "x_jobs" in s for s in seen)
    reads = [s for s in seen if s.startswith("SELECT request_ref")]
    assert reads == ["SELECT request_ref FROM drafting_jobs"]


def test_with_request_the_thread_read_also_gives_the_request_emails_own_words(tmp_path) -> None:
    """A readiness replay of a past job rebuilds its envelope from the request email itself once the request index
    has nulled its copy: its subject and whole body, html read as text; asked without it, nothing changes."""
    box = _mailbox()
    box.message = {**box.message, "subject": "Demand on 24-0001 (invented)",
                   "body": {"contentType": "html", "content": "<p>Please draft the demand.</p><p>Thanks</p>"}}  # fmt: skip
    broker = _broker(tmp_path, box)
    asked = {"request_ref": IMID, "since": "9999-12-31T23:59:59Z", "with_request": True}
    got = firm_answer.verb(broker, "firm_answer_thread", asked, 1, 0)
    assert got["ok"] and got["messages"] == []  # no message is after that time
    assert got["request"]["subject"] == "Demand on 24-0001 (invented)"
    assert "Please draft the demand." in got["request"]["text"] and "<p>" not in got["request"]["text"]
    plain = firm_answer.verb(broker, "firm_answer_thread", {**asked, "with_request": "yes"}, 1, 0)
    assert "request" not in plain  # only a literal true asks for it


def _sent(gid: str, imid: str, at: str, to: str, text: str) -> dict:
    return {
        "id": gid,
        "internetMessageId": imid,
        "conversationId": "CONV-1",
        "sentDateTime": at,
        "isDraft": False,
        "toRecipients": [{"emailAddress": {"address": to}}],
        "uniqueBody": {"contentType": "text", "content": text},
    }


def test_what_the_mailbox_sent_after_the_question_is_its_own_list_hand_replies_included(tmp_path) -> None:
    """A reply sent by hand (no audit row) and the seat's own delivery are both in ``sent``; ``messages`` is
    exactly what an older workspace read before. FALSIFIER: mix them into ``messages`` and today's workspace
    reads the Operator's own replies as new firm emails."""
    box = _mailbox()
    broker = _broker(tmp_path, box)
    asked = {"request_ref": IMID, "since": "2026-03-02T10:00:00Z"}
    before = firm_answer.verb(broker, "firm_answer_thread", asked, 1, 0)
    assert before["sent"] == []
    box.sent += [
        _sent("AAMkEARLYSENT0000001=", "<early-sent@op.example>", "2026-03-02T09:30:00Z", ADMIN, "before"),
        _sent("AAMkHANDREPLY000001=", "<hand@op.example>", "2026-03-02T11:30:00Z", ADMIN, "Sent by hand."),
        _sent("AAMkDELIVERED000001=", "<ours@op.example>", "2026-03-02T12:30:00Z", ADMIN, "The draft is filed."),
    ]
    got = firm_answer.verb(broker, "firm_answer_thread", asked, 1, 0)
    assert got["messages"] == before["messages"]
    assert [m["graph_message_id"] for m in got["sent"]] == ["AAMkHANDREPLY000001=", "AAMkDELIVERED000001="]
    hand = got["sent"][0]
    assert (hand["internet_message_id"], hand["recipients"], hand["text"]) == (
        "<hand@op.example>", [ADMIN], "Sent by hand."
    )  # fmt: skip


def test_an_unread_sent_items_leaves_sent_absent_never_empty(tmp_path) -> None:
    class Busy(Mailbox):
        def __call__(self, request, timeout=None):
            if request.method == "GET" and "/mailFolders/sentitems/messages" in request.full_url:
                raise OSError("Graph is busy")
            return super().__call__(request, timeout)

    box = Busy()
    box.thread = _mailbox().thread
    got = firm_answer.verb(
        _broker(tmp_path, box), "firm_answer_thread", {"request_ref": IMID, "since": "2026-03-02T10:00:00Z"}, 1, 0
    )
    assert got["ok"] and "sent" not in got
    assert [m["graph_message_id"] for m in got["messages"]] == [REPLY_ID, NEW_ID]


def _asked(tmp_path, box: FakeMailbox, since: str) -> dict:
    return firm_answer.verb(_broker(tmp_path, box), "firm_answer_thread", {"request_ref": IMID, "since": since}, 1, 0)


def test_a_message_in_the_claims_own_second_is_not_after_the_claim(tmp_path) -> None:
    """Graph writes whole seconds and the claim milliseconds. FALSIFIER: compare them as text and the message is
    given both before the claim and after it."""
    got = _asked(tmp_path, _mailbox(), "2026-03-02T11:00:00.500Z")
    assert [m["graph_message_id"] for m in got["messages"]] == [NEW_ID]
    box = _mailbox()
    box.sent = [_sent("AAMkSAMESECOND00001=", "<same@op.example>", "2026-03-02T11:00:00Z", ADMIN, "same second")]
    sent = firm_answer.sent_after(_broker(tmp_path, box).msgraph, "CONV-1", "2026-03-02T11:00:00Z")
    assert sent == []
    assert firm_answer.not_after("2026-03-02T11:00:00Z", "2026-03-02T11:00:00.500Z")
    assert not firm_answer.not_after("2026-03-02T11:00:01Z", "2026-03-02T11:00:00.500Z")


def test_a_pdf_sent_inline_after_the_claim_is_listed_with_no_read_of_its_own(tmp_path) -> None:
    """FALSIFIER: gate the list on ``hasAttachments``, false for an inline-only file, and the PDF is missed."""
    box = _mailbox()
    phone = {**FILES[0], "id": "ATT-P", "name": "Invented phone scan.pdf", "isInline": True}
    box.thread[1] |= {"attachments": [phone], "hasAttachments": False}
    got = _asked(tmp_path, box, "2026-03-02T10:00:00Z")
    (listed,) = got["messages"][0]["attachments"]
    assert (listed["attachment_id"], listed["inline"]) == ("ATT-P", True)
    assert set(got["messages"][0]) == {
        "graph_message_id", "internet_message_id", "sender", "received_at", "text", "attachments", "queued"
    }  # fmt: skip
    assert not [u for _m, u in box.calls if "/attachments?" in u]


def test_a_thread_graph_will_not_expand_is_read_plainly_and_its_files_by_message(tmp_path) -> None:
    box = _mailbox()
    for m in box.thread:
        m.pop("attachments")
    box.refuse_expand = True
    box.sent = [_sent("AAMkHANDREPLY000001=", "<hand@op.example>", "2026-03-02T11:30:00Z", ADMIN, "By hand.")]
    got = _asked(tmp_path, box, "2026-03-02T10:00:00Z")
    assert [[a["attachment_id"] for a in m["attachments"]] for m in got["messages"]] == [["ATT-1"], []]
    assert [m["attachments"] for m in got["sent"]] == [[]]


def test_an_empty_list_on_a_message_with_attachments_is_read_again_then_marked_unread(tmp_path) -> None:
    """After the claim: the thread's read listed nothing though Graph says the message has attachments. Its own
    read gives them; when that lists nothing either, the message is marked, never "no files"."""
    box = _mailbox()
    box.thread[1]["attachments"] = []
    box.thread[2] |= {"attachments": [], "hasAttachments": True}  # its own read is empty too
    reply, new = _asked(tmp_path, box, "2026-03-02T10:00:00Z")["messages"]
    assert [a["attachment_id"] for a in reply["attachments"]] == ["ATT-1"] and "attachments_unread" not in reply
    assert new["attachments_unread"] is True and "attachments" not in new


def test_a_message_after_the_claim_with_no_list_at_all_is_read_again_then_marked_unread(tmp_path) -> None:
    box = _mailbox()
    for m in box.thread[1:]:
        del m["attachments"]
    box.thread[2]["hasAttachments"] = True  # and its own read lists nothing
    reply, new = _asked(tmp_path, box, "2026-03-02T10:00:00Z")["messages"]
    assert [a["attachment_id"] for a in reply["attachments"]] == ["ATT-1"]
    assert new["attachments_unread"] is True and "attachments" not in new


def test_what_is_not_a_file_after_the_claim_is_named_and_only_then_is_the_field_there(tmp_path) -> None:
    """FALSIFIER: drop the field and a forwarded email or a cloud link in a later reply is missed with nobody told."""
    box = _mailbox()
    link = {"@odata.type": "#microsoft.graph.referenceAttachment", "id": "ATT-3", "name": "Invented folder"}
    box.thread[1]["attachments"] = [*FILES, link, {"name": "Invented no id.pdf"}]
    reply, new = _asked(tmp_path, box, "2026-03-02T10:00:00Z")["messages"]
    assert [a["attachment_id"] for a in reply["attachments"]] == ["ATT-1"]
    assert reply["attachments_skipped"] == [
        {"name": "an email", "type": "item_attachment"},
        {"name": "Invented folder", "type": "reference_attachment"},
        {"name": "Invented no id.pdf", "type": "other_attachment"},
    ]
    assert "attachments_skipped" not in new  # nothing to name: the message is exactly as it was


def test_an_attachment_with_no_type_after_the_claim_is_a_file_to_fetch(tmp_path) -> None:
    box = _mailbox()
    box.thread[1]["attachments"] = [{k: v for k, v in FILES[0].items() if k != "@odata.type"}]
    got = _asked(tmp_path, box, "2026-03-02T10:00:00Z")
    assert [a["attachment_id"] for a in got["messages"][0]["attachments"]] == ["ATT-1"]


class _OneRefused(Mailbox):
    """Graph gives one message's own attachment list as an error (503), or as a list with no end."""

    refused = ""
    endless = ""

    def __call__(self, request, timeout=None):
        url = request.full_url
        if self.refused and f"/messages/{self.refused}/attachments" in url:
            raise urllib.error.HTTPError(url, 503, "busy", {}, None)  # type: ignore[arg-type]
        if self.endless and (f"/messages/{self.endless}/attachments" in url or "more-of-list" in url):
            more = "https://graph.microsoft.com/v1.0/more-of-list"
            return _Response(json.dumps({"value": [FILES[0]], "@odata.nextLink": more}))
        return super().__call__(request, timeout)


def _unlisted(box: Mailbox) -> Mailbox:
    """Every message without a list from the thread's own read, so each is read on its own."""
    box.thread = _mailbox().thread
    for m in box.thread:
        del m["attachments"]
    return box


@pytest.mark.parametrize("how", ["refused", "endless"])
def test_one_message_whose_list_cannot_be_read_never_hides_the_others(tmp_path, how) -> None:
    """FALSIFIER: let the failure out of ``_files`` and every later message is lost with it."""
    box = _unlisted(_OneRefused())
    setattr(box, how, NEW_ID)
    reply, new = _asked(tmp_path, box, "2026-03-02T10:00:00Z")["messages"]
    assert [a["attachment_id"] for a in reply["attachments"]] == ["ATT-1"]
    assert new["attachments_unread"] is True and new["text"] == "Also prepare a demand."


def test_one_sent_message_whose_list_cannot_be_read_never_drops_the_sent_list(tmp_path) -> None:
    box = _unlisted(_OneRefused())
    box.refused = "AAMkHANDREPLY000001="
    box.sent = [_sent("AAMkHANDREPLY000001=", "<hand@op.example>", "2026-03-02T11:30:00Z", ADMIN, "By hand."),
                _sent("AAMkDELIVERED000001=", "<ours@op.example>", "2026-03-02T12:30:00Z", ADMIN, "Filed.")]  # fmt: skip
    hand, ours = _asked(tmp_path, box, "2026-03-02T10:00:00Z")["sent"]
    assert hand["attachments_unread"] is True and hand["text"] == "By hand."
    assert ours["attachments"] == []


def test_a_slow_mailbox_stops_the_reads_of_single_lists_and_still_gives_the_thread(tmp_path, monkeypatch) -> None:
    """FALSIFIER: read every list however long it takes and the caller gives up on the whole thread."""
    monkeypatch.setattr(firm_answer, "OWN_READS_S", 0.0)
    got = _asked(tmp_path, _unlisted(Mailbox()), "2026-03-02T10:00:00Z")
    assert [m["attachments_unread"] for m in got["messages"]] == [True, True]


def test_a_file_shared_as_a_link_in_a_reply_comes_with_its_address_and_the_judged_words_stay_as_they_were(
    tmp_path,
) -> None:
    """FALSIFIER: put the address in ``text`` and the words that answer a job's one question are no longer theirs."""
    box = _mailbox()
    link = '<p>Here: <a href="https://files.example/s/1">Signed copy.pdf</a></p>'
    box.thread[1]["uniqueBody"] = {"contentType": "html", "content": link}
    got = firm_answer.verb(
        _broker(tmp_path, box),
        "firm_answer_thread",
        {"request_ref": IMID, "since": "2026-03-02T10:00:00Z"},
        1,
        0,
    )
    reply, plain = got["messages"]
    assert reply["text"] == "Here: Signed copy.pdf"
    assert reply["text_with_links"] == "Here: Signed copy.pdf <https://files.example/s/1>"
    assert "text_with_links" not in plain
