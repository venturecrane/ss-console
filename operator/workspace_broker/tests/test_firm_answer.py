"""The firm's reply to a job's fixed question, read from the mailbox for the firm's workspace
(``firm_answer.py``): the thread after the question, its files, and which emails the seat took as requests.
Every value is invented."""

from __future__ import annotations

import base64
import hashlib
import json
import sqlite3

from workspace_broker import firm_answer
from workspace_broker.tests.test_reply_binding import ADMIN, GRAPH_ID, INBOX, IMID, FakeMailbox, _broker, _Response

REPLY_ID = "AAMkREPLYMESSAGE0002="
NEW_ID = "AAMkNEWREQUEST00003="
PDF = b"%PDF-1.4 served papers, invented"


class Mailbox(FakeMailbox):
    """The fake mailbox, with each message's file attachments and their bytes."""

    def __call__(self, request, timeout=None):
        url = request.full_url
        if request.method == "GET" and f"/messages/{REPLY_ID}/attachments" in url:
            self.calls.append((request.method, url))
            if url.endswith("/$value"):
                return _Response(PDF.decode("latin-1"))
            files = [
                {"@odata.type": "#microsoft.graph.fileAttachment", "id": "ATT-1", "name": "Served RFAs.pdf",
                 "contentType": "application/pdf", "size": len(PDF), "isInline": False},
                {"@odata.type": "#microsoft.graph.itemAttachment", "id": "ATT-2", "name": "an email", "size": 9},
            ]  # fmt: skip
            return _Response(json.dumps({"value": files}))
        return super().__call__(request, timeout)


def _message(gid: str, imid: str, at: str, text: str, *, files: bool = False) -> dict:
    return {
        "id": gid,
        "internetMessageId": imid,
        "from": {"emailAddress": {"address": ADMIN}},
        "conversationId": "CONV-1",
        "receivedDateTime": at,
        "isDraft": False,
        "parentFolderId": INBOX,
        "hasAttachments": files,
        "uniqueBody": {"contentType": "text", "content": text},
        "body": {"contentType": "text", "content": text + "\n> the question, quoted"},
    }


def _mailbox() -> Mailbox:
    box = Mailbox()
    box.thread = [
        _message("AAMkEARLIER00000004=", "<early@firm.example>", "2026-03-02T09:00:00Z", "before the question"),
        _message(REPLY_ID, "<answer@firm.example>", "2026-03-02T11:00:00Z", "The papers are attached.", files=True),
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
