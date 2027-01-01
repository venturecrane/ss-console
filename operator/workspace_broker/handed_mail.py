"""The request and its thread for a handed request row, read from the Operator's mailbox by id (the design's section 2).

THE ROW CARRIES IDS. A handed request row names its request email (``request_ref``: a Graph id for a reply
stamped could-not, an RFC 5322 Message-ID for a drafting request). The broker resolves it, through the reply
binding's own lookup (``reply_binding.request_email``: the message in this mailbox's Inbox, never a draft or
one it sent), into the email's Graph id and its conversation id, and keeps both on the row
(``request_graph_id``, ``conversation_id``). :func:`fill` does it for every open row still missing them, on
each sweep and at the workspace's read; a lookup that fails leaves the row as it was, and it is tried again.
Ids only on the row (Law 15).

THE TEXT GOES TO THE WORKSPACE ONLY. ``handed_mail`` (root only, root's ``tasks.handover_seat``) answers
the request email and the thread as the workspace lays them out: each message this mailbox received in that
conversation, and each it sent there (a reply already given, by the Operator or by a person through it), up to
the moment the workspace claimed the row (``claimed_at``), oldest first, as plain text: the runner's agent
judges from the whole thread what is left to do. Each message carries ``attachments``: its file attachments by id,
name, type and size (``firm_answer.attachments``), the request email's own included, so the workspace fetches
every one by the firm-answer file read (``firm_answer_file``); an attachment that is not a file (a forwarded
email, a cloud link) is named in ``attachments_skipped``; a message Graph gave no list for, or an
empty one though it has attachments, says so
(``attachments_unread``), never an empty list that reads as "no files". The lists come in the thread's own read
(``$expand``), so a long thread costs no read per message; only the request email's own, when that read gave none,
is read once more.
Each message this mailbox sent says which email it answered (``answers``, the broker's own record; "" when
nothing says), so an answer to one email of the thread is never read as the answer to another.
A later email that has a row of its own, before the claim or after it, is not answered by this row's delivery:
its own row waits behind this one (``candidates.py``) and ends by its own outcome (``handover_return.deliver``). Nothing here writes the text anywhere: no audit row, no log.
"""

from __future__ import annotations

import sqlite3
import urllib.parse
from collections.abc import Callable
from typing import Any

from .mail_text import html_to_text
from .msgraph_ops import MsGraphOps

#: What a thread's messages are read with: who, when, what they said.
SELECT = (
    "id,subject,body,from,sender,receivedDateTime,isDraft,parentFolderId,conversationId,internetMessageId,"
    "hasAttachments"
)
MAX_PAGES = 5
#: The most of one message's text the workspace is given (a reply chain quoted whole is cut, never the start).
TEXT_MAX = 20000

#: (request_ref) -> {"graph_message_id", "conversation_id", ...} or None: the reply binding's lookup.
Resolve = Callable[[str], "dict[str, str] | None"]


def resolver(ops: MsGraphOps) -> Resolve:
    def resolve(ref: str) -> dict[str, str] | None:
        from .reply_binding import request_email  # reply_binding imports handover_return: read at call time

        return request_email(ops, ref)

    return resolve


def fill(db_path: str, resolve: Resolve) -> int:
    """Each open handed request row with no conversation id yet gets its email's Graph id and conversation id.
    Returns how many were filled. A row whose email cannot be found or read is left, to be tried again."""
    from . import smd_owed

    conn = smd_owed._connect(db_path)
    try:
        rows = conn.execute(
            "SELECT id, request_ref FROM smd_owed WHERE reason != '' AND closed_at IS NULL AND conversation_id = ''"
        ).fetchall()
    finally:
        conn.close()
    filled = 0
    for row in rows:
        try:
            found = resolve(str(row["request_ref"]))
        except Exception:  # noqa: BLE001 - a mailbox that cannot be read now is tried on the next sweep
            continue
        if not found or not found.get("conversation_id") or not found.get("graph_message_id"):
            continue
        conn = smd_owed._connect(db_path)
        try:
            with conn:
                conn.execute(
                    "UPDATE smd_owed SET request_graph_id = ?, conversation_id = ? WHERE id = ? AND conversation_id = ''",
                    (str(found["graph_message_id"]), str(found["conversation_id"]), row["id"]),
                )
        finally:
            conn.close()
        filled += 1
    return filled


def _text(body: Any) -> str:
    if not isinstance(body, dict):
        return ""
    content = str(body.get("content") or "")
    text = html_to_text(content) if str(body.get("contentType") or "").lower() == "html" else content.strip()
    return text[:TEXT_MAX]


def _sender(m: dict[str, Any]) -> str:
    who = m.get("from") or m.get("sender") or {}
    address = who.get("emailAddress") if isinstance(who, dict) else None
    return str((address or {}).get("address") or "").strip().lower() if isinstance(address, dict) else ""


def thread(ops: MsGraphOps, conversation_id: str, until: str, *, with_files: bool = False) -> list[dict[str, Any]]:
    """Every message this mailbox received in its Inbox or sent in the conversation up to ``until`` (an ISO
    time; "" for no limit), oldest first: ``{graph_message_id, internet_message_id, sender, received_at,
    ours, subject, text}`` (``ours``: sent by this mailbox); ``with_files``: each with Graph's own attachment list
    (``graph_attachments``, None when Graph gave none) and its ``has_attachments``, from the same read; a read Graph refuses with the lists is
    made without them. Raises when it cannot look: a thread half-read is never handed as the whole one."""
    from .firm_answer import EXPAND_FILES, expanded
    from .msgraph_lookup import _quoted, inbox_id, read_messages

    inbox = inbox_id(ops)
    me = ops.mailbox().strip().lower()
    path = (
        ops._mail_path("messages")
        + f"?$select={SELECT}&$top=50&$filter="
        + urllib.parse.quote(f"conversationId eq '{_quoted(conversation_id)}'", safe="")
    )
    out: list[dict[str, Any]] = []
    for m in read_messages(ops, path, EXPAND_FILES if with_files else "", MAX_PAGES)[0]:
        if str(m.get("conversationId") or "") != conversation_id or m.get("isDraft") is True:
            continue
        sender, at = _sender(m), str(m.get("receivedDateTime") or "")
        received = str(m.get("parentFolderId") or "") == inbox and sender != me
        if not sender or not (received or sender == me) or (until and at > until):
            continue
        out.append(
            {
                "graph_message_id": str(m.get("id") or ""),
                "internet_message_id": str(m.get("internetMessageId") or ""),
                "sender": sender,
                "received_at": at,
                "ours": sender == me,
                "subject": str(m.get("subject") or ""),
                "text": _text(m.get("body")),
            }
            | (
                {"graph_attachments": expanded(ops, m), "has_attachments": m.get("hasAttachments")}
                if with_files
                else {}
            )
        )
    return sorted(out, key=lambda m: (m["received_at"], m["graph_message_id"]))


def mail(db_path: str, ops: MsGraphOps, owed_id: str) -> dict[str, Any]:
    """The request email and its thread for an open handed request row the workspace has claimed."""
    from .firm_answer import own_list
    from .handed_return import Refused, read_open
    from .thread_answered import say_what_each_answered

    row = read_open(db_path, owed_id)
    if not row["conversation_id"]:
        fill(db_path, resolver(ops))
        row = read_open(db_path, owed_id)
    if not row["conversation_id"] or not row["request_graph_id"]:
        raise Refused("request_not_found", "the request email is not in this mailbox's Inbox")
    until = _iso(str(row["claimed_at"] or ""))
    messages = thread(ops, str(row["conversation_id"]), until, with_files=True)
    request = next((m for m in messages if m["graph_message_id"] == row["request_graph_id"]), None)
    if request is None:
        raise Refused("request_not_found", "the request email is not in its thread")
    if request["graph_attachments"] is None:  # the one email the work cannot do without: one read of its own list
        own = {"id": request["graph_message_id"], "hasAttachments": request["has_attachments"]}
        request["graph_attachments"] = own_list(ops, own)
    for m in messages:
        _with_files(m)
    say_what_each_answered(db_path, messages)
    return {"ok": True, "request": request, "thread": messages}


def from_the_requester(db_path: str, ops: MsGraphOps, owed_id: str) -> list[str]:
    """The Graph ids of the requester's own messages in a handed row's thread up to its claim, the request first. The
    row may be delivered already: a workspace one release behind hands a rule over after its reply, naming only the
    row (``rule_record_stated``)."""
    from . import smd_owed
    from .handed_return import Refused

    conn = smd_owed._connect(db_path)
    try:
        row = conn.execute(
            "SELECT request_graph_id, conversation_id, claimed_at FROM smd_owed WHERE id = ? AND reason != ''",
            (owed_id,),
        ).fetchone()
    finally:
        conn.close()
    if row is None or not row["request_graph_id"] or not row["conversation_id"]:
        raise Refused("request_not_found", "the handed row names no request email in this mailbox")
    messages = thread(ops, str(row["conversation_id"]), _iso(str(row["claimed_at"] or "")))
    request = next((m for m in messages if m["graph_message_id"] == row["request_graph_id"]), None)
    if request is None or request["ours"]:
        raise Refused("request_not_found", "the request email is not in its thread")
    later = [m for m in messages if m is not request and m["sender"] == request["sender"]]
    return [m["graph_message_id"] for m in (request, *later)]


def _with_files(m: dict[str, Any]) -> None:
    """Graph's attachment list on the message, as the workspace takes it: its files (``attachments``, as the
    firm-answer read lists them), those that are not files by name and kind (``attachments_skipped``), or
    ``attachments_unread`` when Graph gave no list, never an empty one that reads as "no files"."""
    from .firm_answer import file_entry, skipped_entry

    m.pop("has_attachments", None)
    listed = m.pop("graph_attachments", None)
    if not isinstance(listed, list):
        m["attachments_unread"] = True
        return
    m["attachments"] = [e for a in listed if (e := file_entry(a)) is not None]
    m["attachments_skipped"] = [e for a in listed if (e := skipped_entry(a)) is not None]


def _iso(stamp: str) -> str:
    """The row's ``...SSS Z`` stamp as Graph writes ``receivedDateTime`` (seconds, ``Z``); "" stays ""."""
    return f"{stamp[:19]}Z" if len(stamp) >= 19 else ""


def by_conversation(conn: sqlite3.Connection, conversation_id: str) -> list[sqlite3.Row]:
    return conn.execute(
        "SELECT id, created_at, claimed_at, taker FROM smd_owed WHERE conversation_id = ? AND reason != '' "
        "AND closed_at IS NULL",
        (conversation_id,),
    ).fetchall()


__all__ = ["SELECT", "by_conversation", "fill", "from_the_requester", "mail", "resolver", "thread"]
