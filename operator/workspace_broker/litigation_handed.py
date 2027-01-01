"""The litigation lists, deadlines reports and discovery breakdowns the firm's workspace makes (2026-12-25).

The request is its handed request row's (``smd_owed``, opened by ``task_intake``), which keeps each envelope the seat's
checks accepted, under an id of its own (``task_intake.SUBMITTED``). What each costs, the billing cycle's allowance and
the delivered count stay the litigation ledger's: the workspace's first record of a list's build opens one
``litigation_tasks`` row under that id (``LitigationLedger._early``), and every such row ends in the same transaction as
the handed request row, ``delivered`` when a document of that list was saved and ``failed`` any other way. Nothing else
moves its state (:func:`note`). A list no build was begun for has no such row.
"""

from __future__ import annotations

import json
import sqlite3
from collections.abc import Collection
from typing import Any

from records_contract import both_names

from . import delivered_wording, task_measures

#: The marker a build that did not finish leaves (document_deliverables/support/litigation_sitting.py): it holds no place in the
#: cycle's allowance.
STOPPED = "stopped"


def ref(block_id: str) -> str:
    """What such a row keeps as its request (the handed request row holds the email, which may ask for several lists)
    and as its scope, so that no other person's list is ever refused as already underway for it."""
    return f"handed:{block_id}"


def asked(conn: sqlite3.Connection, block_id: str) -> tuple[str, dict[str, Any]] | None:
    """(when it was asked, the envelope the checks accepted) of a list on an open row of the workspace's, else None."""
    from . import handed, task_intake

    if not conn.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='smd_owed'").fetchone():
        return None
    rows = conn.execute(
        "SELECT created_at, envelope_json FROM smd_owed WHERE taker = ? AND closed_at IS NULL "
        "AND instr(envelope_json, ?)",
        (handed.TAKER_WORKSPACE, block_id),
    )
    for row in rows:
        for block in task_intake.blocks(both_names.fields(json.loads(row["envelope_json"]))):
            if block["id"] == block_id:
                return row["created_at"], {k: v for k, v in block["envelope"].items() if k not in task_measures.STAMP}
    return None


def note(cur: sqlite3.Row, state: str, fields: dict[str, Any]) -> tuple[str, dict[str, Any]]:
    """A record of a handed list never moves its state: its request's ending does. Its cost never goes down, and once
    it has ended a cost is all a late record adds. Any other task's record is as given."""
    if not cur["handed"]:
        return state, fields
    if "cents" in fields:
        fields = {**fields, "cents": max(int(fields["cents"]), int(cur["cents"] or 0))}
    if cur["state"] != "running":
        fields = {k: v for k, v in fields.items() if k == "cents"}
    return str(cur["state"]), fields


def _built(conn: sqlite3.Connection, owed_id: str) -> list[sqlite3.Row]:
    """The ledger's row of each of the request's lists a build was begun for, in the order asked."""
    from . import task_intake

    if "handed" not in {r[1] for r in conn.execute("PRAGMA table_info(litigation_tasks)")}:
        return []  # this seat runs no litigation kind
    kept = conn.execute("SELECT envelope_json FROM smd_owed WHERE id = ?", (owed_id,)).fetchone()
    ids = [b["id"] for b in task_intake.blocks(task_intake._json(kept["envelope_json"]))] if kept else []
    rows = (conn.execute("SELECT * FROM litigation_tasks WHERE id = ? AND handed = 1", (i,)).fetchone() for i in ids)
    return [r for r in rows if r is not None]


def end(conn: sqlite3.Connection, owed_id: str, now: str, filed: Collection[str]) -> str:
    """Its lists' rows ended with the request, in the caller's transaction, marked replied (the handed request's one
    reply is theirs): delivered for the tasks in ``filed``, whose documents were saved. Returns what those runs counted,
    in the seat's own sentences."""
    rows = _built(conn, owed_id)
    for row in rows:
        state = "delivered" if row["id"] in filed else "failed"
        conn.execute(
            "UPDATE litigation_tasks SET state = ?, updated_at = ?, reply_sent_at = ?, "
            "reply_key = attempt || ':' || ? WHERE id = ?",
            (state, now, now, state, row["id"]),
        )
    return delivered_wording.compose(*(delivered_wording.handed_counts(dict(r)) for r in rows if r["id"] in filed))


def reopen(conn: sqlite3.Connection, owed_id: str) -> None:
    """The request is the workspace's again (its page to SMD did not land), and so are its lists' rows."""
    for row in _built(conn, owed_id):
        conn.execute(
            "UPDATE litigation_tasks SET state = 'running', reply_sent_at = NULL, reply_key = NULL WHERE id = ?",
            (row["id"],),
        )


__all__ = ["STOPPED", "asked", "end", "note", "ref", "reopen"]
