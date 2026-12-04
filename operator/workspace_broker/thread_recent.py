"""What this mailbox already said in a thread, for the turn about to answer in it.

WHY (A&P, 2026-11-23). An attorney asked for a set of special interrogatories to
be cut to "120125" (120 to 125). SMD did the trim, and SMD's note told him in
the thread that each set was cut to 120. His next email, "120-125", opened a
turn that could not see that note, and its reply said nothing had been changed
and asked him to choose again: it contradicted a delivery already in his
thread. The turn reads only the email it answers; what the Operator itself sent
in the thread (its in-turn replies, SMD notes, job deliveries, SMD's hand
replies) and what was filed for it were invisible to it.

``thread_recent`` (gateway only) answers, for the turn's own email:

* ``sent``: the newest :data:`MAX_SENT` messages this mailbox sent in that
  conversation within :data:`WINDOW_DAYS` TO the email's sender (To or Cc; a
  forward or a reply to someone else is not something said to them), oldest
  first, each its sent time, its recipients, the start of its OWN text (Graph's
  ``bodyPreview`` cut at the first quoted-history marker, then to
  :data:`PREVIEW_CHARS`) and the names of its attachments;
* ``filed``: the jobs delivered for a request email in that conversation
  within the window, in every lane whose job ends in a deliverable (a draft,
  a demand, a chronology, the litigation status list, a case file status, a
  matter's records), each its time, what it is, its matter number, whose
  cases or which matters when the lane is a list, and its file names
  (:func:`delivered_for_refs`, read from the lane tables in the audit db).

WHY EVERY LANE (2026-12-03). A firm staff member asked for the litigation
status list in a thread; it was filed and sent there. Her next email in that
thread was about that list, and the reply asked her whose cases she wanted:
the turn had no record of the list, because ``filed`` read the drafting lane
alone. A follow-up in the thread of a delivered job is about THAT job, and
the turn can read it so only when it sees the job, whatever its lane.

HAND FILINGS COUNT (2026-12-03, ``matter_work``). What SMD filed by hand for a
stopped job is a delivery: ``filed`` lists it too (``by_hand``). A request may
name ``matters`` (digits, at most five): ``on_matters`` is then every record of
work delivered on them (``matter_work.delivered_work``), which the reply's
negation check reads before a reply may say something is not filed.

Each section is read on its own: a failed read drops that section (``null``,
with its ``*_error``), never the other. The gateway calls this under a short
client timeout, so it costs at most four Graph reads (the Inbox id is cached,
attachment names ride the sent query as ``$expand``).

The overlay renders them as the turn's context (``shared/thread_recent.py``).
File names and times only, never a file's content. The email must be a received
message in this mailbox's Inbox (``msgraph_lookup.received_by_graph_id``), so
the gateway reads only a thread a firm email opened.
"""

from __future__ import annotations

import json
import logging
import re
import sqlite3
import urllib.parse
from datetime import datetime, timedelta, timezone
from typing import Any

from . import matter_work, msgraph_lookup
from .broker_context import BrokerContext
from .msgraph_ops import SENT_ITEMS_FOLDER, MsGraphRefused
from .recipient_policy import normalize_address

logger = logging.getLogger(__name__)

VERBS: tuple[str, ...] = ("thread_recent",)
MAX_SENT = 5
PREVIEW_CHARS = 240
WINDOW_DAYS = 14
#: How far back a matter's own record of delivered work is read for a reply
#: that says something about it (``on_matters``).
MATTER_WINDOW_DAYS = 365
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


def _sent(ops: Any, conversation_id: str, since: str, sender: str) -> list[dict[str, Any]]:
    path = (
        ops._mail_path("mailFolders", SENT_ITEMS_FOLDER, "messages")
        + "?$select=id,sentDateTime,conversationId,bodyPreview,toRecipients,ccRecipients"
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
    out: list[dict[str, Any]] = []
    for m in rows[:MAX_SENT]:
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
            }
        )
    return list(reversed(out))


def _request_refs(ops: Any, conversation_id: str) -> list[str]:
    """The internet message ids of the emails this mailbox received in the
    conversation, newest first. No date bound: a request received before the
    window whose job was delivered inside it still counts, and each job's own
    ``updated_at`` keeps the window. The filter names the conversation only,
    with no $orderby (a date clause or an order beside a conversation filter
    on the whole mailbox risks Graph's InefficientFilter refusal), so the order
    is kept here."""
    path = (
        ops._mail_path("messages")
        + f"?$select=internetMessageId,conversationId,receivedDateTime&$top={MAX_REFS}&$filter="
        + urllib.parse.quote(f"conversationId eq '{msgraph_lookup._quoted(conversation_id)}'", safe="")
    )
    value = msgraph_lookup._read(ops, path).get("value")
    rows = [
        m
        for m in (value if isinstance(value, list) else [])
        if isinstance(m, dict)
        and str(m.get("conversationId") or "") == conversation_id
        and str(m.get("internetMessageId") or "")
    ]
    rows.sort(key=lambda m: str(m.get("receivedDateTime") or ""), reverse=True)
    return [str(m["internetMessageId"]) for m in rows]


#: Each lane whose job ends in a deliverable the firm gets in the request's
#: thread: its table, what the deliverable is called ("": the row's
#: ``document_class``), and its read, written out per lane (no SQL is
#: composed): the time, the files, the class, the litigation report, the matter
#: and the scope of a list lane, each NULL where the lane has none.
_DELIVERING: tuple[tuple[str, str, str], ...] = (
    (
        "drafting_jobs",
        "",
        "SELECT updated_at, delivery_json, document_class AS klass, NULL AS report, matter_number AS matter, "
        "NULL AS scope, NULL AS requester FROM drafting_jobs "
        "WHERE state='delivered' AND updated_at >= ? AND request_ref IN (SELECT value FROM json_each(?)) "
        "ORDER BY updated_at DESC LIMIT 20",
    ),
    (
        "demand_jobs",
        "demand",
        "SELECT updated_at, delivery_json, NULL AS klass, NULL AS report, matter_number AS matter, "
        "NULL AS scope, NULL AS requester FROM demand_jobs "
        "WHERE state='delivered' AND updated_at >= ? AND request_ref IN (SELECT value FROM json_each(?)) "
        "ORDER BY updated_at DESC LIMIT 20",
    ),
    (
        "medchron_jobs",
        "medical chronology",
        "SELECT updated_at, delivery_json, NULL AS klass, NULL AS report, matter_number AS matter, "
        "NULL AS scope, NULL AS requester FROM medchron_jobs "
        "WHERE state='delivered' AND updated_at >= ? AND request_ref IN (SELECT value FROM json_each(?)) "
        "ORDER BY updated_at DESC LIMIT 20",
    ),
    (
        "litigation_jobs",
        "litigation status list",
        "SELECT updated_at, delivery_json, NULL AS klass, report, NULL AS matter, scope_json AS scope, requester "
        "FROM litigation_jobs "
        "WHERE state='delivered' AND updated_at >= ? AND request_ref IN (SELECT value FROM json_each(?)) "
        "ORDER BY updated_at DESC LIMIT 20",
    ),
    (
        "casefile_jobs",
        "case file status",
        "SELECT updated_at, delivery_json, NULL AS klass, NULL AS report, NULL AS matter, scope_json AS scope, requester "
        "FROM casefile_jobs "
        "WHERE state='delivered' AND updated_at >= ? AND request_ref IN (SELECT value FROM json_each(?)) "
        "ORDER BY updated_at DESC LIMIT 20",
    ),
    (
        "records_jobs",
        "documents from the matter's file",
        "SELECT updated_at, delivery_json, NULL AS klass, NULL AS report, matter_id AS matter, "
        "NULL AS scope, NULL AS requester FROM records_jobs "
        "WHERE state='delivered' AND updated_at >= ? AND request_ref IN (SELECT value FROM json_each(?)) "
        "ORDER BY updated_at DESC LIMIT 20",
    ),
)
_LITIGATION_REPORTS = {"deadlines": "deadlines report", "reassign": "staff reassignment"}
MAX_FILED = 20


def _names(raw: Any) -> list[str]:
    if not isinstance(raw, list):
        return []
    return [" ".join(n.split()) for n in raw if isinstance(n, str) and n.strip()]


def scope_words(raw: str | None, requester: str = "") -> str:
    """A list job's scope as words: whose cases, or which matters. ``""`` for
    a scope this does not know (the line then names no one). A scope that
    includes the requester's own cases names the requester (the scope's own
    address, else the job's ``requester``): "the requester's own" read by a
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
    what = label or str(row["klass"] or "") or "document"
    if row["report"]:
        what = _LITIGATION_REPORTS.get(str(row["report"]), what)
    matter = str(row["matter"] or "")
    out: dict[str, Any] = {
        "at": str(row["updated_at"] or ""),
        "document": what,
        # A records job may hold the matter's Smokeball uuid, which is no name
        # the firm knows the matter by: the line then names no matter.
        "matter": "" if _UUID.fullmatch(matter) else matter,
        "files": [str(f.get("name") or "")[:200] for f in files if isinstance(f, dict) and f.get("name")],
    }
    if row["scope"] is not None:
        out["scope"] = scope_words(row["scope"], str(row["requester"] or ""))
    return out


_UUID = re.compile(r"[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}")


def _lane(conn: sqlite3.Connection, table: str, label: str, sql: str, args: tuple[str, str]) -> list[dict[str, Any]]:
    """One lane's newest deliveries, or none when its read fails (an older
    table without a column this read names): one lane never costs the rest."""
    try:
        return [_one(label, row) for row in conn.execute(sql, args).fetchall()]
    except sqlite3.Error as exc:
        logger.warning("thread_recent: %s not read (%s)", table, type(exc).__name__)
        return []


def delivered_for_refs(db_path: str, refs: list[str], since: str) -> list[dict[str, Any]]:
    """Jobs in any delivering lane delivered at or after ``since`` for any of
    these request emails (internet message ids), oldest first, the newest
    :data:`MAX_FILED`. A lane whose table this seat never made, or whose read
    fails, is skipped."""
    wanted = json.dumps([r for r in refs if isinstance(r, str) and r][:MAX_REFS])
    conn = sqlite3.connect(f"file:{db_path}?mode=ro", uri=True)
    conn.row_factory = sqlite3.Row
    try:
        tables = matter_work.tables_of(conn)
        out = [
            f
            for table, label, sql in _DELIVERING
            if table in tables
            for f in _lane(conn, table, label, sql, (since, wanted))
        ]
        # What SMD filed by hand for a stopped job in this thread is a
        # delivery too (2026-12-03, ``matter_work``).
        out += matter_work.hand_filed(conn, tables, [], json.loads(wanted), since)
    finally:
        conn.close()
    out.sort(key=lambda f: f["at"])
    return out[-MAX_FILED:]


def _filed(broker: BrokerContext, ops: Any, conversation_id: str, since: str) -> list[dict[str, Any]]:
    if not broker.audit_db_path:
        return []
    refs = _request_refs(ops, conversation_id)
    return delivered_for_refs(str(broker.audit_db_path), refs, since) if refs else []


def _section(name: str, read: Any) -> tuple[Any, dict[str, str]]:
    """One section's answer, or ``(None, {"<name>_error": kind})``: one failed
    read never costs the other section."""
    try:
        return read(), {}
    except Exception as exc:  # noqa: BLE001 - a section that cannot be read is left out, by name
        logger.warning("thread_recent: %s not read (%s)", name, type(exc).__name__)
        return None, {f"{name}_error": type(exc).__name__}


def recent(broker: BrokerContext, request: dict[str, Any], *, now: datetime | None = None) -> dict[str, Any]:
    """The verb's answer for one received email (``graph_message_id``)."""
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
    conversation_id = str(found["conversation_id"])
    sender = normalize_address(found.get("sender") or "")
    moment = now or datetime.now(timezone.utc)
    since = (moment - timedelta(days=WINDOW_DAYS)).strftime("%Y-%m-%dT%H:%M:%SZ")
    sent, sent_err = _section("sent", lambda: _sent(ops, conversation_id, since, sender))
    filed, filed_err = _section("filed", lambda: _filed(broker, ops, conversation_id, since))
    out = {
        "ok": True,
        "accepted": True,
        "received_at": str(found.get("received_at") or ""),
        "sender": sender,
        "sent": sent,
        "filed": filed,
        **sent_err,
        **filed_err,
    }
    matters = matter_work.matter_numbers(request.get("matters"))
    if matters:
        # The reply's negation check asks about the matters a sentence names
        # (overlay ``shared/filed_claims.py``): every record of work on them.
        out["on_matters"], err = _section("on_matters", lambda: _on_matters(broker, matters, moment))
        out.update(err)
    return out


def _on_matters(broker: BrokerContext, matters: list[str], moment: datetime) -> list[dict[str, Any]]:
    if not broker.audit_db_path:
        raise LookupError("no audit db on this seat")
    since = (moment - timedelta(days=MATTER_WINDOW_DAYS)).strftime("%Y-%m-%dT%H:%M:%SZ")
    return matter_work.delivered_work(str(broker.audit_db_path), matters=matters, since=since)


def recent_verb(
    broker: BrokerContext, _action: str, request: dict[str, Any], _pid: int, _uid: int | None
) -> dict[str, Any]:
    return recent(broker, request)


__all__ = [
    "MAX_SENT",
    "PREVIEW_CHARS",
    "VERBS",
    "WINDOW_DAYS",
    "delivered_for_refs",
    "own_words",
    "recent",
    "recent_verb",
    "scope_words",
]
