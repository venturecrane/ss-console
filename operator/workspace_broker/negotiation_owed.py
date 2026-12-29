"""The one item SMD gets for a negotiation watch run that stopped the watch or gave way (``negotiation_verbs``)."""

from __future__ import annotations

import logging
import sqlite3
from collections.abc import Callable
from typing import Any

from . import smd_owed
from .negotiation_ledger import ENTERING, GAVE_WAY

logger = logging.getLogger(__name__)

GAVE_WAY_DETAIL = "run {job} ({slot}) was still running when the next one came, so it was ended and the next one runs"
NOT_STARTED_DETAIL = "run {job} ({slot}) was never started by the workspace before the next one came, so it was ended and the next one runs"
ENTERING_DETAIL = (
    "run {job} ({slot}) began entering its offers and has not finished; the seat finishes "
    "its entry itself now and, while it cannot, at each later run, and no later run starts until then"
)
#: Every run SMD is to be told of and was not: one that gave way, and one of an earlier slot cut short while
#: entering. Read from the rows at each slot, so an item that could not be written then is written at the next.
_UNTOLD_SQL = (
    "SELECT id, request_ref, state, reason FROM negotiation_tasks WHERE request_ref != ? "
    "AND ((state='failed' AND substr(reason, 1, ?) = ?) OR (state='running' AND substr(reason, 1, ?) = ?)) "
    "AND request_ref NOT IN (SELECT request_ref FROM smd_owed WHERE kind = ?) ORDER BY created_at"
)


def tell(db_path: str, append: Callable[[dict[str, Any]], Any], slot: str) -> None:
    """One item (and its one page) per such run, ever; ``slot`` is the one starting now. Never raises."""
    try:
        conn = smd_owed._connect(db_path)
        try:
            args = (slot, len(GAVE_WAY), GAVE_WAY, len(ENTERING), ENTERING, smd_owed.KIND_NEGOTIATION)
            rows = conn.execute(_UNTOLD_SQL, args).fetchall()
        finally:
            conn.close()
    except sqlite3.Error:
        logger.exception("negotiation_owed: the runs to tell SMD of could not be read")
        return
    for r in rows:
        text = GAVE_WAY_DETAIL if r["state"] == "failed" else ENTERING_DETAIL
        if r["reason"].startswith(f"{GAVE_WAY}: queued"):
            text = NOT_STARTED_DETAIL
        detail = text.format(job=r["id"], slot=r["request_ref"])
        smd_owed.record(db_path, append, smd_owed.KIND_NEGOTIATION, r["request_ref"], detail)


__all__ = ["tell"]
