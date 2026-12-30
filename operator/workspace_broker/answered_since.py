"""Whether a reply went out in a hand-over row's thread after the workspace claimed the row.

Code never judges whether a request was answered: the job runner's agent does, from the thread it reads at the
claim (handover_mail.py lays out the request and every message of its conversation up to the claim, the ones
this mailbox sent included). What the agent could not have seen is a reply sent AFTER the claim, while it
worked (a person at SMD answering by hand, 2026-12-15). The workspace's finish asks before it files or sends
anything (``handover_return.answered``); a reply found there means the work is read again with that reply in
its thread, never filed beside it, and never that code closes the row.

The source of truth is the mailbox (:func:`in_mailbox`): every message the Operator's mailbox sent in the row's
email conversation after the claim counts, by whatever path it went (a hand reply, a reply sent before this
check existed and so recorded without the email it answered, one reply covering two emails of the thread).
Three kinds never count, each known by the sent message's own ids:

* the Operator's "Let me look into that" promise (a ``REPLY_SENT`` row stamped ``could_not`` ``looking_into``,
  its ``sent_message_id``): that reply is what opened a could_not_reply row, not an answer;
* the row's own delivery reply (a bound reply whose binding is ``handover_job:<row>:...``);
* a reply about drafting cost to an email that asks for more (:data:`COST_KIND`): the rest is still owed.

Before the mailbox is read the audit log is (:func:`since_claim`): a reply the seat recorded against an email of
the row's conversation answers at once, with no Graph call. A reply it does not find there is looked for in the
mailbox all the same; a mailbox that cannot be read is no answer (the caller files and sends nothing).

The emails of a row's conversation are its own and those of every hand-over row the seat recorded in the same
conversation (``smd_owed.conversation_id``, handover_mail ``fill``).

Stdlib only. Ids and codes only (Law 15).
"""

from __future__ import annotations

import json
import sqlite3
from typing import Any

#: The ``could_not`` stamp of a reply that promised an answer; it is never the answer.
PROMISE = "looking_into"
#: The broker's own bound-reply verb (``reply_binding.reply_verb``).
BOUND_VERB = "msgraph_reply_bound"
#: The reply-binding kind of a hand-over row's own delivery reply (handover_return ``deliver``).
OWN_KIND = "handover_job"
#: The binding of a reply that answers only an email's question about drafting cost (drafting_usage_verbs.py).
COST_KIND = "drafting_usage"


def _ids(row: Any) -> set[str]:
    keys = row.keys() if hasattr(row, "keys") else row
    return {str(row[k] or "").strip() for k in ("request_ref", "request_graph_id") if k in keys} - {""}


def _conversation(row: Any) -> str:
    keys = row.keys() if hasattr(row, "keys") else row
    return str(row["conversation_id"] or "") if "conversation_id" in keys else ""


def targets(conn: sqlite3.Connection, row: Any) -> frozenset[str]:
    """The ids of every email of ``row``'s conversation the seat holds a hand-over row for, its own included."""
    found = _ids(row)
    conversation = _conversation(row)
    if conversation:
        for other in conn.execute(
            "SELECT request_ref, request_graph_id FROM smd_owed WHERE conversation_id = ? AND reason != ''",
            (conversation,),
        ).fetchall():
            found |= _ids(other)
    return frozenset(found)


def answer(action_type: str, meta: dict[str, Any], row: Any, emails: frozenset[str]) -> bool:
    """Whether one audit row is a reply in ``row``'s thread (``emails``: :func:`targets`)."""
    if action_type == "REPLY_SENT":
        if meta.get("could_not") == PROMISE:
            return False
        return bool({str(meta.get("in_reply_to") or ""), str(meta.get("message_id") or "")} & emails)
    if action_type != "CONFIRM_SEND_DISPATCHED" or meta.get("verb") != BOUND_VERB or meta.get("outcome") != "sent":
        return False
    if str(meta.get("reply_binding") or "").startswith((f"{OWN_KIND}:{row['id']}:", f"{COST_KIND}:")):
        return False
    conversation = _conversation(row)
    return str(meta.get("in_reply_to") or "") in emails or bool(
        conversation and str(meta.get("conversation_id") or "") == conversation
    )


def since_claim(conn: sqlite3.Connection, row: Any) -> bool:
    """Whether a reply went out in hand-over ``row``'s thread after its claim (``claimed_at``). Raises
    ``sqlite3.Error`` when the ledger cannot be read: the caller refuses, and nothing is filed or sent."""
    since = str(row["claimed_at"] or "")
    if not since:
        return False
    emails = targets(conn, row)
    rows = conn.execute(
        "SELECT action_type, metadata FROM audit_log WHERE ts > ? AND action_type IN "
        "('REPLY_SENT', 'CONFIRM_SEND_DISPATCHED') ORDER BY ts",
        (since,),
    ).fetchall()
    for action_type, raw in rows:
        try:
            meta = json.loads(raw or "{}")
        except ValueError:
            continue
        if isinstance(meta, dict) and answer(action_type, meta, row, emails):
            return True
    return False


def ignored(conn: sqlite3.Connection, row: Any) -> frozenset[str]:
    """The ids of sent messages that never answer ``row``: the Operator's look-into promises, the row's own delivery
    reply and a reply about drafting cost alone (module doc), as the audit log recorded them since the row opened."""
    own = (f"{OWN_KIND}:{row['id']}:", f"{COST_KIND}:")
    found: set[str] = set()
    for action_type, raw in conn.execute(
        "SELECT action_type, metadata FROM audit_log WHERE ts >= ? AND action_type IN "
        "('REPLY_SENT', 'CONFIRM_SEND_DISPATCHED')",
        (str(row["created_at"] or ""),),
    ).fetchall():
        try:
            meta = json.loads(raw or "{}")
        except ValueError:
            continue
        if not isinstance(meta, dict):
            continue
        if action_type == "REPLY_SENT" and meta.get("could_not") == PROMISE:
            found.add(str(meta.get("sent_message_id") or ""))
        elif action_type == "CONFIRM_SEND_DISPATCHED" and str(meta.get("reply_binding") or "").startswith(own):
            found |= {str(meta.get("graph_message_id") or ""), str(meta.get("vendor_message_id") or "")}
    return frozenset(found - {""})


def in_mailbox(conn: sqlite3.Connection, row: Any, ops: Any) -> bool:
    """Whether the Operator's mailbox sent a message in ``row``'s email conversation after its claim that is not
    one of :func:`ignored`. Raises when the mailbox or the ledger cannot be read."""
    from . import handover_mail

    since = handover_mail._iso(str(row["claimed_at"] or ""))
    conversation = _conversation(row)
    if not since or not conversation:
        raise LookupError("the row's conversation or claim is not recorded")
    me = ops.mailbox().strip().lower()
    skip = ignored(conn, row)
    for m in handover_mail.thread(ops, conversation, ""):
        if m["sender"] != me or m["received_at"] <= since:
            continue
        if not {m["graph_message_id"], m.get("internet_message_id") or ""} & skip:
            return True
    return False


def _could_not_sent(conn: sqlite3.Connection, since: str) -> frozenset[str]:
    """The ids of every reply the Operator sent since ``since`` that told the person it could not, or "Let me look
    into that" (a ``REPLY_SENT`` row stamped ``could_not``, any code): such a reply never answers anyone."""
    found: set[str] = set()
    for (raw,) in conn.execute(
        "SELECT metadata FROM audit_log WHERE ts >= ? AND action_type = 'REPLY_SENT'", (since[:19],)
    ).fetchall():
        try:
            meta = json.loads(raw or "{}")
        except ValueError:
            continue
        if isinstance(meta, dict) and meta.get("could_not"):
            found |= {str(meta.get("sent_message_id") or ""), str(meta.get("message_id") or "")}
    return frozenset(found - {""})


def sent_in_thread(conn: sqlite3.Connection, row: Any, ops: Any, message_id: str) -> bool:
    """Whether ``message_id`` (its Graph id or its RFC 5322 id) is a message the Operator's mailbox sent in the
    row's email conversation after the row's own request email, and is not a reply stamped could-not or "Let me
    look into that" (:func:`_could_not_sent`). A hand-sent reply has no audit row and counts. Whether it answers
    the request is the workspace's judgment; this confirms only the fact. Raises when the mailbox or the ledger
    cannot be read, or the request email is not in the thread."""
    from . import handover_mail

    conversation = str(row["conversation_id"] or "")
    if not conversation:
        raise LookupError("the conversation is not recorded")
    me = ops.mailbox().strip().lower()
    messages = handover_mail.thread(ops, conversation, "")
    ref = {str(row["request_graph_id"] or ""), str(row["request_ref"] or "")} - {""}
    asked = [m for m in messages if {m["graph_message_id"], m["internet_message_id"]} & ref]
    if not asked:
        raise LookupError("the request email is not in its thread")
    since = asked[0]["received_at"]
    for m in messages:
        if message_id in (m["graph_message_id"], m["internet_message_id"]):
            ids = {m["graph_message_id"], m["internet_message_id"]} - {""}
            return m["sender"] == me and m["received_at"] > since and not (ids & _could_not_sent(conn, since))
    return False


__all__ = [
    "BOUND_VERB",
    "OWN_KIND",
    "PROMISE",
    "answer",
    "ignored",
    "in_mailbox",
    "sent_in_thread",
    "since_claim",
    "targets",
]
