"""The firm's reply to the one fixed question a job asked, read from the Operator's mailbox for the firm's workspace.

A job on the firm's workspace may ask the firm one question written by code from its kind's fixed list
(``workrunner_adapters/seat_job.py`` ``ask_firm``: an SMD note in the requester's own thread). The firm
answers in that thread. Two root-only verbs, each run by root's ``jobs.handover_seat`` command, which the
workspace driver calls over the seat's own ssh (``workrunner_adapters/seat_answers.py``), carry the answer
back; the workspace decides whether it answers the question (``workrunner_adapters/firm_answer.py``):

* ``firm_answer_thread``: every message this mailbox RECEIVED in the request's thread after the question was
  asked (``since``), oldest first: who sent it, when, its own words (Graph's ``uniqueBody``, the part not
  quoted from earlier messages; the whole body when Graph gives none), its file attachments by id, name,
  type and size, and ``queued``: whether the seat already took that email as a request of its own (its
  Message-ID is a job's ``request_ref`` in any lane's ledger). The thread is found through the reply
  binding's own lookup (``reply_binding.request_email``), so the request is the Inbox message the job's reply
  binds to, and the requester is its sender.
  With ``with_request`` it also gives the request email's own subject and words: a readiness replay of a past job
  rebuilds its envelope from them once the request index has nulled its copy (7 days), never written anywhere.
  It also gives ``sent``, apart from ``messages``: every message this mailbox SENT in the thread after
  ``since`` (Sent Items, so a reply sent by hand with no audit row is there too), each with its recipients, so
  the workspace can name the reply that answered a request (the quiet ending, ``handover_settle.py``). When
  Sent Items could not be read in full, ``sent`` is absent, never an empty list that reads as "nothing sent".
* ``firm_answer_file``: one file attachment's bytes, by message and attachment id, base64, with its sha256;
  an attachment that is not a file is refused by code. One answer carries at most ``MAX_FILE_BYTES`` (what one
  seat console answer carries). A larger file, up to ``MAX_ATTACHMENT_BYTES``, is refused ``file_in_pieces`` when
  asked for whole, and is then read in pieces: asked with ``offset``, each answer is the piece from there, at most
  ``MAX_FILE_BYTES``, with the whole file's ``size`` and ``sha256``, so the workspace checks the joined bytes
  against the file's own sha256 (``workrunner_adapters/seat_answers.py``). Over ``MAX_ATTACHMENT_BYTES``:
  ``file_too_large``, by code, and the lead is told the name and size.

Nothing here writes: no row, no audit line, no log of the text. The text goes to the workspace's job home
only, as the hand-over's thread does (``handover_mail.py``).
"""

from __future__ import annotations

import base64
import hashlib
import sqlite3
import time
import urllib.parse
from datetime import datetime
from typing import Any

from . import mail_links
from .broker_context import BrokerContext
from .mail_text import html_to_text
from .msgraph_ops import MsGraphOps, MsGraphTransportError

SELECT = (
    "id,internetMessageId,from,sender,receivedDateTime,isDraft,parentFolderId,conversationId,hasAttachments,"
    "body,uniqueBody"
)
SENT_SELECT = (
    "id,internetMessageId,from,sender,sentDateTime,isDraft,conversationId,hasAttachments,toRecipients,"
    "ccRecipients,body,uniqueBody"
)
#: The earliest time Graph is asked from when the caller gives none.
EPOCH = "1970-01-01T00:00:00Z"
ATTACHMENT_SELECT = "id,name,contentType,size,isInline"
#: Every message's attachments listed in the messages' own read: one Graph call per page, never one per message,
#: and never gated on ``hasAttachments``, which Graph leaves false when every attachment is inline (a PDF sent from
#: a phone). These are fields of Graph's base attachment type, so a file's bytes (``contentBytes``) never come.
EXPAND_FILES = "&$expand=" + urllib.parse.quote(f"attachments($select={ATTACHMENT_SELECT})", safe="")
FILE_ATTACHMENT = "#microsoft.graph.fileAttachment"
MAX_PAGES = 5
#: How long one thread read starts reads of single messages' lists (a slow Graph): the seat's caller waits 120 s.
OWN_READS_S = 30.0
#: The most of one message's own words the workspace is given.
TEXT_MAX = 8000
#: The most of a request email's words a replay is given: the lanes' own envelope cap (demand, records, litigation).
REQUEST_TEXT_MAX = 20000
#: A subject as an envelope may carry it (records_ledger ``MAX_SUBJECT``).
SUBJECT_MAX = 998
#: What one answer carries: one seat console answer's bytes (base64 on one line of the console's stdout).
MAX_FILE_BYTES = 8 * 1024 * 1024
#: The largest attachment read at all, in pieces of ``MAX_FILE_BYTES``: above what a mail server takes in one
#: message (Exchange Online's default is 35 MB), so any attachment a firm's email can carry is read. Each piece
#: reads the attachment from the mailbox again, so this also bounds what one file costs the seat to read.
MAX_ATTACHMENT_BYTES = 48 * 1024 * 1024
#: Asked for whole, a file larger than one answer: ask again by ``offset``.
IN_PIECES = "file_in_pieces"
VERBS = ("firm_answer_thread", "firm_answer_file")


class Refused(ValueError):
    """The call cannot be done; ``code`` says why."""

    def __init__(self, code: str, why: str) -> None:
        super().__init__(f"{code}: {why}")
        self.code = code


def _linked(m: dict[str, Any]) -> dict[str, str]:
    """``text_with_links``, the message's own words with its links' addresses, for the workspace's lead, when it has
    any (``text`` is what a job's one question is judged by, and stays as it was)."""
    part = m.get("uniqueBody") if _text(m.get("uniqueBody")) else m.get("body")
    linked = mail_links.text_of(part)[:TEXT_MAX]
    return {"text_with_links": linked} if linked != _text(part) else {}


def _text(body: Any) -> str:
    if not isinstance(body, dict):
        return ""
    content = str(body.get("content") or "")
    text = html_to_text(content) if str(body.get("contentType") or "").lower() == "html" else content
    return text.strip()[:TEXT_MAX]


def _sender(m: dict[str, Any]) -> str:
    who = m.get("from") or m.get("sender") or {}
    address = who.get("emailAddress") if isinstance(who, dict) else None
    return str((address or {}).get("address") or "").strip().lower() if isinstance(address, dict) else ""


def _ref(value: Any) -> str:
    return str(value or "").strip().strip("<>").lower()


#: Each lane's ledger of the requests it took as jobs, by table: the request email is ``request_ref``. An SMD
#: note's row is not here: its ``request_ref`` is the email it answers, not a request of its own.
LANE_REQUESTS = {
    "drafting_jobs": "SELECT request_ref FROM drafting_jobs",
    "demand_jobs": "SELECT request_ref FROM demand_jobs",
    "litigation_jobs": "SELECT request_ref FROM litigation_jobs",
    "medchron_jobs": "SELECT request_ref FROM medchron_jobs",
    "negotiation_jobs": "SELECT request_ref FROM negotiation_jobs",
    "records_jobs": "SELECT request_ref FROM records_jobs",
    "library_setup_jobs": "SELECT request_ref FROM library_setup_jobs",
}


def queued_refs(db_path: str) -> frozenset[str]:
    """Every request email the seat took as a job of its own, in any lane (``LANE_REQUESTS``). A ledger that
    cannot be read refuses: "could not tell" is never "not queued"."""
    conn = sqlite3.connect(f"file:{db_path}?mode=ro", uri=True, timeout=5.0)
    try:
        held = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type = 'table'")}
        out: set[str] = set()
        for table, query in LANE_REQUESTS.items():
            cols = {r[0] for r in conn.execute("SELECT name FROM pragma_table_info(?)", (table,))}
            if table in held and "request_ref" in cols:
                out |= {_ref(r[0]) for r in conn.execute(query)}
        return frozenset(out - {""})
    finally:
        conn.close()


def attachments(ops: MsGraphOps, graph_message_id: str) -> list[dict[str, Any]]:
    """The message's file attachments (an item or a link is not a file): id, name, type, size, inline."""
    return [e for a in _listed(ops, graph_message_id) if (e := file_entry(a)) is not None]


def _listed(ops: MsGraphOps, graph_message_id: str) -> list[Any]:
    """Graph's whole attachment list on one message, by a read of its own."""
    from .msgraph_lookup import _read

    page = _read(ops, ops._mail_path("messages", graph_message_id, "attachments") + f"?$select={ATTACHMENT_SELECT}")
    listed = _whole_list(ops, page.get("value"), page.get("@odata.nextLink"))
    if listed is None:
        raise Refused("attachments_unread", "the message's attachment list could not be read whole")
    return listed


def _whole_list(ops: MsGraphOps, listed: Any, nxt: Any) -> list[Any] | None:
    """A message's attachment list with the rest of a long one (``nxt``) read; None when Graph gave no list, or the
    rest cannot be read: part of a list is never given as the whole."""
    from .msgraph_lookup import _read

    if not isinstance(listed, list):
        return None
    out = list(listed)
    for _page in range(MAX_PAGES):
        if not nxt:
            return out
        if not (isinstance(nxt, str) and nxt.startswith(ops._graph_base + "/")):
            return None
        try:
            page = _read(ops, nxt[len(ops._graph_base) :])
        except MsGraphTransportError:
            return None
        out += page.get("value") or []
        nxt = page.get("@odata.nextLink")
    return None if nxt else out


def expanded(ops: MsGraphOps, m: dict[str, Any]) -> list[Any] | None:
    """Graph's whole attachment list on a message read with :data:`EXPAND_FILES`; None when it gave none, or an
    empty one for a message it says has attachments: a query Graph does not honour can fail without an error."""
    listed = _whole_list(ops, m.get("attachments"), m.get("attachments@odata.nextLink"))
    return None if listed == [] and m.get("hasAttachments") is True else listed


def own_list(ops: MsGraphOps, m: dict[str, Any]) -> list[Any] | None:
    """The attachment list of a message (its Graph ``id`` and ``hasAttachments``) by a read of its own; None when it
    cannot be read whole, or lists nothing though Graph says the message has attachments."""
    try:
        listed = _listed(ops, str(m["id"]))
    except (Refused, MsGraphTransportError):
        return None
    return None if not listed and m.get("hasAttachments") is True else listed


def _files(ops: MsGraphOps, m: dict[str, Any], own_until: float) -> dict[str, Any]:
    """The message's files (``attachments``) as the thread's read listed them, else (it gave no list) by a read of
    the message's own, and, only when there are any, those that are not files (``attachments_skipped``, as
    handover_mail names them). ``attachments_unread`` in their place when that read gives no list either, or the
    time for such reads is up (``own_until``, monotonic): one message's list never costs the others."""
    listed = expanded(ops, m)
    if listed is None and time.monotonic() < own_until:
        listed = own_list(ops, m)
    if listed is None:
        return {"attachments_unread": True}
    files = {"attachments": [e for a in listed if (e := file_entry(a)) is not None]}
    skipped = [e for a in listed if (e := skipped_entry(a)) is not None]
    return {**files, "attachments_skipped": skipped} if skipped else files


def file_entry(a: Any) -> dict[str, Any] | None:
    """One Graph attachment as the workspace fetches it, or None when it is not a file (an item or a link). One
    Graph gave no type for is taken as a file: fetching it settles what it is, and a failure is told to the lead."""
    if not isinstance(a, dict) or (a.get("@odata.type") or FILE_ATTACHMENT) != FILE_ATTACHMENT or not a.get("id"):
        return None
    size = a.get("size")
    return {
        "attachment_id": str(a["id"]),
        "name": str(a.get("name") or ""),
        "content_type": str(a.get("contentType") or ""),
        "size": size if isinstance(size, int) else 0,
        "inline": a.get("isInline") is True,
    }


#: The attachments that are not files, by Graph's type: a forwarded email and a cloud link. Neither is fetched;
#: each is named to the workspace by the kind it is.
NOT_FILES = {"#microsoft.graph.itemAttachment": "item_attachment",
             "#microsoft.graph.referenceAttachment": "reference_attachment"}  # fmt: skip


def skipped_entry(a: Any) -> dict[str, str] | None:
    """An attachment that is not a file, ``{name, type}`` (:data:`NOT_FILES`); None only for one
    :func:`file_entry` gives, so every attachment Graph lists is fetched or named."""
    if not isinstance(a, dict) or file_entry(a) is not None:
        return None
    kind = NOT_FILES.get(str(a.get("@odata.type") or ""), "other_attachment")
    return {"name": str(a.get("name") or ""), "type": kind}


def _when(stamp: str) -> datetime | None:
    try:
        return datetime.fromisoformat(stamp.replace("Z", "+00:00"))
    except ValueError:
        return None


def not_after(at: str, since: str) -> bool:
    """Whether a message at ``at`` is at or before ``since``, compared as times: Graph writes whole seconds
    (``...12:00:00Z``) and a claim milliseconds (``...12:00:00.500Z``), which as text sort the wrong way. Text
    compared only when either is not a time."""
    t, s = _when(at), _when(since)
    if t is None or s is None or (t.tzinfo is None) != (s.tzinfo is None):
        return at <= since
    return t <= s


def _request_words(ops: MsGraphOps, graph_message_id: str) -> dict[str, str]:
    """The request email's subject and whole body as text, by its Graph id, read only (``with_request``)."""
    from .msgraph_lookup import _read

    m = _read(ops, ops._mail_path("messages", graph_message_id) + "?$select=subject,body")
    body = m.get("body") if isinstance(m, dict) else None
    content = str(body.get("content") or "") if isinstance(body, dict) else ""
    html = isinstance(body, dict) and str(body.get("contentType") or "").lower() == "html"
    text = (html_to_text(content) if html else content).strip()[:REQUEST_TEXT_MAX]
    return {"subject": str((m or {}).get("subject") or "")[:SUBJECT_MAX], "text": text}


def _addresses(m: dict[str, Any]) -> list[str]:
    out = []
    for key in ("toRecipients", "ccRecipients"):
        for r in m.get(key) or []:
            address = (r.get("emailAddress") or {}).get("address") if isinstance(r, dict) else None
            if isinstance(address, str) and address.strip():
                out.append(address.strip().lower())
    return out


def sent_after(ops: MsGraphOps, conversation: str, since: str) -> list[dict[str, Any]] | None:
    """Every message this mailbox sent in ``conversation`` after ``since``, oldest first, shaped as a received
    one with its ``recipients``; None when Sent Items could not be read in full (an error, or more pages than
    :data:`MAX_PAGES`): an unread folder is never "nothing was sent"."""
    from .msgraph_lookup import _quoted, read_messages
    from .msgraph_ops import SENT_ITEMS_FOLDER

    path = (
        ops._mail_path("mailFolders", SENT_ITEMS_FOLDER, "messages")
        + f"?$select={SENT_SELECT}&$top=50&$orderby="
        + urllib.parse.quote("sentDateTime desc", safe="")
        + "&$filter="
        + urllib.parse.quote(
            f"sentDateTime ge {since or EPOCH} and conversationId eq '{_quoted(conversation)}'", safe=""
        )
    )
    out: list[dict[str, Any]] = []
    own_until = time.monotonic() + OWN_READS_S
    try:
        found, complete = read_messages(ops, path, EXPAND_FILES, MAX_PAGES)
        if not complete:
            return None
        for m in found:
            if str(m.get("conversationId") or "") != conversation:
                continue
            gid, at = str(m.get("id") or ""), str(m.get("sentDateTime") or "")
            if not gid or m.get("isDraft") is True or (since and not_after(at, since)):
                continue
            out.append(
                {
                    "graph_message_id": gid,
                    "internet_message_id": str(m.get("internetMessageId") or ""),
                    "sender": ops.mailbox().strip().lower(),
                    "received_at": at,
                    "recipients": _addresses(m),
                    "text": _text(m.get("uniqueBody")) or _text(m.get("body")),
                    **_files(ops, m, own_until),
                }
            )
    except Exception:  # noqa: BLE001 - an unread Sent Items leaves ``sent`` absent, never empty
        return None
    return sorted(out, key=lambda m: (m["received_at"], m["graph_message_id"]))


def thread_after(
    ops: MsGraphOps, request_ref: str, since: str, queued: frozenset[str], with_request: bool = False
) -> dict[str, Any]:
    """The request's sender and every message received in its thread after ``since`` (ISO, UTC, ``Z``); with
    ``with_request``, the request email's own subject and words too (``request``): a replay of a past job on the
    firm's workspace rebuilds its envelope from them once the request index has let its copy go."""
    from .msgraph_lookup import _quoted, inbox_id, read_messages
    from .reply_binding import request_email

    found = request_email(ops, request_ref)
    if not found or not found.get("conversation_id"):
        raise Refused("request_not_found", "the request email is not in this mailbox's Inbox")
    conversation, request_id = str(found["conversation_id"]), str(found.get("graph_message_id") or "")
    words = _request_words(ops, request_id) if with_request and request_id else None
    inbox, me = inbox_id(ops), ops.mailbox().strip().lower()
    path = (
        ops._mail_path("messages")
        + f"?$select={SELECT}&$top=50&$filter="
        + urllib.parse.quote(f"conversationId eq '{_quoted(conversation)}'", safe="")
    )
    out: list[dict[str, Any]] = []
    own_until = time.monotonic() + OWN_READS_S
    for m in read_messages(ops, path, EXPAND_FILES, MAX_PAGES)[0]:
        if str(m.get("conversationId") or "") != conversation:
            continue
        if m.get("isDraft") is True or str(m.get("parentFolderId") or "") != inbox:
            continue
        gid, sender, at = str(m.get("id") or ""), _sender(m), str(m.get("receivedDateTime") or "")
        if not gid or gid == request_id or not sender or sender == me or not_after(at, since):
            continue
        out.append(
            {
                "graph_message_id": gid,
                "internet_message_id": str(m.get("internetMessageId") or ""),
                "sender": sender,
                "received_at": at,
                "text": _text(m.get("uniqueBody")) or _text(m.get("body")),
                **_linked(m),
                **_files(ops, m, own_until),
                "queued": _ref(m.get("internetMessageId")) in queued,
            }
        )
    out.sort(key=lambda m: (m["received_at"], m["graph_message_id"]))
    got: dict[str, Any] = {"ok": True, "requester": str(found.get("sender") or "").lower(), "messages": out}
    sent = sent_after(ops, conversation, since)
    if sent is not None:
        got["sent"] = sent
    return {**got, "request": words} if words is not None else got


def file(ops: MsGraphOps, graph_message_id: str, attachment_id: str, offset: int | None = None) -> dict[str, Any]:
    """One file attachment's bytes, checked a file and under the bound before a byte is read. With ``offset``, the
    piece from there (at most ``MAX_FILE_BYTES``) with the whole file's ``size`` and ``sha256``."""
    from .msgraph_reply_files import _raw_get

    listed = {a["attachment_id"]: a for a in attachments(ops, graph_message_id)}
    entry = listed.get(attachment_id)
    if entry is None:
        raise Refused("not_a_file", "the message holds no file attachment of that id")
    _bound(entry["size"], whole=offset is None)  # the size Graph lists, before a byte is read
    raw = _raw_get(ops, ops._mail_path("messages", graph_message_id, "attachments", attachment_id) + "/$value")
    _bound(len(raw), whole=offset is None)  # and the bytes it gave
    out = {
        "ok": True,
        "name": entry["name"],
        "content_type": entry["content_type"],
        "sha256": hashlib.sha256(raw).hexdigest(),
    }
    if offset is None:
        return {**out, "b64": base64.b64encode(raw).decode("ascii")}
    if offset > len(raw):
        raise Refused("bad_offset", "the offset is past the end of the file")
    piece = raw[offset : offset + MAX_FILE_BYTES]
    return {**out, "size": len(raw), "offset": offset, "b64": base64.b64encode(piece).decode("ascii")}


def _bound(size: int, *, whole: bool) -> None:
    """Over ``MAX_ATTACHMENT_BYTES``: ``file_too_large``. Asked for whole and over one answer: ``file_in_pieces``."""
    if size > MAX_ATTACHMENT_BYTES:
        raise Refused("file_too_large", "the attachment is larger than the workspace reads")
    if whole and size > MAX_FILE_BYTES:
        raise Refused(IN_PIECES, "the attachment is larger than one answer carries: read it by offset")


def _offset(request: dict[str, Any]) -> int | None:
    raw = request.get("offset")
    if raw is None:
        return None
    if type(raw) is not int or raw < 0:
        raise Refused("bad_offset", "the offset is a whole number of bytes")
    return raw


def verb(broker: BrokerContext, action: str, request: dict[str, Any], _pid: int, _uid: int | None) -> dict[str, Any]:
    if broker.msgraph is None:
        return {"ok": False, "error": "no_mailbox"}
    try:
        if action == "firm_answer_thread":
            if not broker.audit_db_path:
                return {"ok": False, "error": "no_ledger"}
            queued = queued_refs(str(broker.audit_db_path))
            return thread_after(
                broker.msgraph, str(request.get("request_ref") or ""), str(request.get("since") or ""), queued,
                with_request=request.get("with_request") is True,
            )  # fmt: skip
        if action == "firm_answer_file":
            return file(
                broker.msgraph,
                str(request.get("graph_message_id") or ""),
                str(request.get("attachment_id") or ""),
                _offset(request),
            )
    except Refused as exc:
        return {"ok": False, "error": exc.code}
    raise ValueError(f"unknown firm answer verb {action}")


__all__ = [
    "EXPAND_FILES",
    "NOT_FILES",
    "expanded",
    "file_entry",
    "not_after",
    "own_list",
    "skipped_entry",
    "IN_PIECES",
    "MAX_ATTACHMENT_BYTES",
    "MAX_FILE_BYTES",
    "VERBS",
    "Refused",
    "attachments",
    "file",
    "queued_refs",
    "sent_after",
    "thread_after",
    "verb",
]
