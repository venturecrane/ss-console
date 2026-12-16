"""The hand-over row carries its request email's Graph id and thread id; the workspace reads the request and
the thread by them, up to its claim; a later email in the thread is covered or queued (``handover_mail.py``).
Every value is invented."""

from __future__ import annotations

import json
import sqlite3
import urllib.error
import urllib.parse
from datetime import datetime, timedelta, timezone

import pytest

from workspace_broker import firm_answer, handover, handover_mail, handover_return, smd_owed
from workspace_broker.tests.test_reply_binding import GRAPH_ID, INBOX, FakeMailbox, _broker, _Response

SHA = "a" * 64
FILED = [{"file_id": "F-1", "name": "Brief.docx", "bytes": 10, "sha256": SHA}]
ROOT = {"peer_pid": 1, "peer_uid": 0}


@pytest.fixture(autouse=True)
def on(monkeypatch):
    monkeypatch.setattr(handover, "switched_on", lambda: frozenset({"could_not_reply", "change_to_filed"}))


def _open(path: str, ref: str) -> str:
    assert smd_owed.owe_not_fulfilled(path, lambda r: "row", ref, "looking_into") is True
    conn = sqlite3.connect(path)
    try:
        return conn.execute("SELECT id FROM smd_owed WHERE request_ref = ?", (ref,)).fetchone()[0]
    finally:
        conn.close()


def _row(path: str, owed: str) -> dict:
    conn = sqlite3.connect(path)
    conn.row_factory = sqlite3.Row
    try:
        return dict(conn.execute("SELECT * FROM smd_owed WHERE id = ?", (owed,)).fetchone())
    finally:
        conn.close()


def test_the_seat_fills_each_open_rows_graph_id_and_thread_from_the_mailbox(tmp_path) -> None:
    """FALSIFIER: drop fill and a reply row reaches the workspace with no way to read its request."""
    path = str(tmp_path / "audit.db")
    owed, other = _open(path, "AAMkREQUEST0000000001="), _open(path, "AAMkUNKNOWN0000000002=")
    found = {"AAMkREQUEST0000000001=": {"graph_message_id": "AAMkREQUEST0000000001=", "conversation_id": "CONV-9"}}
    assert handover_mail.fill(path, found.get) == 1
    assert (_row(path, owed)["request_graph_id"], _row(path, owed)["conversation_id"]) == (
        "AAMkREQUEST0000000001=",
        "CONV-9",
    )
    assert _row(path, other)["conversation_id"] == ""  # not found: left, tried again on the next sweep

    def broken(_ref: str):
        raise OSError("mailbox down")

    assert handover_mail.fill(path, broken) == 0
    (served,) = [r for r in smd_owed.open_items(path)["owed"] if r["id"] == owed]
    assert served["conversation_id"] == "CONV-9"  # the tick's read carries the thread id, nothing more


def test_the_workspaces_first_read_is_its_claim(tmp_path) -> None:
    path = str(tmp_path / "audit.db")
    owed = _open(path, "AAMkREQUEST0000000001=")
    first = handover_return.read_row(path, owed)["claimed_at"]
    assert first and handover_return.read_row(path, owed)["claimed_at"] == first


def _stamp(dt: datetime) -> str:
    return dt.strftime("%Y-%m-%dT%H:%M:%S.") + f"{dt.microsecond // 1000:03d}Z"


def _set(path: str, owed: str, **cols: str) -> None:
    conn = sqlite3.connect(path)
    try:
        with conn:
            for k, v in cols.items():
                conn.execute(f"UPDATE smd_owed SET {k} = ? WHERE id = ?", (v, owed))  # noqa: S608 - each column name is a keyword this test passes, never input
    finally:
        conn.close()


def test_a_delivery_covers_an_earlier_unclaimed_row_of_its_thread_and_leaves_a_later_one_queued(tmp_path) -> None:
    """Before the claim a later email is part of the row (covered by its delivery); after it, its own row waits."""
    path = str(tmp_path / "audit.db")
    now = datetime.now(timezone.utc)
    first, before, after = (_open(path, f"AAMkTHREADMESSAGE{n}0000=") for n in (1, 2, 3))
    for owed in (first, before, after):
        _set(path, owed, conversation_id="CONV-7")
    _set(path, first, created_at=_stamp(now - timedelta(minutes=30)), claimed_at=_stamp(now - timedelta(minutes=10)))
    _set(path, before, created_at=_stamp(now - timedelta(minutes=20)))
    _set(path, after, created_at=_stamp(now - timedelta(minutes=5)))
    assert handover_return.deliver(path, None, first, "new_document", FILED, [])["delivered"] is True
    assert _row(path, before)["closed_why"] == f"handover_covered:{first}"
    assert _row(path, after)["closed_at"] is None


def _thread_box(late: str) -> FakeMailbox:
    box = FakeMailbox(body={"contentType": "html", "content": "<p>Please send me the <b>notice</b>.</p>"})
    box.thread = [
        {"id": "AAMkEARLIER00000000001=", "conversationId": "CONV-1", "parentFolderId": INBOX, "isDraft": False,
         "from": {"emailAddress": {"address": "admin@firm.example"}}, "subject": "Re: notice",
         "receivedDateTime": "2020-01-01T00:00:00Z", "body": {"contentType": "text", "content": "First ask."}},
        {"id": "AAMkLATER0000000000001=", "conversationId": "CONV-1", "parentFolderId": INBOX, "isDraft": False,
         "from": {"emailAddress": {"address": "admin@firm.example"}}, "subject": "Re: notice",
         "receivedDateTime": late, "body": {"contentType": "text", "content": "One more thing."}},
    ]  # fmt: skip
    return box


def test_the_workspace_reads_the_request_and_its_thread_by_id_up_to_its_claim(tmp_path) -> None:
    later = (datetime.now(timezone.utc) + timedelta(hours=1)).strftime("%Y-%m-%dT%H:%M:%SZ")
    broker = _broker(tmp_path, _thread_box(later))
    owed = _open(str(broker.audit_db_path), GRAPH_ID)
    row = broker.handle({"action": "handover_row", "owed_id": owed}, **ROOT)["row"]
    assert (row["request_graph_id"], row["conversation_id"]) == (GRAPH_ID, "CONV-1")
    got = broker.handle({"action": "handover_mail", "owed_id": owed}, **ROOT)
    assert got["request"]["text"] == "Please send me the notice."
    assert [m["graph_message_id"] for m in got["thread"]] == ["AAMkEARLIER00000000001=", GRAPH_ID]
    # The email after the claim is not part of this row: its own row waits behind it.


def test_a_request_the_mailbox_does_not_hold_is_refused_and_the_mail_is_root_only(tmp_path) -> None:
    box = _thread_box("2020-01-02T00:00:00Z")
    box.present = False
    broker = _broker(tmp_path, box)
    owed = _open(str(broker.audit_db_path), GRAPH_ID)
    assert broker.handle({"action": "handover_mail", "owed_id": owed}, **ROOT) == {
        "ok": False,
        "error": "request_not_found",
    }
    with pytest.raises(PermissionError):
        broker.handle({"action": "handover_mail", "owed_id": owed}, peer_pid=42, peer_uid=1000)


def test_the_seats_sweep_fills_the_ids_before_the_tick_reads_them(tmp_path) -> None:
    broker = _broker(tmp_path, _thread_box("2020-01-02T00:00:00Z"))
    owed = _open(str(broker.audit_db_path), GRAPH_ID)
    assert broker.handle({"action": "handover_sweep"}, **ROOT)["ok"] is True
    assert _row(str(broker.audit_db_path), owed)["conversation_id"] == "CONV-1"


def _file(aid: str, name: str, size: int, *, inline: bool = False, kind: str = "fileAttachment") -> dict:
    return {"@odata.type": f"#microsoft.graph.{kind}", "id": aid, "name": name,
            "contentType": "application/pdf", "size": size, "isInline": inline}  # fmt: skip


def _earlier(**over) -> dict:
    return {"id": "AAMkEARLIER00000000001=", "conversationId": "CONV-1", "parentFolderId": INBOX, "isDraft": False,
            "from": {"emailAddress": {"address": "admin@firm.example"}}, "subject": "Re: notice",
            "receivedDateTime": "2020-01-01T00:00:00Z", "body": {"contentType": "text", "content": "First ask."},
            **over}  # fmt: skip


def _mail(tmp_path, box: FakeMailbox) -> dict:
    broker = _broker(tmp_path, box)
    owed = _open(str(broker.audit_db_path), GRAPH_ID)
    broker.handle({"action": "handover_row", "owed_id": owed}, **ROOT)
    return broker.handle({"action": "handover_mail", "owed_id": owed}, **ROOT)


def test_every_message_lists_its_files_in_the_threads_own_read_the_request_emails_included(tmp_path) -> None:
    """FALSIFIER: gate the list on ``hasAttachments`` and the PDF a phone sent inline is missed; read each
    message's list apart and a long thread runs past the broker's wait."""
    box = FakeMailbox(
        hasAttachments=False,  # Graph leaves it false for an inline-only file
        attachments=[_file("ATT-R", "Invented request scan.pdf", 9_500_000, inline=True)],
        body={"contentType": "text", "content": "Please see the attached."},
    )
    box.thread = [_earlier(hasAttachments=False, attachments=[])]
    got = _mail(tmp_path, box)
    assert [(a["attachment_id"], a["size"], a["inline"]) for a in got["request"]["attachments"]] == [
        ("ATT-R", 9_500_000, True)
    ]
    (early,) = [m for m in got["thread"] if m["graph_message_id"] == "AAMkEARLIER00000000001="]
    assert early["attachments"] == [] and early["attachments_skipped"] == []
    threads = [u for _m, u in box.calls if "/messages?" in u and "conversationId eq" in urllib.parse.unquote(u)]
    assert len(threads) == 1
    assert urllib.parse.unquote(threads[0]).endswith("&$expand=attachments($select=id,name,contentType,size,isInline)")
    assert not [u for _m, u in box.calls if "/attachments" in u.split("?", 1)[0]]  # no read per message


def test_a_forwarded_email_and_a_cloud_link_are_named_and_a_missing_list_is_unread(tmp_path) -> None:
    box = FakeMailbox(attachments=[_file("ATT-I", "Invented forwarded note", 900, kind="itemAttachment"),
                                   _file("ATT-L", "Invented shared folder", 0, kind="referenceAttachment"),
                                   _file("ATT-F", "Invented served set.pdf", 4000)])  # fmt: skip
    box.thread = [_earlier()]  # Graph gave this one no list
    got = _mail(tmp_path, box)
    assert [a["attachment_id"] for a in got["request"]["attachments"]] == ["ATT-F"]
    assert got["request"]["attachments_skipped"] == [
        {"name": "Invented forwarded note", "type": "item_attachment"},
        {"name": "Invented shared folder", "type": "reference_attachment"},
    ]
    (early,) = [m for m in got["thread"] if m["graph_message_id"] == "AAMkEARLIER00000000001="]
    assert early.get("attachments_unread") is True and "attachments" not in early


class _Refusing(FakeMailbox):
    """Graph refuses a message list that expands the attachments; ``own``: the request email's own list, or None
    when that is refused too."""

    own: list[dict] | None = None

    def __call__(self, request, timeout=None):
        if "$expand=" in request.full_url:
            self.calls.append((request.method, request.full_url))
            raise urllib.error.HTTPError(request.full_url, 400, "bad expand", {}, None)  # type: ignore[arg-type]
        if f"/messages/{GRAPH_ID}/attachments" in request.full_url:
            self.calls.append((request.method, request.full_url))
            if self.own is None:
                raise urllib.error.HTTPError(request.full_url, 503, "busy", {}, None)  # type: ignore[arg-type]
            return _Response(json.dumps({"value": self.own}))
        return super().__call__(request, timeout)


def test_a_thread_graph_will_not_expand_still_comes_back_each_message_marked_unread(tmp_path) -> None:
    """FALSIFIER: let the refusal out and the lead gets no request at all; read it as no files and they are lost."""
    box = _Refusing(body={"contentType": "text", "content": "Please see the attached."})
    box.thread = [_earlier()]
    got = _mail(tmp_path, box)
    assert got["ok"] and got["request"]["text"] == "Please see the attached."
    assert [m["attachments_unread"] for m in got["thread"]] == [True, True]
    assert not [m for m in got["thread"] if "attachments" in m or "graph_attachments" in m]


class _LongList(FakeMailbox):
    """The rest of a long attachment list, given on a page of its own (or refused)."""

    rest: list[dict] | None = None

    def __call__(self, request, timeout=None):
        if "rest-of-list" in request.full_url:
            if self.rest is None:
                raise urllib.error.HTTPError(request.full_url, 503, "busy", {}, None)  # type: ignore[arg-type]
            return _Response(json.dumps({"value": self.rest}))
        return super().__call__(request, timeout)


def test_a_long_attachment_list_is_read_to_its_end_or_marked_unread(tmp_path) -> None:
    """FALSIFIER: take the first part as the whole list and the last files are missed with nobody told."""
    over = {"attachments": [_file("ATT-1", "Invented one.pdf", 10)],
            "attachments@odata.nextLink": "https://graph.microsoft.com/v1.0/rest-of-list"}  # fmt: skip
    box = _LongList(**over)
    box.rest = [_file("ATT-2", "Invented two.pdf", 20)]
    got = _mail(tmp_path, box)["request"]
    assert [a["attachment_id"] for a in got["attachments"]] == ["ATT-1", "ATT-2"]
    (tmp_path / "again").mkdir()
    part = _mail(tmp_path / "again", _LongList(**over))["request"]
    assert part.get("attachments_unread") is True and "attachments" not in part


def test_an_attachment_with_no_type_is_listed_to_fetch_or_named_never_dropped(tmp_path) -> None:
    """Graph need not return ``@odata.type`` beside a ``$select``. FALSIFIER: keep only what is typed a file and it
    is gone with nobody told."""
    untyped = {k: v for k, v in _file("ATT-U", "Invented untyped.pdf", 70).items() if k != "@odata.type"}
    nameless = {"name": "Invented no id.pdf"}
    got = _mail(tmp_path, FakeMailbox(attachments=[untyped, nameless]))["request"]
    assert [a["attachment_id"] for a in got["attachments"]] == ["ATT-U"]
    assert got["attachments_skipped"] == [{"name": "Invented no id.pdf", "type": "other_attachment"}]


class _OwnList(FakeMailbox):
    """The request email's own list read apart, as ``own``; the thread's read gives what the message holds."""

    own: list[dict] = []

    def __call__(self, request, timeout=None):
        if f"/messages/{GRAPH_ID}/attachments" in request.full_url:
            self.calls.append((request.method, request.full_url))
            return _Response(json.dumps({"value": self.own}))
        return super().__call__(request, timeout)


@pytest.mark.parametrize("listed", [{}, {"attachments": []}])
def test_a_message_with_attachments_and_no_list_or_an_empty_one_is_unread(tmp_path, listed) -> None:
    """A query Graph does not honour can fail with no error. FALSIFIER: read either as "no files" and the firm's
    file is missed silently."""
    box = _OwnList(hasAttachments=True, **listed)  # and the request's own read lists nothing either
    box.thread = [_earlier(hasAttachments=True, **listed)]
    got = _mail(tmp_path, box)
    for m in got["thread"]:
        assert m.get("attachments_unread") is True and "attachments" not in m and "has_attachments" not in m


@pytest.mark.parametrize("box", [_Refusing(), _OwnList(hasAttachments=True, attachments=[])])
def test_the_request_emails_own_list_is_read_once_when_the_threads_read_gave_none(tmp_path, box) -> None:
    """FALSIFIER: leave the request email unread and the papers it carried are never fetched; read each message's
    list too and a long thread runs past the broker's wait."""
    box.own = [_file("ATT-R", "Invented request scan.pdf", 900)]
    box.thread = [_earlier(hasAttachments=True)]
    got = _mail(tmp_path, box)
    assert [a["attachment_id"] for a in got["request"]["attachments"]] == ["ATT-R"]
    (early,) = [m for m in got["thread"] if m["graph_message_id"] == "AAMkEARLIER00000000001="]
    assert early["attachments_unread"] is True
    assert len([u for _m, u in box.calls if "/attachments?" in u]) == 1


def test_every_thread_read_asks_for_the_one_sign_of_a_list_left_out() -> None:
    """A fake mailbox gives ``hasAttachments`` whether asked or not; Graph gives only what is selected."""
    for select in (handover_mail.SELECT, firm_answer.SELECT, firm_answer.SENT_SELECT):
        assert "hasAttachments" in select.split(",")


def test_a_file_shared_as_a_link_reaches_the_workspace_with_its_address(tmp_path) -> None:
    box = _thread_box("2099-01-01T00:00:00Z")
    link = '<p>Please file <a href="https://files.example/s/1">Signed copy.pdf</a></p>'
    for m in (box.thread[0], box.message):
        m |= {"body": {"contentType": "html", "content": link}, "hasAttachments": False, "attachments": []}
    broker = _broker(tmp_path, box)
    owed = _open(broker.audit_db_path, GRAPH_ID)
    handover_return.read_row(broker.audit_db_path, owed)
    got = handover_mail.mail(broker.audit_db_path, broker.msgraph, owed)
    said = "Please file Signed copy.pdf <https://files.example/s/1>"
    for m in (got["request"], got["thread"][0]):
        assert (m["text"], m["text_with_links"]) == ("Please file Signed copy.pdf", said)
    assert got["request"]["attachments"] == []  # a link is never listed as an attached file
