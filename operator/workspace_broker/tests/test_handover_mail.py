"""The hand-over row carries its request email's Graph id and thread id; the workspace reads the request and
the thread by them, up to its claim; a later email in the thread keeps its own row and is claimed in its turn
(``handover_mail.py``).
Every value is invented."""

from __future__ import annotations

import sqlite3
from datetime import datetime, timedelta, timezone

import pytest

from workspace_broker import handover, handover_mail, handover_return, smd_owed
from workspace_broker.tests.test_reply_binding import GRAPH_ID, INBOX, FakeMailbox, _broker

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


def test_a_delivery_closes_only_its_own_row_and_an_unclaimed_sibling_in_its_thread_is_claimed_next(tmp_path) -> None:
    """A second email in the thread, arrived before the first row's claim and not itself claimed, is the
    attorney's own question: one delivery never closes it unanswered. It stays open, and its own claim takes it.
    FALSIFIER: close the sibling as covered by the first row's delivery and it is never answered."""
    path = str(tmp_path / "audit.db")
    now = datetime.now(timezone.utc)
    first, second = (_open(path, f"AAMkTHREADMESSAGE{n}0000=") for n in (1, 2))
    for owed in (first, second):
        _set(path, owed, conversation_id="CONV-7")
    _set(path, first, created_at=_stamp(now - timedelta(minutes=30)), claimed_at=_stamp(now - timedelta(minutes=10)))
    _set(path, second, created_at=_stamp(now - timedelta(minutes=20)))
    assert handover_return.deliver(path, None, first, "new_document", FILED, [])["delivered"] is True
    assert _row(path, second)["closed_at"] is None
    assert handover_return.read_row(path, second)["claimed_at"]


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
