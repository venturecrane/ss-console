"""A failed redo blocks another redo of the same chronology until SMD marks it handled.

WHY (2026-12-03, the bug review of the redo). A failed redo freed its delivered
task for another at once, so a redo that failed for a reason nobody had looked at
could be followed by a second paying the same way. Now a failed redo counts as in
flight (``medchron_redo.in_flight``) until SMD names it handled: root's redo
submit carries ``redo.handled`` (``redo_form --handled <task id>``), each id a
failed redo of the same delivered task, and the queued redo records the mark here
with who asked and why. A check-only submit (``redo.check_only``) excuses the
named ids without recording anything.
"""

from __future__ import annotations

from typing import Any

CREATE_SQL = (
    "CREATE TABLE IF NOT EXISTS medchron_redo_handled ("
    "task_id TEXT PRIMARY KEY, "
    "redo_of TEXT NOT NULL, "
    "handled_by TEXT NOT NULL, "
    "why TEXT NOT NULL, "
    "for_task TEXT NOT NULL"
    ")"
)


def ensure(conn: Any) -> None:
    conn.execute(CREATE_SQL)


def handled_ids(conn: Any) -> set[str]:
    """Every failed redo SMD has marked handled."""
    ensure(conn)
    return {str(r[0]) for r in conn.execute("SELECT task_id FROM medchron_redo_handled").fetchall()}


def refusal(ledger: Any, old: str, named: list[str]) -> str | None:
    """None when every id in ``named`` is a failed redo of ``old``; the refusal otherwise."""
    for task_id in named:
        row = ledger.read(task_id) or {}
        if row.get("redo_of") != old or row.get("state") != "failed":
            return (
                f"redo_refused:bad_handled: task {task_id} is not a failed redo of task {old}; only a failed redo of "
                "the same chronology is marked handled; nothing was queued"
            )
    return None


def record(ledger: Any, redo: dict[str, Any], for_task: str) -> None:
    """Keep SMD's handled mark for each id ``redo.handled`` names."""
    if not redo.get("handled"):
        return
    conn = ledger._connect()
    try:
        ensure(conn)
        for task_id in redo["handled"]:
            conn.execute(
                "INSERT OR IGNORE INTO medchron_redo_handled (task_id, redo_of, handled_by, why, for_task) "
                "VALUES (?,?,?,?,?)",
                (str(task_id), str(redo["of"]), str(redo["by"]), str(redo["why"]), str(for_task)),
            )
        conn.commit()
    finally:
        conn.close()


__all__ = ["CREATE_SQL", "ensure", "handled_ids", "record", "refusal"]
