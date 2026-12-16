"""Which requests a reply answered, read from the audit ledger for the request cards
(``shared/request_cards.py``): the replies the Operator sent or held per request,
and the requests a reply the broker sent itself answered.

Stdlib only; read-only queries on the connection it is handed.
"""

from __future__ import annotations

import sqlite3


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
    """The requests a reply the BROKER sent answered: its bound reply
    (``workspace_broker/reply_binding.py``: a job's reply, an SMD note sent by
    hand) writes ``CONFIRM_SEND_DISPATCHED`` naming the email it answered
    (``in_reply_to``) and no ``REPLY_SENT``. Such a request was answered, so it
    is never carded or handed over as one nothing answered (2026-12-15: a hand
    answer read as no reply)."""
    rows = conn.execute(
        "SELECT json_extract(metadata,'$.in_reply_to') FROM audit_log"
        " WHERE action_type = 'CONFIRM_SEND_DISPATCHED'"
        " AND json_extract(metadata,'$.verb') = 'msgraph_reply_bound'"
        " AND json_extract(metadata,'$.outcome') = 'sent'"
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


__all__ = ["broker_answered", "by_request", "thread_matters"]
