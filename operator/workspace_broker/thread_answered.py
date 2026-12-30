"""Whether a job's thread already holds a reply sent after the job finished.

WHY (A&P, 2026-11-06). A drafting job's completion reply went out as an SMD
hand release (``shared.matter_file_review``), a plain reply outside the bound
reply binding (``reply_binding.py``), so the job's claim was never taken and its
``reply_sent_at`` stayed empty. A ``jobs rewake`` would then have sent the
code-written completion a SECOND time. The claim cannot see a reply it never
took; the mailbox can. Anything this mailbox sent in the job's thread after the
job's last state change (its finish) is an answer the binding did not make, so
the job's reply is refused and a person decides.

Its own module so the binding (which refuses at bind and at send) and the
runner's status read (``hand_reply.thread_status``) share one rule.
"""

from __future__ import annotations

import sqlite3
from typing import Any

from . import msgraph_lookup
from .answered_since import COST_KIND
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
    """The refusal sentence when job ``ident``'s thread holds a reply this
    mailbox sent after the job finished, else "". An SMD note is SMD's own
    words, recorded once, and never checked here.

    A hand-over of a request nothing answered (``since_request``) is refused only by
    a message that answered ``email``, that request's own Graph id, or that this
    broker cannot place (:func:`_answers`): two emails in one conversation are two
    requests, and an answer to one used to refuse the other's for good (2026-12-16)."""
    finished = str((row or {}).get("updated_at") or "")
    if kind == "note_job" or not finished:
        return ""
    if (row or {}).get("since_request"):
        if not _answers(ops, db_path, conversation_id, finished, email):
            return ""
    elif not answered_after(ops, db_path, conversation_id, finished):
        return ""
    return (
        f"{noun} job {ident}'s thread already holds a reply sent from this mailbox after the job finished "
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


def about_cost(db_path: str) -> frozenset[str]:
    """The sent message ids of the replies about drafting cost alone, to emails that ask for more: they answer nothing
    else. None of them when the ledger cannot be read, so each then counts as an answer."""
    try:
        conn = sqlite3.connect(f"file:{db_path}?mode=ro", uri=True, timeout=5.0)
        try:
            rows = conn.execute(
                "SELECT json_extract(metadata,'$.graph_message_id') FROM audit_log "
                "WHERE action_type = 'CONFIRM_SEND_DISPATCHED' AND json_extract(metadata,'$.reply_binding') LIKE ?",
                (f"{COST_KIND}:%",),
            ).fetchall()
        finally:
            conn.close()
    except sqlite3.Error:
        return frozenset()
    return frozenset(str(r[0]) for r in rows if r[0])


def answered_after(ops: MsGraphOps, db_path: str, conversation_id: str, since: str) -> bool:
    """Whether this mailbox sent anything in the conversation at or after ``since`` beside a reply about drafting cost
    alone. What cannot be told counts as sent, as in ``msgraph_lookup.sent_in_conversation_since``."""
    sent = msgraph_lookup.sent_ids_in_conversation_since(ops, conversation_id, since)
    return sent is None or bool(sent and sent - about_cost(db_path))


def _answered(db_path: str) -> frozenset[str]:
    """Every email this broker's record says a confirmed reply went to, one about drafting cost alone apart."""
    conn = sqlite3.connect(f"file:{db_path}?mode=ro", uri=True, timeout=5.0)
    try:
        rows = conn.execute(
            "SELECT DISTINCT json_extract(metadata,'$.in_reply_to') FROM audit_log "
            "WHERE action_type = 'CONFIRM_SEND_DISPATCHED' AND json_extract(metadata,'$.outcome') = 'sent' "
            "AND coalesce(json_extract(metadata,'$.reply_binding'),'') NOT LIKE ?",
            (f"{COST_KIND}:%",),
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
    if sent is None:
        return True
    sent -= about_cost(db_path)
    others = {placed.get(m, "") for m in sent}
    return not others <= msgraph_lookup.ids_in_conversation(ops, conversation_id)


def since_request(row: dict[str, Any] | None, received_at: Any) -> dict[str, Any] | None:
    """``row`` counted from its request email's arrival when it says so (``since_request``: a hand-over
    of a request nothing answered, ``handover_return.HandoverLedger``), so any reply to that email since
    it arrived refuses this one. An unreadable arrival keeps the row's own time. Any other row is unchanged."""
    if not row or not row.get("since_request"):
        return row
    return {**row, "updated_at": str(received_at or "") or str(row.get("updated_at") or "")}


__all__ = [
    "about_cost",
    "after_finish",
    "answered_after",
    "answered_by_message",
    "say_what_each_answered",
    "since_request",
]
