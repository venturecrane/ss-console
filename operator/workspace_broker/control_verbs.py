"""The control's side of the broker: which emails it holds, its mailbox reads and its one reply per request.

The control (``operator/control/live``) runs as root and holds no mail credential; the mailbox poller runs as the
agent and cannot read root's store. They meet in ``control_emails``, one row of ids and codes per listed email, no
client text:

* ``said``     what the poller does with it: ``hold`` (it waits), ``forward`` (the Operator gets it, as on every
               seat), ``taken`` (the control answers for it, so no turn runs), or ``rewake`` (it was taken, and the
               Operator is to have it after all).
* ``control``  ``live`` while a live record answers for the email, ``shadow``, or empty once the older path does.
* ``outgrew``  the older path was about to open a row for it (:func:`outgrew`): the record passes it to the
               workspace instead.

``control_listed`` is the agent's; everything else is root's. A held email that no root loop has looked at within
``UNCLAIMED_S`` is forwarded as if the control were off, once and for good, so a dead loop costs a delay and never
two answers.

THE REPLY. ``control_reply`` claims ``control:<request_id>`` in ``bound_replies`` at its first POST and sends through
``dispatch_transmit``, the one writer of the send record. Asked again it answers with the sent message's id; a send
that did not say is looked for in Sent Items first, and sent again only when it is provably not there.

Nothing here runs unless a caller with the switch on calls it: no table exists before the first listing.
"""

from __future__ import annotations

import copy
import json
import re
import sqlite3
import time
import urllib.parse
from datetime import datetime, timezone
from typing import Any

from . import attachment_intake, bound_replies, firm_answer, msgraph_lookup, msgraph_reply_files
from . import control_operator as operator
from .broker_context import BrokerContext
from .handover_mail import SELECT, _sender
from .mail_text import html_to_text
from .msgraph_ops import MsGraphOps, MsGraphRefused, MsGraphTransportError
from .recipient_policy import normalize_address
from .transmit_verbs import dispatch_transmit

HOLD, FORWARD, TAKEN, REWAKE = "hold", "forward", "taken", "rewake"
SAID = (HOLD, FORWARD, TAKEN, REWAKE)
LIVE, SHADOW = "live", "shadow"
UNCLAIMED_S = 240.0
#: Settled rows are kept this long, far past the mailbox poller's own memory of the email.
KEEP_S = 30 * 24 * 3600.0
#: A reply that did not say it was sent is looked for this long before its claim is given back.
UNSETTLED_S = 60.0
PAGES = 5
TEXT_MAX = 100_000

_GRAPH_ID = re.compile(r"^[A-Za-z0-9=_-]{1,512}$")
_REQUEST_ID = re.compile(r"^[A-Za-z0-9_-]{1,64}$")
_EMAILS = (
    "CREATE TABLE IF NOT EXISTS control_emails (graph_id TEXT PRIMARY KEY, internet_message_id TEXT NOT NULL, "
    "conversation_id TEXT NOT NULL, control TEXT NOT NULL, said TEXT NOT NULL, taken_in INTEGER NOT NULL DEFAULT 0, "
    "outgrew INTEGER NOT NULL DEFAULT 0, listed_at REAL NOT NULL, seen_at REAL)"
)
_REPLIES = (
    "CREATE TABLE IF NOT EXISTS control_replies (request_id TEXT PRIMARY KEY, graph_id TEXT NOT NULL, "
    "conversation_id TEXT NOT NULL, claimed_at REAL NOT NULL, sent_id TEXT NOT NULL DEFAULT '')"
)
_TABLE = "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'control_emails'"


def _now() -> float:
    return time.time()


def _text(request: dict[str, Any], key: str, form: re.Pattern[str] | None = None, most: int = 1024) -> str:
    value = request.get(key)
    if not isinstance(value, str) or len(value) > most or (form is not None and not form.fullmatch(value)):
        raise ValueError(f"{request.get('action')} needs a well-formed {key!r}")
    return value


def _db(broker: BrokerContext) -> sqlite3.Connection:
    if not broker.audit_db_path:
        raise ValueError("the control's verbs need the broker's database")
    conn = sqlite3.connect(str(broker.audit_db_path), timeout=5.0, isolation_level=None)
    conn.row_factory = sqlite3.Row
    conn.execute(_EMAILS)
    conn.execute(_REPLIES)
    return conn


def _ops(broker: BrokerContext) -> MsGraphOps:
    if broker.msgraph is None or broker.ledger is None:
        raise ValueError("msgraph is not configured on this broker")
    return broker.msgraph


# -- the emails ------------------------------------------------------------------------------------------------


def listed(broker: BrokerContext, _action: str, request: dict[str, Any], _pid: int, _uid: int | None) -> dict[str, Any]:
    """Take an email on the list, or say what becomes of it."""
    graph_id, control = _text(request, "graph_id", _GRAPH_ID), _text(request, "control")
    if control not in (LIVE, SHADOW):
        raise ValueError("control is neither live nor shadow")
    ids = (_text(request, "internet_message_id"), _text(request, "conversation_id"))
    now, conn = _now(), _db(broker)
    try:
        conn.execute("BEGIN IMMEDIATE")
        with conn:
            conn.execute(
                "DELETE FROM control_emails WHERE listed_at < ? AND said IN ('forward', 'taken') AND control != 'live'",
                (now - KEEP_S,),
            )
            conn.execute(
                "INSERT OR IGNORE INTO control_emails (graph_id, internet_message_id, conversation_id, control, said, "
                "listed_at) VALUES (?, ?, ?, ?, ?, ?)",
                (graph_id, *ids, control, HOLD if control == LIVE else FORWARD, now),
            )
            conn.execute(
                "UPDATE control_emails SET said = 'forward', control = '', taken_in = 1 "
                "WHERE graph_id = ? AND said = 'hold' AND seen_at IS NULL AND listed_at < ?",
                (graph_id, now - UNCLAIMED_S),
            )
            row = conn.execute("SELECT said FROM control_emails WHERE graph_id = ?", (graph_id,)).fetchone()
        return {"ok": True, "said": row["said"]}
    finally:
        conn.close()


def rows(broker: BrokerContext, _action: str, _request: dict[str, Any], _pid: int, _uid: int | None) -> dict[str, Any]:
    """Every email the control still has something to do about, oldest first. Reading them claims the held ones."""
    conn = _db(broker)
    try:
        conn.execute("BEGIN IMMEDIATE")
        with conn:
            conn.execute("UPDATE control_emails SET seen_at = ? WHERE said = 'hold'", (_now(),))
            found = conn.execute(
                "SELECT * FROM control_emails WHERE taken_in = 0 OR said IN ('hold', 'rewake') OR control = 'live' "
                "ORDER BY listed_at, rowid"
            ).fetchall()
        return {"ok": True, "emails": [dict(r) for r in found]}
    finally:
        conn.close()


def settle(broker: BrokerContext, _action: str, request: dict[str, Any], _pid: int, _uid: int | None) -> dict[str, Any]:
    """Change what is said of one email; ``was`` is what was said before. ``arrived`` ({sender, text}): the email no
    turn will run for is entered in the audit log, once, as the older path enters its own."""
    graph_id = _text(request, "graph_id", _GRAPH_ID)
    said, control = request.get("said"), request.get("control")
    if said not in (None, *SAID) or control not in (None, "", LIVE, SHADOW):
        raise ValueError("an unknown disposition")
    flags = [None if (v := request.get(k)) is None else int(v is True) for k in ("taken_in", "outgrew")]
    conn = _db(broker)
    try:
        row = conn.execute("SELECT said FROM control_emails WHERE graph_id = ?", (graph_id,)).fetchone()
        arrived = request.get("arrived")
        if isinstance(arrived, dict) and row and (row["said"], said) == (HOLD, TAKEN):
            # Before the word is changed: twice after a restart between the two, and never not at all.
            operator.arrived(broker, graph_id, str(arrived.get("sender") or ""), str(arrived.get("text") or ""))
        conn.execute("BEGIN IMMEDIATE")
        with conn:
            conn.execute(
                "UPDATE control_emails SET said = COALESCE(?, said), control = COALESCE(?, control), "
                "taken_in = COALESCE(?, taken_in), outgrew = COALESCE(?, outgrew) WHERE graph_id = ?",
                (said, control, *flags, graph_id),
            )
        return {"ok": True, "was": row["said"] if row else ""}
    finally:
        conn.close()


def outgrew(conn: sqlite3.Connection, request_ref: str) -> bool:
    """The one guard on the older path's rows (``smd_owed.record``). True when a live record answers for this email:
    it is marked for the record to pass on, and no row is opened. On a seat that never listed an email, one lookup of
    a table that is not there."""
    if not request_ref or conn.execute(_TABLE).fetchone() is None:
        return False
    marked = conn.execute(
        "UPDATE control_emails SET outgrew = 1 WHERE control = 'live' AND ? IN (graph_id, internet_message_id)",
        (request_ref,),
    )
    return marked.rowcount > 0


# -- the mailbox -----------------------------------------------------------------------------------------------


def mail(broker: BrokerContext, _action: str, request: dict[str, Any], _pid: int, _uid: int | None) -> dict[str, Any]:
    """One conversation, ours included, oldest first (``conversation_id``); or one message's own headers
    (``graph_id``). Client text: it goes back over the socket to root, and is written nowhere here."""
    ops = _ops(broker)
    if request.get("graph_id") is not None:
        path = ops._mail_path("messages", _text(request, "graph_id", _GRAPH_ID)) + "?$select=id,internetMessageHeaders"
        listed_ones = msgraph_lookup._read(ops, path).get("internetMessageHeaders")
        if not isinstance(listed_ones, list):
            raise MsGraphTransportError("Graph gave no headers for that message")
        return {"ok": True, "headers": _headers(listed_ones)}
    conversation = _text(request, "conversation_id")
    path = (
        ops._mail_path("messages")
        + f"?$select={SELECT},toRecipients,ccRecipients&$top=50&$filter="
        + urllib.parse.quote(f"conversationId eq '{msgraph_lookup._quoted(conversation)}'", safe="")
    )
    found, whole = msgraph_lookup.read_messages(ops, path, firm_answer.EXPAND_FILES, PAGES)
    if not whole:
        raise MsGraphTransportError("the conversation is longer than can be read")
    inbox, me = msgraph_lookup.inbox_id(ops), ops.mailbox().strip().lower()
    messages = [_message(ops, m, me) for m in found if _belongs(m, conversation, inbox, me)]
    return {"ok": True, "messages": sorted(messages, key=lambda m: (m["received_at"], m["message_id"]))}


def _headers(pairs: list[Any]) -> dict[str, str]:
    out: dict[str, str] = {}
    for p in pairs:
        if isinstance(p, dict) and p.get("name"):
            out.setdefault(str(p["name"]).lower(), str(p.get("value") or ""))
    return out


def _belongs(m: dict[str, Any], conversation: str, inbox: str, me: str) -> bool:
    if str(m.get("conversationId") or "") != conversation or m.get("isDraft") is True or not _sender(m):
        return False
    return _sender(m) == me or str(m.get("parentFolderId") or "") == inbox


def _message(ops: MsGraphOps, m: dict[str, Any], me: str) -> dict[str, Any]:
    body = m.get("body") if isinstance(m.get("body"), dict) else {}
    content = str((body or {}).get("content") or "")
    html = str((body or {}).get("contentType") or "").lower() == "html"
    files = firm_answer.expanded(ops, m)
    if files is None:
        files = firm_answer.own_list(ops, m)
    if files is None:  # files that cannot be listed are not the same as none
        raise MsGraphTransportError("a message's attachments could not be listed")
    people = [*(m.get("toRecipients") or []), *(m.get("ccRecipients") or [])]
    return {
        "message_id": str(m.get("id") or ""),
        "internet_message_id": str(m.get("internetMessageId") or ""),
        "conversation_id": str(m.get("conversationId") or ""),
        "sender": _sender(m),
        "received_at": str(m.get("receivedDateTime") or ""),
        "subject": str(m.get("subject") or ""),
        "text": (html_to_text(content) if html else content.strip())[:TEXT_MAX],
        "ours": _sender(m) == me,
        "recipients": [a for p in people if (a := normalize_address(p))],
        "attachments": [_file(a) for a in files if isinstance(a, dict)],
    }


def _file(a: dict[str, Any]) -> dict[str, Any]:
    """An attached file; an attached email or a cloud link is named the same way."""
    size = a.get("size")
    return firm_answer.file_entry(a) or {
        "attachment_id": str(a.get("id") or ""),
        "name": str(a.get("name") or ""),
        "content_type": str(a.get("contentType") or ""),
        "size": size if isinstance(size, int) else 0,
        "inline": a.get("isInline") is True,
    }


def answered(
    broker: BrokerContext, _action: str, request: dict[str, Any], _pid: int, _uid: int | None
) -> dict[str, Any]:
    """The reply the Operator itself sent to this email by its own path: the sent message's id, or empty. A reply that
    says it could not, or promises to look into it, answers nothing. With ``sender``, ``waiting`` too: whether the
    older path holds something it asked that person and has not heard on."""
    graph_id, conn = _text(request, "graph_id", _GRAPH_ID), _db(broker)
    try:
        more: dict[str, Any] = {}
        if request.get("sender") is not None:
            who = normalize_address(_text(request, "sender"))
            more = {"waiting": operator.waiting(broker.customer_path, conn, who, _now())}
        return {"ok": True, "sent_id": operator.answered(conn, graph_id), **more}
    finally:
        conn.close()


# -- the reply -------------------------------------------------------------------------------------------------


def _key(request_id: str) -> str:
    return f"control:{request_id}"


def _reply_row(broker: BrokerContext, request_id: str) -> sqlite3.Row | None:
    conn = _db(broker)
    try:
        return conn.execute("SELECT * FROM control_replies WHERE request_id = ?", (request_id,)).fetchone()
    finally:
        conn.close()


def _found(broker: BrokerContext, request_id: str) -> str:
    """The id of the reply this request had, or empty when it is known that none went. Raises when the mailbox cannot
    be read. A sent message in the thread that no other send accounts for is taken for this one: a second email is
    the worse mistake."""
    row, db = _reply_row(broker, request_id), str(broker.audit_db_path)
    if row is None:
        return ""
    if row["sent_id"]:
        return str(row["sent_id"])
    if bound_replies.outcome(db, _key(request_id)) == "sent":
        return _key(request_id)  # it went, and Sent Items did not say which it is
    since = datetime.fromtimestamp(row["claimed_at"], timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    there = msgraph_lookup.sent_ids_in_conversation_since(_ops(broker), row["conversation_id"], since)
    if there is None:
        raise MsGraphTransportError("the sent mail could not be read whole")
    if not (left := sorted(there - _accounted_for(broker, since))):
        return ""
    _sent(broker, request_id, left[0], True)
    return left[0]


def _accounted_for(broker: BrokerContext, since: str) -> frozenset[str]:
    conn = _db(broker)
    try:
        said = conn.execute(
            "SELECT metadata FROM audit_log WHERE action_type IN ('REPLY_SENT', 'CONFIRM_SEND_DISPATCHED') AND ts >= ?",
            (since[:19],),
        ).fetchall()
    finally:
        conn.close()
    ids: set[str] = set()
    for (raw,) in said:
        try:
            meta = json.loads(raw or "{}")
        except ValueError:
            continue
        if isinstance(meta, dict):
            ids |= {str(meta.get(k) or "") for k in ("graph_message_id", "sent_message_id")}
    return frozenset(ids - {""})


def _sent(broker: BrokerContext, request_id: str, sent_id: str, located: bool) -> None:
    conn = _db(broker)
    try:
        conn.execute("UPDATE control_replies SET sent_id = ? WHERE request_id = ?", (sent_id, request_id))
    finally:
        conn.close()
    bound_replies.settle(str(broker.audit_db_path), _key(request_id), "sent", located)


def _give_back(broker: BrokerContext, request_id: str) -> None:
    conn = _db(broker)
    try:
        conn.execute("DELETE FROM control_replies WHERE request_id = ?", (request_id,))
    finally:
        conn.close()
    bound_replies.release(str(broker.audit_db_path), _key(request_id))


def sent(broker: BrokerContext, _action: str, request: dict[str, Any], _pid: int, _uid: int | None) -> dict[str, Any]:
    """Whether the request's reply went, for a send that did not say."""
    return {"ok": True, "sent_id": _found(broker, _text(request, "request_id", _REQUEST_ID))}


def _claiming(broker: BrokerContext, request_id: str, email: dict[str, str]) -> MsGraphOps:
    """A copy of the mail client whose first POST takes the request's claim, and nothing before it."""
    ops = copy.copy(_ops(broker))
    original, held = ops._request, {"claimed": False}

    def claim(path: str, method: str, body: Any, **more: Any) -> dict[str, Any]:
        if method == "POST" and not held["claimed"]:
            graph_id = email["graph_message_id"]
            conn = _db(broker)
            try:
                conn.execute(
                    "INSERT OR IGNORE INTO control_replies (request_id, graph_id, conversation_id, claimed_at) "
                    "VALUES (?, ?, ?, ?)",
                    (request_id, graph_id, email["conversation_id"], _now()),
                )
            finally:
                conn.close()
            imid = email["internet_message_id"]
            if not bound_replies.claim(str(broker.audit_db_path), _key(request_id), graph_id, imid, ""):
                raise MsGraphRefused("that request's reply is already being sent")
            held["claimed"] = True
        return original(path, method, body, **more)

    ops._request = claim  # type: ignore[method-assign]
    return ops


def _own_answer(broker: BrokerContext, graph_id: str) -> str:
    conn = _db(broker)
    try:
        return operator.answered(conn, graph_id)
    finally:
        conn.close()


def reply(broker: BrokerContext, action: str, request: dict[str, Any], _pid: int, _uid: int | None) -> dict[str, Any]:
    """Send a request's one reply, in the thread of the email it answers and to whoever wrote that email.

    ``attachments``: files of the matter, already in the broker's spool (``control_file``), held to the fences of a
    staff reply's (msgraph_reply_files.py); :class:`FilesNotSent` when they may not go. Refused as answered when the
    Operator has itself replied to the email meanwhile, unless ``also`` says that is known."""
    request_id, graph_id = _text(request, "request_id", _REQUEST_ID), _text(request, "graph_id", _GRAPH_ID)
    text = _text(request, "text", most=100_000)
    to = normalize_address(_text(request, "to"))
    if row := _reply_row(broker, request_id):
        if already := _found(broker, request_id):
            return {"ok": True, "sent_id": already}
        if _now() - row["claimed_at"] < UNSETTLED_S:
            raise MsGraphTransportError("an earlier try has not settled")
        _give_back(broker, request_id)
    if request.get("also") is not True and _own_answer(broker, graph_id):
        raise operator.AnsweredByOperator("the Operator has itself answered that email")
    email = msgraph_lookup.received_by_graph_id(_ops(broker), graph_id)
    if email is None:
        raise MsGraphRefused("that email is not in this mailbox's Inbox")
    if email["sender"] != to:
        raise MsGraphRefused("that email was sent by someone other than the person named")
    from . import note_send  # here: it loads every lane's reply code

    payload: dict[str, Any] = {"message_id": graph_id, "comment": text, "html": note_send.plain_html(text)}
    if files := request.get("attachments"):
        payload |= {"attachments": files, "asker_only": True}
    try:
        done = _transmit(broker, action, _claiming(broker, request_id, email), payload, to)
    except (MsGraphRefused, msgraph_reply_files.FilesRefused) as exc:
        if files and _over_its_files(exc):
            _give_back(broker, request_id)
            raise operator.FilesNotSent(str(exc)) from exc
        _unsettled(broker, request_id)
        raise
    except Exception:
        _unsettled(broker, request_id)
        raise
    finally:
        for f in files if isinstance(files, list) else ():
            attachment_intake.discard(attachment_intake.default_spool_dir(), f.get("handle"))
    sent_id = str(done.get("graph_message_id") or "")
    _sent(broker, request_id, sent_id or _key(request_id), bool(sent_id))
    return {"ok": True, "sent_id": sent_id or _key(request_id)}


def _over_its_files(exc: Exception) -> bool:
    """Refused before the draft was sent, over what it carries."""
    return isinstance(exc, msgraph_reply_files.FilesRefused) or str(exc).startswith("attachment refused:")


def _unsettled(broker: BrokerContext, request_id: str) -> None:
    if bound_replies.outcome(str(broker.audit_db_path), _key(request_id)) == "claimed":
        bound_replies.settle(str(broker.audit_db_path), _key(request_id), "unknown")


def _transmit(broker: BrokerContext, action: str, ops: MsGraphOps, payload: dict[str, Any], to: str) -> dict[str, Any]:
    graph_id = payload["message_id"]
    return dispatch_transmit(
        broker,
        action,
        {"payload": payload, "anchor": {"kind": "graph_message", "graph_message_id": graph_id}},
        send=ops.reply,
        reply=ops.reply,
        refused=MsGraphRefused,
        transport=MsGraphTransportError,
        attempted_for_send=lambda _payload: [to],
        identity_key="mailbox",
        channel="msgraph",
    )


__all__ = ["answered", "listed", "mail", "outgrew", "reply", "rows", "sent", "settle"]
