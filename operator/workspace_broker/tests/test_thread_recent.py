"""``thread_recent`` (thread_recent.py): what this mailbox already said in the
turn's own thread, so the reply never contradicts it (A&P 2026-11-23).

The replay, with invented names: an attorney asked to cut a set to "120125";
SMD's note in the thread said each set was cut to 120; his next email,
"120-125", opened a turn that could not see the note. The verb hands that turn
the note.
"""

from __future__ import annotations

import json
import sqlite3
import sys
import urllib.error
import urllib.parse
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import test_reply_binding as rb
from workspace_broker import thread_recent
from workspace_broker.drafting_ledger import DraftingLedger
from workspace_broker.drafting_verbs import DraftingVerbs
from workspace_broker.litigation_ledger import LitigationLedger

NOTE = "The special interrogatories on matter 900417 are cut to the 120 most important in each set."
OTHER = "paralegal@firm.example"


def _iso(dt: datetime) -> str:
    return dt.strftime("%Y-%m-%dT%H:%M:%SZ")


def _to(*addresses: str) -> list[dict]:
    return [{"emailAddress": {"address": a}} for a in addresses]


class ThreadMailbox(rb.FakeMailbox):
    """The reply-binding fake, plus the received-in-conversation read and a
    switch that fails the sent read."""

    def __init__(self, **over) -> None:
        super().__init__(**over)
        self.received: list[dict] | None = None
        self.sent_status: int | None = None

    def __call__(self, request, timeout=None):
        url = request.full_url
        decoded = urllib.parse.unquote(url)
        if request.method == "GET" and "/mailFolders/sentitems/messages" in url and self.sent_status:
            self.calls.append((request.method, url))
            raise urllib.error.HTTPError(url, self.sent_status, "x", {}, None)  # type: ignore[arg-type]
        if (
            request.method == "GET"
            and "/mailFolders/" not in url
            and "/messages?" in url
            and "conversationId eq" in decoded
        ):
            self.calls.append((request.method, url))
            return rb._Response(json.dumps({"value": self.received if self.received is not None else [self.message]}))
        return super().__call__(request, timeout)


def _seat(tmp_path: Path, *, drafting: bool = False):
    box = ThreadMailbox()
    broker = rb._broker(tmp_path, box)
    if drafting:
        db = str(tmp_path / "audit.db")
        broker.drafting = DraftingVerbs(
            DraftingLedger(db, tmp_path / "queue"), customer_yaml=str(broker.customer_path), audit_append=None
        )
    return broker, box


def _ask(broker, pid: int = rb.GATEWAY_PID, **req) -> dict:
    return broker.handle(
        {"action": "thread_recent", "graph_message_id": rb.GRAPH_ID, **req}, peer_pid=pid, peer_uid=rb.AGENT_UID
    )


def _msg(mid: str, minutes: int, preview: str, to: tuple[str, ...] = (rb.ADMIN,), **extra) -> dict:
    return {
        "id": mid,
        "conversationId": "CONV-1",
        "sentDateTime": _iso(datetime.now(timezone.utc) - timedelta(minutes=minutes)),
        "bodyPreview": preview,
        "toRecipients": _to(*to),
        "ccRecipients": [],
        **extra,
    }


def test_the_note_sent_in_the_thread_reaches_the_turn(tmp_path: Path) -> None:
    """FALSIFIER: without the verb the turn saw only the email it answers."""
    broker, box = _seat(tmp_path)
    box.sent = [
        _msg("SENT-NOTE", 1, NOTE, attachments=[{"name": "Special Interrogatories Set One.docx"}, "not a row"]),
        _msg("SENT-OLD", 6, "How many interrogatories should each set be cut to?"),
        {**_msg("SENT-ELSEWHERE", 0, "another thread"), "conversationId": "CONV-2"},
    ]
    out = _ask(broker)
    assert out["accepted"] is True
    assert [s["text"] for s in out["sent"]] == ["How many interrogatories should each set be cut to?", NOTE]
    assert out["sent"][-1]["files"] == ["Special Interrogatories Set One.docx"]
    assert out["sent"][-1]["to"] == [rb.ADMIN]
    # Attachment names ride the sent query: no per-message read.
    assert not [u for _m, u in box.calls if "/attachments" in u]
    assert any("$expand=attachments" in urllib.parse.unquote(u) for _m, u in box.calls)


def test_a_message_to_someone_else_is_not_shown(tmp_path: Path) -> None:
    broker, box = _seat(tmp_path)
    box.sent = [
        _msg("FWD", 2, "Forwarding the set for review.", to=(OTHER,)),
        _msg("CC", 1, NOTE, to=(OTHER,), ccRecipients=_to(rb.ADMIN)),
    ]
    out = _ask(broker)
    assert [s["text"] for s in out["sent"]] == [NOTE]
    assert out["sent"][0]["to"] == [OTHER, rb.ADMIN]


@pytest.mark.parametrize(
    "preview",
    [
        f"{NOTE} From: Dana Example Sent: Monday Reduce the rogs to 120125",
        f"{NOTE} -----Original Message----- Reduce the rogs",
        f"{NOTE} On Mon, Nov 23, 2026 at 1:26 PM Dana Example wrote: Reduce the rogs",
        f"{NOTE} > Reduce the rogs",
    ],
)
def test_the_quoted_original_is_cut_from_the_preview(tmp_path: Path, preview: str) -> None:
    """The firm's own words never land in a block the model is told never to contradict."""
    broker, box = _seat(tmp_path)
    box.sent = [_msg("N", 1, preview)]
    assert _ask(broker)["sent"][0]["text"] == NOTE


def test_only_the_newest_messages_and_a_short_preview(tmp_path: Path) -> None:
    broker, box = _seat(tmp_path)
    box.sent = [_msg(f"S{i}", i, "x" * 900) for i in range(9)]
    out = _ask(broker)
    assert len(out["sent"]) == thread_recent.MAX_SENT
    assert all(len(s["text"]) == thread_recent.PREVIEW_CHARS for s in out["sent"])


def test_the_inbox_id_is_read_once(tmp_path: Path) -> None:
    broker, box = _seat(tmp_path)
    _ask(broker)
    _ask(broker)
    assert len([u for _m, u in box.calls if "/mailFolders/inbox?" in u]) == 1


def _drafting_rows(broker, refs: list[tuple[str, str, str]]) -> str:
    ledger = broker.drafting.ledger
    ledger.ensure_schema()
    conn = ledger._connect()
    now = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.000Z")
    try:
        for ref, state, klass in refs:
            conn.execute(
                "INSERT INTO drafting_tasks (id, created_at, updated_at, state, matter_id, matter_number, "
                "file_to_matter_id, document_class, requester, request_ref, envelope_digest, delivery_json) "
                "VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
                (
                    f"J{ref}{state}",
                    now,
                    now,
                    state,
                    rb.MATTER,
                    "900417",
                    rb.MATTER,
                    klass,
                    rb.ADMIN,
                    ref,
                    "d",
                    json.dumps({"files": [{"name": f"Rogs {state} {ref}.docx"}]}),
                ),
            )
        conn.commit()
    finally:
        conn.close()
    return now


def test_drafting_files_delivered_for_a_request_in_the_thread(tmp_path: Path) -> None:
    broker, box = _seat(tmp_path, drafting=True)
    now = _drafting_rows(
        broker,
        [
            (rb.IMID, "delivered", "special_interrogatories"),
            ("<other@x>", "delivered", "special_interrogatories"),
            (rb.IMID, "running", "requests_for_admission"),
        ],
    )
    out = _ask(broker)
    assert out["filed"] == [
        {
            "at": now,
            "document": "special_interrogatories",
            "matter": "900417",
            "files": [f"Rogs delivered {rb.IMID}.docx"],
        }
    ]
    refs_read = [urllib.parse.unquote(u) for _m, u in box.calls if "/messages?" in u and "/mailFolders/" not in u]
    assert refs_read and "conversationId eq 'CONV-1'" in refs_read[0]


def test_the_request_read_names_the_conversation_only_and_keeps_the_window_here(tmp_path: Path) -> None:
    """FALSIFIER: the read joined a receivedDateTime clause and an $orderby to
    the conversation filter, which Graph can refuse on a whole-mailbox read,
    and then no delivery reached the turn. The read names the conversation
    only. A request received before the window whose task was delivered inside
    it is listed: the task's own ``updated_at`` keeps the window."""
    broker, box = _seat(tmp_path, drafting=True)
    old = {**box.message, "internetMessageId": "<old@x>", "receivedDateTime": "2020-01-01T00:00:00Z"}
    box.received = [old, box.message]
    _drafting_rows(broker, [(rb.IMID, "delivered", "special_interrogatories"), ("<old@x>", "delivered", "x")])
    out = _ask(broker)
    refs_read = [urllib.parse.unquote(u) for _m, u in box.calls if "/messages?" in u and "/mailFolders/" not in u]
    assert refs_read and "receivedDateTime ge" not in refs_read[0] and "$orderby" not in refs_read[0]
    assert sorted(f["document"] for f in out["filed"]) == ["special_interrogatories", "x"]


def test_a_request_received_before_the_window_still_yields_its_ref(monkeypatch: pytest.MonkeyPatch) -> None:
    """FALSIFIER (review repro, invented ids): a request received 11-17 whose
    chronology was delivered 11-20 dropped out of a 12-03 follow-up's window
    (11-19), so the follow-up saw no delivery."""

    class _Ops:
        def _mail_path(self, *parts: str) -> str:
            return "/me/" + "/".join(parts)

    mine = {"from": {"emailAddress": {"address": rb.ADMIN}}, "conversationId": "C1"}
    rows = [
        {**mine, "internetMessageId": "<req@x>", "receivedDateTime": "2026-11-17T15:00:00Z"},
        {**mine, "internetMessageId": "<new@x>", "receivedDateTime": "2026-12-03T15:00:00Z"},
        {**mine, "internetMessageId": "<else@x>", "conversationId": "C2", "receivedDateTime": "2026-12-03T16:00:00Z"},
    ]
    monkeypatch.setattr(thread_recent.msgraph_lookup, "_read", lambda _ops, _path: {"value": rows})
    assert thread_recent._request_refs(_Ops(), "C1", rb.ADMIN) == ["<new@x>", "<req@x>"]


def test_a_delivery_before_the_window_is_not_listed(tmp_path: Path) -> None:
    """The window is the task's: a delivery older than it stays out."""
    broker, _box = _seat(tmp_path, drafting=True)
    _drafting_rows(broker, [(rb.IMID, "delivered", "special_interrogatories")])
    conn = sqlite3.connect(broker.audit_db_path)
    try:
        conn.execute("UPDATE drafting_tasks SET updated_at = '2020-01-01T00:00:00.000Z'")
        conn.commit()
    finally:
        conn.close()
    assert _ask(broker)["filed"] == []


def test_a_failed_sent_read_keeps_the_filed_section(tmp_path: Path) -> None:
    broker, box = _seat(tmp_path, drafting=True)
    _drafting_rows(broker, [(rb.IMID, "delivered", "special_interrogatories")])
    box.sent_status = 503
    out = _ask(broker)
    assert out["accepted"] is True and out["sent"] is None and out["sent_error"]
    assert out["filed"] and out["filed"][0]["matter"] == "900417"


def _litigation_row(broker, ref: str, state: str, scope: dict, report: str | None = None) -> str:
    ledger = LitigationLedger(broker.audit_db_path, broker.audit_db_path + ".queue")
    ledger.ensure_schema()
    conn = ledger._connect()
    now = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.000Z")
    try:
        conn.execute(
            "INSERT INTO litigation_tasks (id, created_at, updated_at, state, trigger, requester, request_ref, "
            "scope_key, scope_json, file_to_matter_id, envelope_digest, delivery_json, report) "
            "VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (
                f"L{state}{report}",
                now,
                now,
                state,
                "request",
                rb.ADMIN,
                ref,
                f"k{state}{report}",
                json.dumps(scope),
                rb.MATTER,
                "d",
                json.dumps({"files": [{"name": "Litigation Status 2026-12-03.xlsx"}]}),
                report,
            ),
        )
        conn.commit()
    finally:
        conn.close()
    return now


def test_a_litigation_list_delivered_in_the_thread_reaches_the_turn_with_whose_cases(tmp_path: Path) -> None:
    """FALSIFIER (A&P 2026-12-03, invented names): a staff member's follow-up
    to the litigation status list filed in her thread was answered with a
    question asking whose cases she wanted. ``filed`` read the drafting kind
    alone, so the turn never saw the list, nor whose cases it held."""
    broker, _box = _seat(tmp_path)
    now = _litigation_row(broker, rb.IMID, "delivered", {"people": {"names": ["Dana Example"], "requester": None}})
    _litigation_row(broker, rb.IMID, "failed", {"all": True})
    _litigation_row(broker, "<other@x>", "delivered", {"all": True}, report="deadlines")
    out = _ask(broker)
    assert out["filed"] == [
        {
            "at": now,
            "document": "litigation status list",
            "matter": "",
            "files": ["Litigation Status 2026-12-03.xlsx"],
            "scope": "cases of Dana Example",
        }
    ]


@pytest.mark.parametrize(
    ("scope", "words"),
    [
        ({"all": True}, "every open litigated matter"),
        (
            {"people": {"names": ["Dana Example", "Sam Example"], "requester": None}},
            "cases of Dana Example, Sam Example",
        ),
        ({"people": {"names": [], "requester": "dana@firm.example"}}, "cases of dana@firm.example"),
        ({"assisting": {"names": ["Dana Example"]}}, "files Dana Example assist on"),
        ({"matters": {"numbers": ["900417"]}}, "matters 900417"),
        ({"attorney_staff_ids": ["x"]}, "the attorneys and paralegals the request named"),
        ({"something": "else"}, ""),
    ],
)
def test_a_list_tasks_scope_reads_as_whose_cases(scope: dict, words: str) -> None:
    assert thread_recent.scope_words(json.dumps(scope)) == words
    assert thread_recent.scope_words("not json") == ""


def test_a_requesters_own_cases_name_the_requester(tmp_path: Path) -> None:
    """FALSIFIER: the line read "cases of the requester's own", which a
    different sender in the thread reads as their own cases. It names the
    requester: the scope's address, else the task's requester."""
    assert "requester" not in thread_recent.scope_words(json.dumps({"people": {"requester": True}}))
    assert thread_recent.scope_words(json.dumps({"people": {"requester": True}}), "sam@firm.example") == (
        "cases of sam@firm.example"
    )
    broker, _box = _seat(tmp_path)
    _litigation_row(broker, rb.IMID, "delivered", {"people": {"names": ["Dana Example"], "requester": True}})
    assert _ask(broker)["filed"][0]["scope"] == f"cases of Dana Example, {rb.ADMIN}"


def _records_row(db: str, ref: str, matter: str, delivery: dict) -> None:
    """A row of the records task deleted on 2026-12-25; a seat that ran it keeps the table as history."""
    conn = sqlite3.connect(db)
    try:
        conn.execute(
            "CREATE TABLE IF NOT EXISTS records_tasks (task_id TEXT PRIMARY KEY, request_ref TEXT, message_ref TEXT, "
            "matter_id TEXT, requester TEXT, state TEXT, created_at TEXT, updated_at TEXT, delivery_json TEXT)"
        )
        now = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.000Z")
        conn.execute(
            "INSERT INTO records_tasks (task_id, request_ref, message_ref, matter_id, requester, state, created_at, "
            "updated_at, delivery_json) VALUES (?,?,?,?,?,?,?,?,?)",
            ("R1", ref, "g", matter, rb.ADMIN, "delivered", now, now, json.dumps(delivery)),
        )
        conn.commit()
    finally:
        conn.close()


def test_a_records_delivery_never_names_a_uuid_as_the_matter(tmp_path: Path) -> None:
    """FALSIFIER: a records task holding the matter's Smokeball uuid put the
    uuid on the line as "matter <uuid>", a name the firm never uses."""
    broker, _box = _seat(tmp_path)
    _records_row(broker.audit_db_path, rb.IMID, "3f2a1b4c-0000-4000-8000-000000000001", {"status": "sent"})
    [row] = _ask(broker)["filed"]
    assert row["document"] == "documents from the matter's file" and row["matter"] == "" and row["files"] == []


def test_the_newest_deliveries_of_a_busy_work_kind_are_kept(tmp_path: Path) -> None:
    """FALSIFIER: each kind read its oldest 20, so a kind of work with more than 20
    deliveries in the window dropped the newest, the one a follow-up is about."""
    broker, _box = _seat(tmp_path, drafting=True)
    _drafting_rows(broker, [(rb.IMID, "delivered", "special_interrogatories")])
    conn = sqlite3.connect(broker.audit_db_path)
    try:
        conn.execute("UPDATE drafting_tasks SET updated_at = '2026-01-01T00:00:00.000Z'")
        for n in range(25):
            conn.execute(
                "INSERT INTO drafting_tasks (id, created_at, updated_at, state, matter_id, matter_number, "
                "file_to_matter_id, document_class, requester, request_ref, envelope_digest, delivery_json) "
                "VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
                (
                    f"N{n}",
                    "x",
                    f"2099-01-01T00:{n:02d}:00.000Z",
                    "delivered",
                    rb.MATTER,
                    "900417",
                    rb.MATTER,
                    f"brief_{n}",
                    rb.ADMIN,
                    rb.IMID,
                    "d",
                    json.dumps({"files": [{"name": f"v{n}.docx"}]}),
                ),
            )
        conn.commit()
    finally:
        conn.close()
    filed = thread_recent.delivered_for_refs(broker.audit_db_path, [rb.IMID], "2000-01-01T00:00:00Z")
    assert len(filed) == thread_recent.MAX_FILED and filed[-1]["files"] == ["v24.docx"]


def test_one_work_kinds_failed_read_never_costs_the_others(tmp_path: Path) -> None:
    """FALSIFIER: one kind's table lacking a column the read names (an older
    seat's litigation_tasks) raised, and every kind's deliveries were lost."""
    broker, _box = _seat(tmp_path, drafting=True)
    _drafting_rows(broker, [(rb.IMID, "delivered", "special_interrogatories")])
    conn = sqlite3.connect(broker.audit_db_path)
    try:
        conn.execute(
            "CREATE TABLE litigation_tasks (id TEXT, updated_at TEXT, state TEXT, request_ref TEXT, "
            "delivery_json TEXT, scope_json TEXT)"
        )
        conn.commit()
    finally:
        conn.close()
    filed = thread_recent.delivered_for_refs(broker.audit_db_path, [rb.IMID], "2000-01-01T00:00:00Z")
    assert [f["matter"] for f in filed] == ["900417"]


def test_every_delivering_work_kind_is_read_and_a_missing_table_is_skipped(tmp_path: Path) -> None:
    broker, _box = _seat(tmp_path, drafting=True)
    _drafting_rows(broker, [(rb.IMID, "delivered", "special_interrogatories")])
    _litigation_row(broker, rb.IMID, "delivered", {"all": True}, report="deadlines")
    out = _ask(broker)
    assert [f["document"] for f in out["filed"]] == ["special_interrogatories", "deadlines report"]
    assert "scope" not in out["filed"][0] and out["filed"][1]["scope"] == "every open litigated matter"
    # Each kind's own table: one the seat never made reads as no tasks.
    assert {t for t, _l, _s in thread_recent._DELIVERING} >= {"demand_tasks", "medchron_tasks", "records_tasks"}


def test_a_failed_filed_read_keeps_the_sent_section(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    broker, box = _seat(tmp_path, drafting=True)
    box.sent = [_msg("N", 1, NOTE)]

    def broken(*_a: object) -> list:
        raise sqlite3.OperationalError("database disk image is malformed")

    monkeypatch.setattr(thread_recent, "delivered_for_refs", broken)
    out = _ask(broker)
    assert out["filed"] is None and out["filed_error"]
    assert [s["text"] for s in out["sent"]] == [NOTE]


def test_an_email_not_in_the_inbox_is_refused(tmp_path: Path) -> None:
    broker, box = _seat(tmp_path)
    box.present = False
    assert _ask(broker)["accepted"] is False


def test_thread_recent_is_the_gateways_only(tmp_path: Path) -> None:
    broker, _box = _seat(tmp_path)
    with pytest.raises(PermissionError):
        _ask(broker, pid=rb.GATEWAY_PID + 1)


@pytest.mark.parametrize(
    ("outcome", "row_for", "said"), [("sent", "ours", True), ("failed", "ours", False), ("sent", "other", False)]
)
def test_our_own_words_are_given_whole_only_for_a_send_on_record(tmp_path: Path, outcome, row_for, said) -> None:
    """A message in Sent that the broker's own record does not say it sent may be anyone's with the mailbox."""
    broker, box = _seat(tmp_path)
    words = "Filed.\n" + "x" * 600 + "\nSpecials come to $41,515.00."
    box.sent = [
        _msg("OURS", 1, "Filed.", internetMessageId="<ours@x>", uniqueBody={"contentType": "text", "content": words})
    ]
    meta = {"vendor_message_id": f"<{row_for}@x>", "outcome": outcome}
    row = {"action_type": "CONFIRM_SEND_DISPATCHED", "actor": "operator", "metadata": json.dumps(meta)}
    broker.ledger.append(row)
    assert _ask(broker)["sent"][0]["said"] == (words if said else "")


def test_with_no_audit_rows_to_read_the_messages_are_still_shown(tmp_path: Path) -> None:
    broker, box = _seat(tmp_path)
    box.sent = [_msg("OURS", 1, NOTE, internetMessageId="<ours@x>", uniqueBody={"content": NOTE})]
    broker.audit_db_path = str(tmp_path / "gone" / "audit.db")
    sent = _ask(broker)["sent"]
    assert [(s["text"], s["said"]) for s in sent] == [(NOTE, "")]
