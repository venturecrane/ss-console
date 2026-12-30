"""Which requests a reply answered, read from the audit ledger for the request cards
(``shared/request_cards.py``): the replies the Operator sent or held per request,
and the requests a reply the broker sent itself answered.

Stdlib only; read-only queries on the connection it is handed.
"""

from __future__ import annotations

import sqlite3


def reply_rows(conn: sqlite3.Connection, horizon: str) -> list[dict]:
    rows = conn.execute(
        "SELECT ts, action_type, matter_ref,"
        " json_extract(metadata,'$.in_reply_to') AS in_reply_to,"
        " json_extract(metadata,'$.message_id') AS message_id,"
        " json_extract(metadata,'$.session_id') AS session_id,"
        " json_extract(metadata,'$.held_for_release') AS held_for_release,"
        " json_extract(metadata,'$.sent_message_id') AS sent_message_id,"
        " json_extract(metadata,'$.recipient') AS recipient,"
        " json_extract(metadata,'$.could_not') AS could_not"
        " FROM audit_log"
        " WHERE action_type IN ('REPLY_SENT', 'REPLY_HELD', 'REPLY_FAILED')"
        " AND substr(ts,1,19) >= ?"
        " ORDER BY ts, id",
        (horizon,),
    ).fetchall()
    keys = (
        "ts",
        "action_type",
        "matter_ref",
        "in_reply_to",
        "message_id",
        "session_id",
        "hfr",
        "sent_message_id",
        "recipient",
        "could_not",
    )
    return [dict(zip(keys, row, strict=True)) for row in rows]


def queued_for_release(replies: list[dict], message_id: str) -> bool:
    """Whether a reply to this request is held and queued for automatic release."""
    return any(
        row["message_id"] == message_id
        and row["action_type"] == "REPLY_HELD"
        and row["hfr"] in (1, True)
        for row in replies
    )


def by_request(replies: list[dict]) -> tuple[dict[str, list[dict]], set[str]]:
    """The sent replies per request answered (``in_reply_to``), and the requests
    with a reply held or failed."""
    sent_by_vid: dict[str, list[dict]] = {}
    held_vids: set[str] = set()
    for row in replies:
        if row["action_type"] == "REPLY_SENT":
            if isinstance(row["in_reply_to"], str) and row["in_reply_to"]:
                sent_by_vid.setdefault(row["in_reply_to"], []).append(row)
        elif isinstance(row["message_id"], str) and row["message_id"]:
            # A hold queued for automatic release is still on its way. Any other
            # hold or failure already told SMD through the shortfall alert, but
            # that alert is a person: the request still goes to the workspace
            # (its no_reply card is marked held, and is never POSTed).
            if row["action_type"] == "REPLY_HELD" and row["hfr"] in (1, True):
                continue
            held_vids.add(row["message_id"])
    return sent_by_vid, held_vids


def broker_answered(conn: sqlite3.Connection, horizon: str) -> set[str]:
    """The requests a reply the BROKER put on the wire answered, whoever wrote it.
    It writes ``CONFIRM_SEND_DISPATCHED`` naming the email answered
    (``in_reply_to``) for its own bound reply (``workspace_broker/reply_binding.py``:
    a job's reply, an SMD note sent by hand; a hand answer read as no reply on
    2026-12-15) and for the Operator's (``msgraph_reply``), whose ``REPLY_SENT``
    the seat writes a moment later, and never if it dies in between. Not a reply about
    drafting cost to an email that asks for more (``drafting_usage_verbs.py``, its binding
    ``drafting_usage:``): the rest of that email is still owed."""
    rows = conn.execute(
        "SELECT json_extract(metadata,'$.in_reply_to') FROM audit_log"
        " WHERE action_type = 'CONFIRM_SEND_DISPATCHED'"
        " AND json_extract(metadata,'$.verb') IN ('msgraph_reply_bound', 'msgraph_reply')"
        " AND json_extract(metadata,'$.outcome') = 'sent'"
        " AND coalesce(json_extract(metadata,'$.reply_binding'),'') NOT LIKE 'drafting_usage:%'"
        " AND substr(ts,1,19) >= ?",
        (horizon,),
    ).fetchall()
    return {r[0] for r in rows if isinstance(r[0], str) and r[0]}


def thread_matters(
    conn: sqlite3.Connection, requests: list[dict], wanted: set[str]
) -> dict[str, str]:
    """Per ``wanted`` request (its vendor id), the one matter the Operator's sent
    replies in the same email thread named (their ``matter_ref``, the connector
    id the reply's own turn settled). A thread whose replies name two matters,
    or none, gives no matter: it is left empty, never guessed. The thread is the
    request index's ``thread_ref``; a request with none has no thread to read."""
    thread_of = {
        str(r["vendor_message_id"]): str(r.get("thread_ref") or "")
        for r in requests
        if r.get("vendor_message_id")
    }
    found: dict[str, str] = {}
    for vid in sorted(wanted):
        thread = thread_of.get(vid, "")
        siblings = sorted(v for v, t in thread_of.items() if thread and t == thread)
        if not siblings:
            continue
        marks = ",".join("?" * len(siblings))
        rows = conn.execute(
            "SELECT DISTINCT matter_ref FROM audit_log WHERE action_type = 'REPLY_SENT'"
            f" AND json_extract(metadata,'$.in_reply_to') IN ({marks})"
            " AND matter_ref IS NOT NULL AND matter_ref != ''",
            siblings,
        ).fetchall()
        if len(rows) == 1:
            found[vid] = str(rows[0][0])
    return found


__all__ = ["broker_answered", "by_request", "queued_for_release", "reply_rows", "thread_matters"]
