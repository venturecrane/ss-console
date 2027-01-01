"""What this mailbox already said in a thread, for the turn about to answer in it.

WHY (A&P, 2026-11-23). An attorney asked for a set of special interrogatories to
be cut to "120125" (120 to 125). SMD did the trim, and SMD's note told him in
the thread that each set was cut to 120. His next email, "120-125", opened a
turn that could not see that note, and its reply said nothing had been changed
and asked him to choose again: it contradicted a delivery already in his
thread. The turn reads only the email it answers; what the Operator itself sent
in the thread (its in-turn replies, SMD notes, task deliveries, SMD's hand
replies) and what was filed for it were invisible to it.

``thread_recent`` (gateway only) answers, for the turn's own email:

* ``sent``: the newest :data:`MAX_SENT` messages this mailbox sent in that
  conversation within :data:`WINDOW_DAYS` TO the email's sender (To or Cc; a
  forward or a reply to someone else is not something said to them), oldest
  first, each its sent time, its recipients, the start of its OWN text (Graph's
  ``bodyPreview`` cut at the first quoted-history marker, then to
  :data:`PREVIEW_CHARS`) and the names of its attachments; and ``said``, its whole own text by line, given only
  when the send's own audit row says it went (``""`` otherwise: anyone with the mailbox can put a message in Sent).
  Code alone reads it (the overlay's ``firm_captions``); the block shown to the model never holds it;
* ``filed``: the tasks delivered for a request email in that conversation
  the email's sender wrote or was on (To or Cc; no other person's request)
  within the window, in every kind of work whose task ends in a deliverable (a draft,
  a demand, a chronology, the litigation status list, a matter's records), each its time, what it is, its matter number, whose
  cases or which matters when the kind of work is a list, and its file names
  (:func:`delivered_for_refs`, read from the kind tables in the audit db), and
  what the firm's workspace saved for the thread's requests, the same way
  (``delivered_record.saved_in_thread``, left out until 2026-12-31).

WHY EVERY KIND OF WORK (2026-12-03). A firm staff member asked for the litigation
status list in a thread; it was filed and sent there. Her next email in that
thread was about that list, and the reply asked her whose cases she wanted:
the turn had no record of the list, because ``filed`` read the drafting kind
alone. A follow-up in the thread of a delivered task is about THAT task, and
the turn can read it so only when it sees the task, whatever its kind of work.

Each section is read on its own: a failed read drops that section (``null``,
with its ``*_error``), never the other. The gateway calls this under a short
client timeout, so it costs at most four Graph reads (the Inbox id is cached,
attachment names ride the sent query as ``$expand``).

The overlay renders them as the turn's context (``shared/thread_recent.py``).
File names and times only, never a file's content. The email must be a received
message in this mailbox's Inbox (``msgraph_lookup.received_by_graph_id``), so
the gateway reads only a thread a firm email opened.

``thread_answered`` (gateway only, 2026-12-28) answers, behind the same fence and
the same sender check, ``text``: the whole own text, line breaks kept and quoted
history off, of the ONE message of ours that email answers. That is the message
its ``In-Reply-To`` names when this mailbox sent it, else the newest one sent in
the conversation before it. ``shared/reply_reader.py`` reads a reply against it.
``dispatch_ref`` is that send's nonce, from its audit row, only when ``In-Reply-To`` names it.
"""

from __future__ import annotations

import json
import logging
import re
import sqlite3
import urllib.parse
from datetime import datetime, timedelta, timezone
from typing import Any

from . import delivered_record, msgraph_lookup
from .broker_context import BrokerContext
from .mail_text import html_to_text
from .mailbox_keeper_classify import strip_quoted
from .msgraph_ops import SENT_ITEMS_FOLDER, MsGraphRefused
from .recipient_policy import normalize_address

logger = logging.getLogger(__name__)

VERBS: tuple[str, ...] = ("thread_recent", "thread_answered")
MAX_SENT = 5
PREVIEW_CHARS = 240
#: The most of an answered message's text ``thread_answered`` gives, cut from the end.
ANSWERED_CHARS = 20_000
_SENT_AS = (
    "SELECT json_extract(metadata, '$.dispatch_ref') FROM audit_log WHERE action_type = 'CONFIRM_SEND_DISPATCHED'"
    " AND json_extract(metadata, '$.vendor_message_id') = ? AND json_extract(metadata, '$.outcome') = 'sent' LIMIT 1"
)
_ALL_SENT_AS = (
    "SELECT json_extract(metadata, '$.vendor_message_id') FROM audit_log WHERE action_type = 'CONFIRM_SEND_DISPATCHED'"
    " AND json_extract(metadata, '$.outcome') = 'sent'"
    " AND json_extract(metadata, '$.vendor_message_id') IN (SELECT value FROM json_each(?))"
)
WINDOW_DAYS = 14
MAX_ATTACHMENTS = 10
MAX_REFS = 50
_GRAPH_ID = re.compile(r"^[A-Za-z0-9=_-]{16,512}$")
#: Where a message's own words end and the quoted email below them begins.
#: "On <date> <name> wrote:" is matched case-sensitively, so a sentence of the
#: message's own ("the rogs on matter 900417 ...") never cuts it.
_QUOTED_HISTORY_RE = re.compile(
    r"(?:(?i:\bfrom:\s|\bsent:\s|-{2,}\s*original message)|\bOn\s[^\n]{0,200}?\bwrote:|(?:^|\s)>)"
)


def _refusal(reason: str) -> dict[str, Any]:
    return {"ok": True, "accepted": False, "reason": reason}


def own_words(preview: str) -> str:
    """A message preview cut at its first quoted-history marker, one line."""
    text = str(preview or "")
    cut = _QUOTED_HISTORY_RE.search(text)
    if cut:
        text = text[: cut.start()]
    return " ".join(text.split())[:PREVIEW_CHARS]


def _addresses(m: dict[str, Any]) -> list[str]:
    out: list[str] = []
    for key in ("toRecipients", "ccRecipients"):
        rows = m.get(key)
        for r in rows if isinstance(rows, list) else []:
            address = normalize_address(r) if isinstance(r, dict) else ""
            if address and address not in out:
                out.append(address)
    return out


def _confirmed(broker: BrokerContext, message_ids: list[str]) -> set[str]:
    """Those of ``message_ids`` whose own audit row says the broker sent them; none when the rows cannot be read."""
    wanted = [i for i in message_ids if i]
    if not broker.audit_db_path or not wanted:
        return set()
    try:
        conn = sqlite3.connect(f"file:{broker.audit_db_path}?mode=ro", uri=True, timeout=1)
        try:
            return {str(r[0]) for r in conn.execute(_ALL_SENT_AS, (json.dumps(wanted),))}
        finally:
            conn.close()
    except sqlite3.Error as exc:
        logger.warning("thread_recent: the sends' audit rows were not read (%s)", type(exc).__name__)
        return set()


def _sent(broker: BrokerContext, ops: Any, conversation_id: str, since: str, sender: str) -> list[dict[str, Any]]:
    path = (
        ops._mail_path("mailFolders", SENT_ITEMS_FOLDER, "messages")
        + "?$select=id,internetMessageId,sentDateTime,conversationId,bodyPreview,toRecipients,ccRecipients,uniqueBody"
        + f"&$expand=attachments($select=name)&$top=25&$orderby="
        + urllib.parse.quote("sentDateTime desc", safe="")
        + "&$filter="
        + urllib.parse.quote(
            f"sentDateTime ge {since} and conversationId eq '{msgraph_lookup._quoted(conversation_id)}'", safe=""
        )
    )
    value = msgraph_lookup._read(ops, path).get("value")
    rows = [
        m
        for m in (value if isinstance(value, list) else [])
        if isinstance(m, dict) and str(m.get("conversationId") or "") == conversation_id and sender in _addresses(m)
    ]
    rows.sort(key=lambda m: str(m.get("sentDateTime") or ""), reverse=True)
    rows = rows[:MAX_SENT]
    went = _confirmed(broker, [str(m.get("internetMessageId") or "") for m in rows])
    out: list[dict[str, Any]] = []
    for m in rows:
        att = m.get("attachments")
        files = [
            str(a.get("name"))[:200]
            for a in (att if isinstance(att, list) else [])[:MAX_ATTACHMENTS]
            if isinstance(a, dict) and a.get("name")
        ]
        out.append(
            {
                "at": str(m.get("sentDateTime") or ""),
                "to": _addresses(m),
                "text": own_words(str(m.get("bodyPreview") or "")),
                "files": files,
                "said": _own_text(m) if str(m.get("internetMessageId") or "") in went else "",
            }
        )
    return list(reversed(out))


def _request_refs(ops: Any, conversation_id: str, sender: str) -> list[str]:
    """The internet message ids of the emails this mailbox received in the
    conversation that ``sender`` wrote or was on (To or Cc), newest first. No date bound: a request received before the
    window whose task was delivered inside it still counts, and each task's own
    ``updated_at`` keeps the window. The filter names the conversation only,
    with no $orderby (a date clause or an order beside a conversation filter
    on the whole mailbox risks Graph's InefficientFilter refusal), so the order
    is kept here."""
    path = (
        ops._mail_path("messages")
        + f"?$select=internetMessageId,conversationId,receivedDateTime,from,toRecipients,ccRecipients&$top={MAX_REFS}&$filter="
        + urllib.parse.quote(f"conversationId eq '{msgraph_lookup._quoted(conversation_id)}'", safe="")
    )
    value = msgraph_lookup._read(ops, path).get("value")
    rows = [
        m
        for m in (value if isinstance(value, list) else [])
        if isinstance(m, dict)
        and str(m.get("conversationId") or "") == conversation_id
        and str(m.get("internetMessageId") or "")
        and sender
        and sender in (normalize_address(m.get("from") or {}), *_addresses(m))
    ]
    rows.sort(key=lambda m: str(m.get("receivedDateTime") or ""), reverse=True)
    return [str(m["internetMessageId"]) for m in rows]


#: Each kind of work whose task ends in a deliverable the firm gets in the request's
#: thread: its table, what the deliverable is called ("": the row's
#: ``document_class``), and its read, written out per kind of work (no SQL is
#: composed): the time, the files, the class, the litigation report, the matter
#: and the scope of a list kind of work, each NULL where the kind of work has none.
_DELIVERING: tuple[tuple[str, str, str], ...] = (
    (
        "drafting_tasks",
        "",
        "SELECT updated_at, delivery_json, document_class AS klass, NULL AS report, matter_number AS matter, "
        "NULL AS scope, NULL AS requester FROM drafting_tasks "
        "WHERE state='delivered' AND updated_at >= ? AND request_ref IN (SELECT value FROM json_each(?)) "
        "ORDER BY updated_at DESC LIMIT 20",
    ),
    (
        "demand_tasks",
        "demand",
        "SELECT updated_at, delivery_json, NULL AS klass, NULL AS report, matter_number AS matter, "
        "NULL AS scope, NULL AS requester FROM demand_tasks "
        "WHERE state='delivered' AND updated_at >= ? AND request_ref IN (SELECT value FROM json_each(?)) "
        "ORDER BY updated_at DESC LIMIT 20",
    ),
    (
        "medchron_tasks",
        "medical chronology",
        "SELECT updated_at, delivery_json, NULL AS klass, NULL AS report, matter_number AS matter, "
        "NULL AS scope, NULL AS requester FROM medchron_tasks "
        # Not the page debit of a chronology the workspace delivered (handed_chron.debit): its delivery is listed itself.
        "WHERE state='delivered' "
        "AND CASE WHEN json_valid(delivery_json) THEN json_extract(delivery_json, '$.handover') END IS NULL AND updated_at >= ? AND request_ref IN (SELECT value FROM json_each(?)) "
        "ORDER BY updated_at DESC LIMIT 20",
    ),
    (
        "litigation_tasks",
        "litigation status list",
        "SELECT updated_at, delivery_json, NULL AS klass, report, NULL AS matter, scope_json AS scope, requester "
        "FROM litigation_tasks "
        "WHERE state='delivered' AND updated_at >= ? AND request_ref IN (SELECT value FROM json_each(?)) "
        "ORDER BY updated_at DESC LIMIT 20",
    ),
    # History: no records task is written since 2026-12-25; what one sent in a thread stays readable there.
    (
        "records_tasks",
        "documents from the matter's file",
        "SELECT updated_at, delivery_json, NULL AS klass, NULL AS report, matter_id AS matter, "
        "NULL AS scope, NULL AS requester FROM records_tasks "
        "WHERE state='delivered' AND updated_at >= ? AND request_ref IN (SELECT value FROM json_each(?)) "
        "ORDER BY updated_at DESC LIMIT 20",
    ),
)
#: What a kind of work's deliverable is called, by kind.
_LABELS = {table.removesuffix("_tasks"): label for table, label, _sql in _DELIVERING}
MAX_FILED = 20


def _names(raw: Any) -> list[str]:
    if not isinstance(raw, list):
        return []
    return [" ".join(n.split()) for n in raw if isinstance(n, str) and n.strip()]


def scope_words(raw: str | None, requester: str = "") -> str:
    """A list task's scope as words: whose cases, or which matters. ``""`` for
    a scope this does not know (the line then names no one). A scope that
    includes the requester's own cases names the requester (the scope's own
    address, else the task's ``requester``): "the requester's own" read by a
    different sender in the thread is read as theirs."""
    try:
        scope = json.loads(raw or "")
    except ValueError:
        return ""
    if not isinstance(scope, dict):
        return ""
    if scope.get("all") is True:
        return "every open litigated matter"
    people = scope.get("people")
    if isinstance(people, dict):
        who = _names(people.get("names"))
        own = people.get("requester")
        own = own if isinstance(own, str) and own.strip() else requester
        if people.get("requester") and own.strip():
            who.append(" ".join(own.split()))
        return ("cases of " + ", ".join(who)) if who else ""
    assisting = scope.get("assisting")
    if isinstance(assisting, dict) and _names(assisting.get("names")):
        return "files " + ", ".join(_names(assisting.get("names"))) + " assist on"
    matters = scope.get("matters")
    if isinstance(matters, dict) and _names(matters.get("numbers")):
        return "matters " + ", ".join(_names(matters.get("numbers")))
    if any(scope.get(k) for k in ("attorney_staff_ids", "paralegal_staff_ids")):
        return "the attorneys and paralegals the request named"
    return ""


def _one(label: str, row: sqlite3.Row) -> dict[str, Any]:
    try:
        files = (json.loads(row["delivery_json"] or "{}") or {}).get("files") or []
    except (ValueError, AttributeError):
        files = []
    matter = str(row["matter"] or "")
    out: dict[str, Any] = {
        "at": str(row["updated_at"] or ""),
        "document": delivered_record.called(label, row["klass"], row["report"]),
        # A records task may hold the matter's Smokeball uuid, which is no name
        # the firm knows the matter by: the line then names no matter.
        "matter": "" if _UUID.fullmatch(matter) else matter,
        "files": delivered_record.names_of(files),
    }
    if row["scope"] is not None:
        out["scope"] = scope_words(row["scope"], str(row["requester"] or ""))
    return out


_UUID = re.compile(r"[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}")


def _work_kind(
    conn: sqlite3.Connection, table: str, label: str, sql: str, args: tuple[str, str]
) -> list[dict[str, Any]]:
    """One kind's newest deliveries, or none when its read fails (an older
    table without a column this read names): one kind of work never costs the rest."""
    try:
        return [_one(label, row) for row in conn.execute(sql, args).fetchall()]
    except sqlite3.Error as exc:
        logger.warning("thread_recent: %s not read (%s)", table, type(exc).__name__)
        return []


def delivered_for_refs(db_path: str, refs: list[str], since: str) -> list[dict[str, Any]]:
    """Tasks in any delivering kind of work delivered at or after ``since`` for any of
    these request emails (internet message ids), and what the workspace saved
    for them, oldest first, the newest
    :data:`MAX_FILED`. A kind of work whose table this seat never made, or whose read
    fails, is skipped."""
    wanted = json.dumps([r for r in refs if isinstance(r, str) and r][:MAX_REFS])
    conn = sqlite3.connect(f"file:{db_path}?mode=ro", uri=True)
    conn.row_factory = sqlite3.Row
    try:
        tables = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        out = [
            f
            for table, label, sql in _DELIVERING
            if table in tables
            for f in _work_kind(conn, table, label, sql, (since, wanted))
        ]
        if "handed_deliveries" in tables:
            out += delivered_record.saved_in_thread(conn, wanted, since, _LABELS)
    finally:
        conn.close()
    out.sort(key=lambda f: f["at"])
    return out[-MAX_FILED:]


def _filed(broker: BrokerContext, ops: Any, conversation_id: str, since: str, sender: str) -> list[dict[str, Any]]:
    if not broker.audit_db_path:
        return []
    refs = _request_refs(ops, conversation_id, sender)
    return delivered_for_refs(str(broker.audit_db_path), refs, since) if refs else []


def _section(name: str, read: Any) -> tuple[Any, dict[str, str]]:
    """One section's answer, or ``(None, {"<name>_error": kind})``: one failed
    read never costs the other section."""
    try:
        return read(), {}
    except Exception as exc:  # noqa: BLE001 - a section that cannot be read is left out, by name
        logger.warning("thread_recent: %s not read (%s)", name, type(exc).__name__)
        return None, {f"{name}_error": type(exc).__name__}


def _turns_email(broker: BrokerContext, request: dict[str, Any]) -> tuple[Any, dict[str, str]] | dict[str, Any]:
    """The mailbox and the received email a call names (``graph_message_id``), or the refusal."""
    ops = broker.msgraph
    if ops is None:
        return _refusal("this seat has no Graph mailbox")
    gid = str(request.get("graph_message_id") or "").strip()
    if not _GRAPH_ID.match(gid):
        return _refusal("graph_message_id must be the turn's email's Graph id")
    try:
        found = msgraph_lookup.received_by_graph_id(ops, gid)
    except MsGraphRefused as exc:
        return _refusal(str(exc))
    if found is None or not found.get("conversation_id"):
        return _refusal("that email is not in this seat's Inbox as a received message")
    return ops, found


def _in_reply_to(ops: Any, graph_message_id: str) -> str:
    """The message id the email's own ``In-Reply-To`` header names, or ``""``."""
    m = msgraph_lookup._read(ops, ops._mail_path("messages", graph_message_id) + "?$select=id,internetMessageHeaders")
    headers = m.get("internetMessageHeaders")
    for h in headers if isinstance(headers, list) else []:
        if isinstance(h, dict) and str(h.get("name") or "").lower() == "in-reply-to":
            ids = re.findall(r"<[^<>\s]+>", str(h.get("value") or ""))
            return ids[0] if ids else ""
    return ""


def _sent_to(ops: Any, sender: str, query: str) -> list[dict[str, Any]]:
    """What this mailbox sent to ``sender`` that ``query`` finds, with its text."""
    path = (
        ops._mail_path("mailFolders", SENT_ITEMS_FOLDER, "messages")
        + "?$select=id,internetMessageId,sentDateTime,conversationId,toRecipients,ccRecipients,body,uniqueBody"
        + f"&$top={MAX_SENT}"
        + query
    )
    value = msgraph_lookup._read(ops, path).get("value")
    return [m for m in (value if isinstance(value, list) else []) if isinstance(m, dict) and sender in _addresses(m)]


def _answered(ops: Any, found: dict[str, str], sender: str) -> dict[str, Any] | None:
    """The message of ours that the email answers."""
    named = _in_reply_to(ops, found["graph_message_id"])
    if named:
        query = "&$filter=" + urllib.parse.quote(f"internetMessageId eq '{msgraph_lookup._quoted(named)}'", safe="")
        for m in _sent_to(ops, sender, query):
            if str(m.get("internetMessageId") or "") == named:
                return {**m, "named": True}
    if not found.get("received_at"):
        return None
    before, conversation = found["received_at"], found["conversation_id"]
    asked = f"sentDateTime le {before} and conversationId eq '{msgraph_lookup._quoted(conversation)}'"
    query = "&$orderby=" + urllib.parse.quote("sentDateTime desc", safe="")
    query += "&$filter=" + urllib.parse.quote(asked, safe="")
    sent = [
        m
        for m in _sent_to(ops, sender, query)
        if m.get("conversationId") == conversation and "" < str(m.get("sentDateTime") or "") <= before
    ]
    return max(sent, key=lambda m: str(m["sentDateTime"]), default=None)


def _own_text(m: dict[str, Any]) -> str:
    """A message's own text by line: Graph's ``uniqueBody``, else its body above the quoted history."""

    def text(body: Any) -> str:
        content = str(body.get("content") or "") if isinstance(body, dict) else ""
        html = content and str(body.get("contentType") or "").lower() == "html"
        return (html_to_text(content) if html else content).strip()

    return (text(m.get("uniqueBody")) or strip_quoted(text(m.get("body"))))[:ANSWERED_CHARS]


def _dispatch_ref(broker: BrokerContext, message_id: str) -> str:
    """The nonce on the audit row of the send that went out as ``message_id``; ``""`` when no row says."""
    if not broker.audit_db_path:
        return ""
    try:
        conn = sqlite3.connect(f"file:{broker.audit_db_path}?mode=ro", uri=True, timeout=5)
        try:
            row = conn.execute(_SENT_AS, (message_id,)).fetchone()
        finally:
            conn.close()
    except sqlite3.Error as exc:
        logger.warning("thread_answered: the send's audit row was not read (%s)", type(exc).__name__)
        return ""
    return str(row[0] or "") if row else ""


def answered_verb(
    broker: BrokerContext, _action: str, request: dict[str, Any], _pid: int, _uid: int | None
) -> dict[str, Any]:
    """The text of the message of ours that one received email answers; ``""`` when it answers none."""
    email = _turns_email(broker, request)
    if isinstance(email, dict):
        return email
    ops, found = email
    m = _answered(ops, found, normalize_address(found.get("sender") or ""))
    ref = _dispatch_ref(broker, str(m["internetMessageId"])) if m and m.get("named") else ""
    return {"ok": True, "accepted": True, "text": _own_text(m) if m else "", "dispatch_ref": ref}


def recent(broker: BrokerContext, request: dict[str, Any], *, now: datetime | None = None) -> dict[str, Any]:
    """The verb's answer for one received email (``graph_message_id``)."""
    email = _turns_email(broker, request)
    if isinstance(email, dict):
        return email
    ops, found = email
    conversation_id = str(found["conversation_id"])
    sender = normalize_address(found.get("sender") or "")
    moment = now or datetime.now(timezone.utc)
    since = (moment - timedelta(days=WINDOW_DAYS)).strftime("%Y-%m-%dT%H:%M:%SZ")
    sent, sent_err = _section("sent", lambda: _sent(broker, ops, conversation_id, since, sender))
    filed, filed_err = _section("filed", lambda: _filed(broker, ops, conversation_id, since, sender))
    return {
        "ok": True,
        "accepted": True,
        "received_at": str(found.get("received_at") or ""),
        "sender": sender,
        "sent": sent,
        "filed": filed,
        **sent_err,
        **filed_err,
    }


def recent_verb(
    broker: BrokerContext, _action: str, request: dict[str, Any], _pid: int, _uid: int | None
) -> dict[str, Any]:
    return recent(broker, request)


__all__ = [
    "ANSWERED_CHARS",
    "MAX_SENT",
    "PREVIEW_CHARS",
    "VERBS",
    "WINDOW_DAYS",
    "answered_verb",
    "delivered_for_refs",
    "own_words",
    "recent",
    "recent_verb",
    "scope_words",
]
