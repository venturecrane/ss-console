"""The one item SMD gets for a records request the firm's workspace did not take (``records_verbs.py``)."""

from __future__ import annotations

import logging
import sqlite3
from collections.abc import Callable
from typing import Any

from . import smd_owed

logger = logging.getLogger(__name__)


def owe(
    db_path: str | None, append: Callable[[dict[str, Any]], Any] | None, rfc_id: str, message_ref: str, matter: str
) -> bool:
    """Record a records request the workspace did not take, once per email: keyed on its RFC id, else the
    transport's own id. True, with nothing written, when this item was already recorded for the email (under
    either id) or an open hand-over row holds it. An open item of another kind (a refused draft, a question)
    does not stand for the papers: it closes on its own answer, and the papers would be owed nowhere. Never
    raises."""
    refs = [r for r in (rfc_id, message_ref) if r]
    if db_path and _held(db_path, refs):
        return True
    detail = "papers from a matter's file were asked for and the request did not go to the workspace"
    return smd_owed.record(db_path, append, smd_owed.KIND_RECORDS, refs[0], detail, matter_number=matter)


def _held(db_path: str, refs: list[str]) -> bool:
    """Whether this item, open or closed, or an open hand-over row (``reason`` set) names one of the email's ids."""
    try:
        conn = smd_owed._connect(db_path)
        try:
            return any(
                conn.execute(
                    "SELECT 1 FROM smd_owed WHERE request_ref=? AND (kind=? OR (reason != '' AND closed_at IS NULL)) "
                    "LIMIT 1",
                    (ref, smd_owed.KIND_RECORDS),
                ).fetchone()
                for ref in refs
            )
        finally:
            conn.close()
    except sqlite3.Error:
        logger.exception("records_owed: the items for a request could not be read")
        return False  # recorded again rather than lost


__all__ = ["owe"]
