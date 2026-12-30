"""The Record's two entries for a request the Document Deliverables System makes, written by the seat's own broker.

* ``TASK_STARTED``: the workspace claimed the request, once per row (:func:`started`, from ``handover_settle.claim``).
* ``TASK_FILED``: its documents are filed, each read back on its matter: one entry for each task they are for, with how
  many (:func:`filed`, from ``handover_return.deliver``). It says nothing of the reply, which REPLY_SENT and
  REPLY_FAILED record.

Each is written in the transaction that makes it true, so neither can be there without its claim or its filing. The other
way round it may be missing: these two are for the firm to read, so one that cannot be written never stops or delays the
request (:func:`_beside`). The fault is logged as every unwritten entry is, and the entry is left out. What must be on the
Record before it counts, the save and the email, has its own entries.

ONE PIECE OF WORK, ONE START. A row that names the seat task it came from (``job_id``) has its start in the Record from
that task's own ledger, so none is written here. No ledger writes the filing of a handed-over request. A Routine has no
row here at all: its own ledger writes both.

Ids, codes and counts only (Law 15). ``owed_id`` ties the two; ``skill_name`` is the kind of work's, as on a seat
task's own entries, and is what the portal words the line by. A kind that is not one of the seat's has none.
"""

from __future__ import annotations

import json
import logging
import sqlite3
from typing import Any, Callable

from . import handover, smd_owed
from .audit_ledger import append_in
from .work_kinds import LANE_SKILL

logger = logging.getLogger(__name__)

STARTED = "TASK_STARTED"
FILED = "TASK_FILED"


def _env(row: Any) -> dict[str, Any]:
    from .handover_return import _envelope

    return _envelope(row["envelope_json"])


def _one(values: list[str]) -> str:
    """The value they all share, else ""."""
    return values[0] if len(set(values)) == 1 else ""


def _kind(row: Any, env: dict[str, Any], tasks: list[dict[str, Any]]) -> str:
    """The kind of work the tasks share: each one's own, else what the stopped task or the row's kind says; "" for
    several, or for one that is not the seat's."""
    of_row = str(env.get("kind") or smd_owed._LANE.get(row["kind"], ""))
    kind = _one([str(t["lane"] or of_row) for t in tasks])
    return kind if kind in LANE_SKILL else ""


def _beside(conn: sqlite3.Connection, owed_id: str, write: Callable[[], None]) -> None:
    """``write`` inside the caller's transaction, undone alone when it fails. Raises only when SQLite ended the whole
    transaction itself (a full disk): what the caller had written went with it, so it must not go on to commit."""
    conn.execute("SAVEPOINT record")
    try:
        write()
    except Exception:  # noqa: BLE001 - whatever went wrong, the request goes on
        if not conn.in_transaction:
            raise
        conn.execute("ROLLBACK TO record")
        logger.exception("handover_record: the entry for %s was not written; the request goes on", owed_id)
    conn.execute("RELEASE record")


def _write(
    conn: sqlite3.Connection, action: str, row: Any, on: list[dict[str, Any]], env: dict[str, Any], **counts: Any
) -> None:
    kind, matter = _kind(row, env, on), _one([str(t["matter_id"] or "") for t in on])
    entry = {
        "action_type": action,
        "actor": "workspace-broker",
        "actor_role": "broker",
        "skill_name": LANE_SKILL.get(kind),
        "matter_ref": matter if smd_owed._MATTER_ID.match(matter) else None,  # an id, never a name kept as one
        "metadata": json.dumps(
            {"owed_id": row["id"], "work_kind": kind, **counts}, sort_keys=True, separators=(",", ":")
        ),
    }
    append_in(conn, entry)


def started(conn: sqlite3.Connection, db_path: str, row: Any) -> None:
    """The claim's entry, in its transaction. ``row`` is as it was before it: nothing on one already claimed, or no
    longer open and the workspace's."""
    from .handover_return import _tasks

    if row is None or row["claimed_at"] or row["closed_at"] is not None or row["taker"] != handover.TAKER_WORKSPACE:
        return

    def write() -> None:
        env = _env(row)
        if not env.get("job_id"):
            tasks = _tasks(db_path, env)
            _write(conn, STARTED, row, tasks, env, tasks=len(tasks))

    _beside(conn, row["id"], write)


def filed(conn: sqlite3.Connection, row: Any, tasks: list[dict[str, Any]], files: list[dict[str, Any]]) -> None:
    """The delivery's documents, in the delivery's transaction: one entry for each task that has one. A file that names
    no task is the only one's, or, on a row from before files named theirs, the whole request's."""

    def write() -> None:
        env = _env(row)
        by_id = {t["id"]: [t] for t in tasks}
        only = tasks[0]["id"] if len(tasks) == 1 else ""
        counts: dict[str, int] = {}
        for f in files:
            named = str(f.get("task") or "")
            task = named if named in by_id else only
            counts[task] = counts.get(task, 0) + 1
        for task, n in counts.items():
            _write(conn, FILED, row, by_id.get(task, tasks), env, files=n, **({"task": task} if task else {}))

    _beside(conn, row["id"], write)


__all__ = ["FILED", "STARTED", "filed", "started"]
