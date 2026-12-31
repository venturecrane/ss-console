"""The event ledger: append and ordered read. Rows cannot be updated or deleted (triggers in schema.py).

The event names are a closed set. tests/test_store.py holds it equal to the
scenario table's vocabulary, so the runner cannot emit a name the table lacks.
"""

from __future__ import annotations

import json
import sqlite3
from typing import Any

EVENT_TYPES: frozenset[str] = frozenset(
    {
        "submitted",
        "recovered",
        "claimed",
        "requeued",
        "kind_version_moved",
        "step_committed",
        "step_reused",
        "step_retry",
        "step_timed_out",
        "check_failed",
        "question_asked",
        "answered",
        "cost_limit_reached",
        "cost_yes",
        "cost_no",
        "approval_requested",
        "approved",
        "refused",
        "wait_expired",
        "wait_cancelled",
        "help_requested",
        "second_cleared",
        "second_declined",
        "help_cleared",
        "step_in_started",
        "step_in_result",
        "help_expired",
        "effect_staged",
        "effect_held",
        "effect_released",
        "effect_cancelled",
        "effect_sent",
        "effect_raised",
        "effect_confirmed",
        "effect_unknown",
        "readback_mismatch",
        "response_sent",
        "stop_requested",
        "paused_for_release",
        "step_deferred",
        "rerun_held",
        "rerun_applied",
        "rerun_started",
        "signal_stored",
        "signal_ignored",
        "signal_duplicate",
        "signal_conflict",
        "finished",
        "could_not",
        "stopped",
    }
)


class UnknownEvent(ValueError):
    pass


def append(
    conn: sqlite3.Connection, task_id: int | None, event: str, at: float, data: dict[str, Any] | None = None
) -> int:
    """Append one event inside the caller's transaction; returns its id."""
    if event not in EVENT_TYPES:
        raise UnknownEvent(event)
    cur = conn.execute(
        "INSERT INTO events (job_id, type, at, data_json) VALUES (?, ?, ?, ?)",
        (task_id, event, at, json.dumps(data, sort_keys=True) if data is not None else None),
    )
    return int(cur.lastrowid or 0)


def read(conn: sqlite3.Connection, task_id: int) -> list[dict[str, Any]]:
    rows = conn.execute(
        "SELECT id, type, at, data_json FROM events WHERE job_id = ? ORDER BY id", (task_id,)
    ).fetchall()
    return [
        {"id": r[0], "type": r[1], "at": r[2], "data": json.loads(r[3]) if r[3] is not None else None} for r in rows
    ]


def types(conn: sqlite3.Connection, task_id: int) -> list[str]:
    return [r[0] for r in conn.execute("SELECT type FROM events WHERE job_id = ? ORDER BY id", (task_id,))]
