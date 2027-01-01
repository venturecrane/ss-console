"""Task outcomes for the Operator help review, counts-shaped (ss-console#3423, increment 3).

WHY A VERB. The help review (the initiation plugin's ``operator_help_signals``
with ``scope: "review"``) asks one question of the task ledgers: in the last
week, which requests ended HELD or FAILED, on which kind of work, and for what class of
hold. Those ledgers live in the audit file this broker owns; the agent process
cannot open it, which is why increment 2 of the help pointer read no task state
at all (``help_state.py``, "TASK STATE IS NOT READ"). This verb is the narrow
read that closes that gap.

WHAT IT RETURNS, AND WHAT IT NEVER DOES. One row per held or failed task updated
inside the window: its kind of work, its state, its hold class (the firm-safe token from
``hold_class.classify``, or ``task_for_workspace`` for a task waiting on its kind's
proof, the same reason prefix ``request_cards._HOLD_SQL`` reads), and its
``request_ref`` (the request email's internet message id, so the review can
count distinct requesters by joining the agent's own request index). Never a
matter, a reason's text, an amount or a document. The plugin turns the rows
into counts before anything reaches a model.

READ-ONLY, a fresh ``mode=ro`` connection per call, one fixed statement per
kind of work (no table name is ever composed from input). A kind of work whose table does not
exist is a kind of work this seat does not run, not an error. A ledger that cannot be
opened RAISES, so the caller reports "could not look" instead of "nothing held".
"""

from __future__ import annotations

import sqlite3
from datetime import datetime, timedelta, timezone
from typing import Any

from . import hold_class
from .broker_context import BrokerContext
from .work_kind_take import WAITING_PREFIXES

VERB = "help_task_signals"
DEFAULT_WINDOW_DAYS = 7
MAX_WINDOW_DAYS = 30
#: A hold waiting on its kind's proof (``lane_proofs``), not a hold class.
WORK_KIND_UNPROVEN = "task_for_workspace"

#: One fixed statement per kind of work, written out whole.
_SQL: dict[str, str] = {
    "demand": (
        "SELECT state, reason, request_ref FROM demand_tasks WHERE substr(updated_at,1,19) >= ?"
        " AND (state IN ('held','failed') OR (reason LIKE 'task_for_workspace:%' OR reason LIKE 'lane_unproven:%'))"
    ),
    "drafting": (
        "SELECT state, reason, request_ref FROM drafting_tasks WHERE substr(updated_at,1,19) >= ?"
        " AND (state IN ('held','failed') OR (reason LIKE 'task_for_workspace:%' OR reason LIKE 'lane_unproven:%'))"
    ),
    "litigation": (
        "SELECT state, reason, request_ref FROM litigation_tasks WHERE substr(updated_at,1,19) >= ?"
        " AND (state IN ('held','failed') OR (reason LIKE 'task_for_workspace:%' OR reason LIKE 'lane_unproven:%'))"
    ),
    "medchron": (
        "SELECT state, reason, request_ref FROM medchron_tasks WHERE substr(updated_at,1,19) >= ?"
        " AND (state IN ('held','failed') OR (reason LIKE 'task_for_workspace:%' OR reason LIKE 'lane_unproven:%'))"
    ),
    "negotiation": (
        "SELECT state, reason, request_ref FROM negotiation_tasks WHERE substr(updated_at,1,19) >= ?"
        " AND (state IN ('held','failed') OR (reason LIKE 'task_for_workspace:%' OR reason LIKE 'lane_unproven:%'))"
    ),
    "library_setup": (
        "SELECT state, reason, request_ref FROM library_setup_tasks WHERE substr(updated_at,1,19) >= ?"
        " AND (state IN ('held','failed') OR (reason LIKE 'task_for_workspace:%' OR reason LIKE 'lane_unproven:%'))"
    ),
}
WORK_KINDS: tuple[str, ...] = tuple(_SQL)


def _window(request: dict[str, Any]) -> int:
    raw = request.get("days", DEFAULT_WINDOW_DAYS)
    if isinstance(raw, bool) or not isinstance(raw, int):
        return DEFAULT_WINDOW_DAYS
    return max(1, min(MAX_WINDOW_DAYS, raw))


def _class_of(work_kind: str, state: object, reason: object) -> str | None:
    text = str(reason or "")
    if text.startswith(tuple(p.strip() for p in WAITING_PREFIXES)):
        return WORK_KIND_UNPROVEN
    if state == "held":
        return hold_class.classify(work_kind, text)[0]
    return None


def read_rows(audit_db_path: str | None, *, days: int, now: datetime | None = None) -> dict[str, Any]:
    """The rows and the kinds read. Raises when the ledger cannot be read."""
    if not audit_db_path:
        raise ValueError("help_task_signals: no audit ledger is configured on this seat")
    moment = now or datetime.now(timezone.utc)
    horizon = (moment - timedelta(days=days)).strftime("%Y-%m-%dT%H:%M:%S")
    conn = sqlite3.connect(f"file:{audit_db_path}?mode=ro", uri=True, timeout=5)
    try:
        conn.execute("PRAGMA busy_timeout=2000")
        rows: list[dict[str, Any]] = []
        work_kinds_read: list[str] = []
        for work_kind, sql in _SQL.items():
            try:
                found = conn.execute(sql, (horizon,)).fetchall()
            except sqlite3.OperationalError as exc:
                if "no such table" in str(exc):
                    continue
                raise
            work_kinds_read.append(work_kind)
            for state, reason, ref in found:
                rows.append(
                    {
                        "work_kind": work_kind,
                        "state": state if state in ("held", "failed") else "held",
                        "hold_class": _class_of(work_kind, state, reason),
                        "request_ref": ref if isinstance(ref, str) and ref else None,
                    }
                )
        return {"window_days": days, "lanes_read": work_kinds_read, "rows": rows}
    finally:
        conn.close()


def help_task_signals(
    broker: BrokerContext, _action: str, request: dict[str, Any], _pid: int, _uid: int | None
) -> dict[str, Any]:
    return {"ok": True, **read_rows(broker.audit_db_path, days=_window(request))}


__all__ = [
    "DEFAULT_WINDOW_DAYS",
    "WORK_KINDS",
    "WORK_KIND_UNPROVEN",
    "MAX_WINDOW_DAYS",
    "VERB",
    "help_task_signals",
    "read_rows",
]
