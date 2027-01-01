"""What one stored row says to the open read (``smd_owed.open_items``): a handed request that ended, the task an
owed item is for, and a delivered task with a served set still owed. Reads only; opens nothing."""

from __future__ import annotations

import json
import sqlite3
from datetime import datetime, timedelta, timezone
from typing import Any

from records_contract import both_names

#: How long a finished handed request is told to the hourly check: longer than it lists any request (``request_horizon_hours``).
FINISHED_DAYS = 30
#: A delivery with words is finished once its reply has gone; one with none (a quiet ending) when its row closed.
_FINISHED_SQL = (
    "SELECT o.request_ref, MAX(o.closed_at), MAX(o.request_graph_id) FROM smd_owed o JOIN handed_deliveries d ON d.owed_id = o.id "
    "WHERE o.closed_at >= ? AND o.request_ref != '' "
    "AND (d.reply_sent_at IS NOT NULL OR (o.closed_why NOT IN (?, ?) AND d.text = '')) GROUP BY o.request_ref"
)


def finished(conn: sqlite3.Connection) -> dict[str, str]:
    """Each email of the last :data:`FINISHED_DAYS` days whose handed request the firm's workspace ended, and when, under
    each id it has: the triage's could-not lines name an email by the mailbox's own."""
    since = (datetime.now(timezone.utc) - timedelta(days=FINISHED_DAYS)).strftime("%Y-%m-%dT%H:%M:%SZ")
    marks = (since, *both_names.spellings("handed_delivered"))
    return {ref: r[1] for r in conn.execute(_FINISHED_SQL, marks) for ref in (r[0], r[2]) if ref}


def refs(rows: list[dict[str, Any]]) -> set[str]:
    """Every id the emails of ``rows`` are under."""
    return {str(r[k]) for r in rows for k in ("request_ref", "request_graph_id") if r.get(k)}


def ended_task(envelope_json: Any) -> str:
    """The task a row stands for; "" when its envelope is unreadable, so it is never taken as delivered."""
    return str(both_names.read_text(envelope_json).get("task_id") or "")


def task(row: sqlite3.Row) -> dict[str, Any]:
    return {
        "id": row["id"],
        "state": row["state"],
        "matter_number": row["matter_number"],
        "message_ref": row["request_ref"],
        "delivery_json": row["delivery_json"],
    }


def owes_a_set(row: sqlite3.Row) -> bool:
    try:
        sets = (json.loads(row["delivery_json"] or "{}") or {}).get("served_sets") or []
    except ValueError:
        return True  # unreadable: listed, never silently dropped
    return any(isinstance(s, dict) and (s.get("status") != "filed" or s.get("told") is not True) for s in sets)
