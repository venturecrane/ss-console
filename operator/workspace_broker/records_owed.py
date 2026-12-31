"""The one item SMD gets for a request the firm's workspace did not take and the seat has no other route for: papers
from a matter's file (``records_verbs.py``), or work its email's handed request row does not hold
(``task_intake._smds``)."""

from __future__ import annotations

import logging
import sqlite3
from collections.abc import Callable
from typing import Any

from . import smd_owed

logger = logging.getLogger(__name__)

#: The answer's code when SMD has the request: the turn says nothing.
WITH_SMD = "with_smd"


def owe(
    db_path: str | None,
    append: Callable[[dict[str, Any]], Any] | None,
    rfc_id: str,
    message_ref: str,
    matter: str,
    *,
    beside: str = "",
) -> bool:
    """Record a records request the workspace did not take, once per email: keyed on its RFC id, else the
    transport's own id. True, with nothing written, when this item was already recorded for the email (under
    either id) or an open handed request row holds it. An open item of another kind (a refused draft, a question)
    does not stand for the papers: it closes on its own answer, and the papers would be owed nowhere. Never
    raises. ``beside``: the kind of work the email's own row does not hold, in place of papers, so the row never
    stands for it."""
    refs = [r for r in (rfc_id, message_ref) if r]
    detail = "papers from a matter's file were asked for and the request did not go to the workspace"
    if beside:
        detail = f"{beside} was asked for in an email that also asks for other work, and did not go to the workspace"
    if db_path and _held(db_path, refs, detail, by_row=not beside):
        return True
    return smd_owed.record(db_path, append, smd_owed.KIND_RECORDS, refs[0], detail, matter_number=matter)


def _held(db_path: str, refs: list[str], detail: str, *, by_row: bool) -> bool:
    """Whether this item, open or closed, or (``by_row``) an open handed request row (``reason`` set) names one of the
    email's ids."""
    try:
        conn = smd_owed._connect(db_path)
        try:
            return any(
                conn.execute(
                    "SELECT 1 FROM smd_owed WHERE request_ref=? AND ((kind=? AND detail=?) "
                    "OR (? AND reason != '' AND closed_at IS NULL)) LIMIT 1",
                    (ref, smd_owed.KIND_RECORDS, detail, by_row),
                ).fetchone()
                for ref in refs
            )
        finally:
            conn.close()
    except sqlite3.Error:
        logger.exception("records_owed: the items for a request could not be read")
        return False  # recorded again rather than lost


__all__ = ["WITH_SMD", "owe"]
