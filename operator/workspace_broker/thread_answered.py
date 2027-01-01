"""Whether a task's thread already holds a reply sent after the task finished.

WHY (A&P, 2026-11-06). A drafting task's completion reply went out as an SMD
hand release (``shared.matter_file_review``), a plain reply outside the bound
reply binding (``reply_binding.py``), so the task's claim was never taken and its
``reply_sent_at`` stayed empty. A ``jobs rewake`` would then have sent the
code-written completion a SECOND time. The claim cannot see a reply it never
took; the mailbox can. Anything this mailbox sent in the task's thread after the
task's last state change (its finish) is an answer the binding did not make, so
the task's reply is refused and a person decides.

Its own module so the binding (which refuses at bind and at send) and the
runner's status read (``hand_reply.thread_status``) share one rule.
"""

from __future__ import annotations

import sqlite3
from typing import Any

from . import msgraph_lookup
from .msgraph_ops import MsGraphOps


def after_finish(
    ops: MsGraphOps,
    noun: str,
    kind: str,
    ident: str,
    row: dict[str, Any] | None,
    conversation_id: str,
    *,
    email: str = "",
    db_path: str = "",
) -> str:
    """The refusal sentence when task ``ident``'s thread holds a reply this
    mailbox sent after the task finished, else "". An SMD note is SMD's own
    words, recorded once, and never checked here.

    A handed request of a request nothing answered (``since_request``) is refused only by
    a message that answered ``email``, that request's own Graph id, or that this
    broker cannot place (:func:`_answers`): two emails in one conversation are two
    requests, and an answer to one used to refuse the other's for good (2026-12-16)."""
    finished = str((row or {}).get("updated_at") or "")
    if kind == "note_task" or not finished:
        return ""
    if (row or {}).get("since_request"):
        if not _answers(ops, db_path, conversation_id, finished, email):
            return ""
    elif not msgraph_lookup.sent_in_conversation_since(ops, conversation_id, finished):
        return ""
    return (
        f"{noun} task {ident}'s thread already holds a reply sent from this mailbox after the task finished "
        "(an SMD hand reply counts); a second completion reply is refused and nothing was sent."
    )


def answered_by_message(db_path: str) -> dict[str, str]:
    """Sent message id -> the email it answered, for every reply this broker put on the wire and found
    in Sent Items. Raises ``sqlite3.Error`` when the ledger cannot be read."""
    conn = sqlite3.connect(f"file:{db_path}?mode=ro", uri=True, timeout=5.0)
    try:
        rows = conn.execute(
            "SELECT json_extract(metadata,'$.graph_message_id'), json_extract(metadata,'$.in_reply_to') "
            "FROM audit_log WHERE action_type = 'CONFIRM_SEND_DISPATCHED' "
            "AND json_extract(metadata,'$.outcome') = 'sent'"
        ).fetchall()
    finally:
        conn.close()
    return {str(sent): str(email) for sent, email in rows if sent and email}


def _answered(db_path: str) -> frozenset[str]:
    """Every email this broker's record says a confirmed reply went to."""
    conn = sqlite3.connect(f"file:{db_path}?mode=ro", uri=True, timeout=5.0)
    try:
        rows = conn.execute(
            "SELECT DISTINCT json_extract(metadata,'$.in_reply_to') FROM audit_log "
            "WHERE action_type = 'CONFIRM_SEND_DISPATCHED' AND json_extract(metadata,'$.outcome') = 'sent'"
        ).fetchall()
    finally:
        conn.close()
    return frozenset(str(r[0]) for r in rows if r[0])


def say_what_each_answered(db_path: str, messages: list[dict[str, Any]], *, ours: bool = False) -> None:
    """Put ``answers`` on each message this mailbox sent (every one, with ``ours``): the email it
    answered, "" when nothing says which. Left off altogether when the ledger cannot be read."""
    try:
        placed = answered_by_message(db_path)
    except sqlite3.Error:
        return
    for m in messages:
        if ours or m.get("ours") is True:
            m["answers"] = placed.get(str(m.get("graph_message_id") or ""), "")


def _answers(ops: MsGraphOps, db_path: str, conversation_id: str, since: str, email: str) -> bool:
    """Whether ``email`` has been answered since it arrived, as far as can be told.

    This broker writes the email each of its replies answered beside the message it
    became (``CONFIRM_SEND_DISPATCHED`` ``in_reply_to`` and ``graph_message_id``). Its
    own record of a reply to ``email`` settles it, in Sent Items yet or not. Otherwise
    every message sent in the thread must be placed on ANOTHER email that is in the
    thread now. One with no such row (Outlook, a reply from before the row said so, one
    it could not find in Sent Items), one whose email is no longer there under that id
    (Graph gives a message a new id when it is moved, so it may be this very one), and a
    thread or a ledger that could not be read all count as the answer: a refusal pages
    SMD, a second reply reaches the client. Whether the words of a reply to another
    email cover this one too is the workspace's to judge, which reads the thread."""
    try:
        placed = answered_by_message(db_path)
        if not email or email in _answered(db_path):
            return True
    except sqlite3.Error:
        return True
    sent = msgraph_lookup.sent_ids_in_conversation_since(ops, conversation_id, since)
    if not sent:
        return sent is None
    others = {placed.get(m, "") for m in sent}
    return not others <= msgraph_lookup.ids_in_conversation(ops, conversation_id)


def since_request(row: dict[str, Any] | None, received_at: Any) -> dict[str, Any] | None:
    """``row`` counted from its request email's arrival when it says so (``since_request``: a handed request
    of a request nothing answered, ``handover_return.HandedLedger``), so any reply to that email since
    it arrived refuses this one. An unreadable arrival keeps the row's own time. Any other row is unchanged."""
    if not row or not row.get("since_request"):
        return row
    return {**row, "updated_at": str(received_at or "") or str(row.get("updated_at") or "")}


__all__ = ["after_finish", "answered_by_message", "say_what_each_answered", "since_request"]
