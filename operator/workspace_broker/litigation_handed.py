"""A litigation list, deadlines report or discovery breakdown the firm's workspace makes (2026-12-25).

The request is its hand-over row's (``smd_owed``, opened by ``job_intake``), which keeps the envelope the seat's
checks accepted. What it costs, the billing cycle's allowance and the delivered count stay the litigation ledger's:
the workspace's first record of a build opens one ``litigation_jobs`` row under the hand-over row's id
(``LitigationLedger._early``), and that row ends in the same transaction as the hand-over row, ``delivered`` when
documents were saved and ``failed`` any other way. A request no build was begun for has no such row.
"""

from __future__ import annotations

import json
import sqlite3
from typing import Any

from . import delivered_wording, job_measures


def asked(conn: sqlite3.Connection, owed_id: str) -> tuple[str, dict[str, Any]] | None:
    """(when it was asked, the envelope the checks accepted) of an open request the workspace holds, else None."""
    from . import handover, job_intake

    if not conn.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='smd_owed'").fetchone():
        return None
    row = conn.execute(
        "SELECT created_at, envelope_json FROM smd_owed WHERE id = ? AND taker = ? AND closed_at IS NULL",
        (owed_id, handover.TAKER_WORKSPACE),
    ).fetchone()
    block = json.loads(row["envelope_json"] or "{}").get(job_intake.SUBMITTED) if row else None
    if not isinstance(block, dict):
        return None
    return row["created_at"], {k: v for k, v in block.items() if k not in job_measures.STAMP}


def _row(conn: sqlite3.Connection, owed_id: str) -> sqlite3.Row | None:
    if "handed" not in {r[1] for r in conn.execute("PRAGMA table_info(litigation_jobs)")}:
        return None  # this seat runs no litigation lane
    return conn.execute("SELECT * FROM litigation_jobs WHERE id = ? AND handed = 1", (owed_id,)).fetchone()


def end(conn: sqlite3.Connection, owed_id: str, now: str, *, delivered: bool) -> str:
    """The build's row ended with its request, in the caller's transaction, marked replied (the hand-over's one
    reply is its reply). Returns the run's counts, in the seat's own sentences, when documents were delivered."""
    row = _row(conn, owed_id)
    if row is None:
        return ""
    state = "delivered" if delivered else "failed"
    conn.execute(
        "UPDATE litigation_jobs SET state = ?, updated_at = ?, reply_sent_at = ?, reply_key = attempt || ':' || ? "
        "WHERE id = ?",
        (state, now, now, state, owed_id),
    )
    return delivered_wording.litigation_counts(dict(row)) if delivered else ""


def reopen(conn: sqlite3.Connection, owed_id: str) -> None:
    """The request is the workspace's again (its page to SMD did not land), and so is its build's row."""
    if _row(conn, owed_id) is not None:
        conn.execute(
            "UPDATE litigation_jobs SET state = 'running', reply_sent_at = NULL, reply_key = NULL WHERE id = ?",
            (owed_id,),
        )


__all__ = ["asked", "end", "reopen"]
