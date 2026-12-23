"""The seat's note on an email the firm's workspace has (overlay ``shared/whole_email.py``, 2026-12-22).

On a seat whose ``handover_options`` holds ``whole_email`` (``handover.whole_email_on``), the seat's own
turn on a handed email sends nothing: it does the email's acts on the file (a move, a filing, a capture) and
its closing text is kept here instead, for the workspace lead's one reply (``workrunner_adapters`` ``row_tools
thread`` lays it out as ``seat-note.txt``). The lead treats it as the seat's word, unverified.

Kept on the open hand-over row of the workspace's that holds the email, as its request or one added to it
(``job_intake._holds``, the one reader), in that row's envelope under :data:`KEY`: a list of ``{"request_ref", "text"}``, one
per email, the first kept (a turn's later text never replaces what the lead may already have read), each at
most :data:`TEXT_MAX` characters. With no such row, or the option off, nothing is kept and nothing is said.

Client text, the turn's own words: it lives where the row's request text lives (``smd_owed.envelope_json``,
``.claude/rules/removal-layers.md``) and goes when the row does.
"""

from __future__ import annotations

import json
import logging
import sqlite3

from . import handover, job_intake, smd_owed

logger = logging.getLogger(__name__)

KEY = "seat_notes"
TEXT_MAX = 4000


def keep(db_path: str | None, request_ref: str, text: str) -> bool:
    """Keep the seat's note for email ``request_ref`` on its open workspace row. True when it is there (kept now,
    or kept earlier); False with the option off, no such row, or the write failed. Never raises."""
    body = str(text or "").strip()[:TEXT_MAX]
    if not (db_path and request_ref and body and handover.whole_email_on()):
        return False
    try:
        conn = smd_owed._connect(db_path)
        try:
            with conn:
                rows = conn.execute(
                    "SELECT id, request_ref, envelope_json FROM smd_owed"
                    " WHERE taker = ? AND reason != '' AND closed_at IS NULL ORDER BY created_at",
                    (handover.TAKER_WORKSPACE,),
                ).fetchall()
                for row in rows:
                    if not job_intake._holds(row, request_ref):
                        continue
                    env = job_intake._json(row["envelope_json"])
                    notes = [n for n in env.get(KEY) or [] if isinstance(n, dict)]
                    if not any(n.get("request_ref") == request_ref for n in notes):
                        env[KEY] = [*notes, {"request_ref": request_ref, "text": body}]
                        conn.execute(
                            "UPDATE smd_owed SET envelope_json = ? WHERE id = ?",
                            (json.dumps(env, ensure_ascii=False), row["id"]),
                        )
                    return True
        finally:
            conn.close()
    except sqlite3.Error:
        logger.warning("seat_note: the note for %s was not kept", request_ref[-16:], exc_info=True)
    return False


__all__ = ["KEY", "TEXT_MAX", "keep"]
