"""The seat's note on an email the firm's workspace has, and whether the seat's turn on it is still open
(overlay ``shared/whole_email.py``, 2026-12-22).

On a seat whose ``handover_options`` holds ``whole_email`` (``handover.whole_email_on``), the seat's own
turn on a handed email sends nothing: it does the email's acts on the file (a move, a filing, a capture) and
its closing text is kept here instead, for the workspace lead's one reply (``workrunner_adapters`` ``row_tools
thread`` lays it out as ``seat-note.txt``). The lead treats it as the seat's word, unverified: material for its
reply, never text to quote.

Kept on the open hand-over row of the workspace's that holds the email, as its request or one added to it
(``job_intake._holds``, the one reader), in that row's envelope under :data:`KEY`: a list of ``{"request_ref", "text"}``, one
per email; a later text from the same turn is added after the first, never in its place (the lead may already
have read it), each at most :data:`TEXT_MAX` characters. With no such row nothing is kept and nothing is said.
Once the row is open the note is kept even if the option was switched off since: the turn's text was not sent.

Every change re-reads the envelope inside one ``BEGIN IMMEDIATE`` transaction, so an email added to the row at
the same moment (``job_intake._add``) or the lead's matter (``handover_settle.set_matter``) is never written
over.

THE SEAT'S TURN STILL OPEN. The seat hands the email over while its turn runs on (it still files and moves), so
its note comes at the turn's end, which may be after the lead is ready. :func:`opened` marks the email's turn open
on the row (:data:`OPEN_KEY`, the email's id and the time) when the broker hands it over under the option; the
turn's end (:func:`keep`, with or without a note) clears it. While it is open ``row_tools thread`` says so and
the finish refuses the lead's reply (``handover_return.deliver``, code :data:`STILL_OPEN`). :data:`TURN_LIMIT`
releases it: a turn that never ends (a gateway restart loses it) never holds the reply longer than that.

Client text, the turn's own words: it lives where the row's request text lives (``smd_owed.envelope_json``,
``.claude/rules/removal-layers.md``) and goes when the row does.
"""

from __future__ import annotations

import json
import logging
import sqlite3
from datetime import datetime, timedelta, timezone
from typing import Any

from . import handover, job_intake, smd_owed

logger = logging.getLogger(__name__)

KEY = "seat_notes"
TEXT_MAX = 4000
#: Where a row records its emails whose seat turn is still running: ``{request_ref: opened_at (ISO, UTC)}``.
OPEN_KEY = "seat_turns_open"
#: The longest the lead's reply waits on a seat turn that has not ended. The seat has no wall-clock turn
#: ceiling of its own (its ``agent.max_turns`` counts tool calls), so this is the one home of the bound: past
#: the longest reading turn seen (26 minutes, the miss this answers), with room.
TURN_LIMIT = timedelta(minutes=30)
#: The finish's refusal while a turn is open (``handover_return.deliver``; a quiet ending sends nothing, so it
#: is never held).
STILL_OPEN = "seat_turn_open"
STILL_OPEN_WHY = (
    "the Operator's own turn on this email is still running and its note may not be here yet: run row_tools"
    " thread again in a minute, read any SEAT NOTE, then end again"
)


def _holding_row(conn: sqlite3.Connection, request_ref: str) -> sqlite3.Row | None:
    rows = conn.execute(
        "SELECT id, request_ref, envelope_json FROM smd_owed"
        " WHERE taker = ? AND reason != '' AND closed_at IS NULL ORDER BY created_at",
        (handover.TAKER_WORKSPACE,),
    ).fetchall()
    return next((row for row in rows if job_intake._holds(row, request_ref)), None)


def _change(db_path: str | None, request_ref: str, edit: Any, *, switch: bool = True) -> bool:
    """Apply ``edit(envelope)`` to the open workspace row holding ``request_ref``, read and written inside one
    ``BEGIN IMMEDIATE``. True when the row is there; False with no row, a failed write, or (``switch``) the
    option off. Never raises."""
    if not (db_path and request_ref) or (switch and not handover.whole_email_on()):
        return False
    try:
        conn = smd_owed._connect(db_path)
        try:
            conn.execute("BEGIN IMMEDIATE")
            row = _holding_row(conn, request_ref)
            if row is None:
                conn.rollback()
                return False
            env = job_intake._json(row["envelope_json"])
            if edit(env):
                conn.execute(
                    "UPDATE smd_owed SET envelope_json = ? WHERE id = ?",
                    (json.dumps(env, ensure_ascii=False), row["id"]),
                )
            conn.commit()
            return True
        except sqlite3.Error:
            conn.rollback()
            raise
        finally:
            conn.close()
    except sqlite3.Error:
        logger.warning("seat_note: the row of %s was not changed", request_ref[-16:], exc_info=True)
    return False


def opened(db_path: str | None, request_ref: str, now: datetime | None = None) -> bool:
    """The broker handed email ``request_ref`` over while the seat's turn on it runs: mark the turn open."""
    at = (now or datetime.now(timezone.utc)).isoformat()

    def edit(env: dict[str, Any]) -> bool:
        turns = env.get(OPEN_KEY)
        env[OPEN_KEY] = {**(turns if isinstance(turns, dict) else {}), request_ref: at}
        return True

    return _change(db_path, request_ref, edit)


def keep(db_path: str | None, request_ref: str, text: str) -> bool:
    """The seat's turn on email ``request_ref`` ended: keep its note (if any; a later text goes after the first)
    on its open workspace row and clear the turn's open mark. True when the row is there, whatever the switch now
    says; False with no such row or a failed write. Never raises."""
    body = str(text or "").strip()[:TEXT_MAX]

    def edit(env: dict[str, Any]) -> bool:
        changed = False
        turns = env.get(OPEN_KEY)
        if isinstance(turns, dict) and request_ref in turns:
            env[OPEN_KEY] = {k: v for k, v in turns.items() if k != request_ref}
            changed = True
        notes = [n for n in env.get(KEY) or [] if isinstance(n, dict)]
        mine = next((n for n in notes if n.get("request_ref") == request_ref), None)
        if body and mine is None:
            env[KEY] = [*notes, {"request_ref": request_ref, "text": body}]
            changed = True
        elif body and mine is not None and body not in str(mine.get("text") or ""):
            mine["text"] = f"{mine.get('text') or ''}\n\n{body}"[:TEXT_MAX]
            env[KEY] = notes
            changed = True
        return changed

    return _change(db_path, request_ref, edit, switch=False)


def still_open(envelope: Any, now: datetime | None = None) -> bool:
    """Whether a seat turn on one of the row's emails is still running and inside :data:`TURN_LIMIT`."""
    turns = envelope.get(OPEN_KEY) if isinstance(envelope, dict) else None
    if not isinstance(turns, dict):
        return False
    at = now or datetime.now(timezone.utc)
    for since in turns.values():
        try:
            began = datetime.fromisoformat(str(since))
        except ValueError:
            continue
        if began.tzinfo is not None and at - began < TURN_LIMIT:
            return True
    return False


def hold_reply(row: Any, form: str) -> None:
    """``handover_return.deliver``: refused (:data:`STILL_OPEN`) while a seat turn on one of hand-over ``row``'s
    emails still runs, since its note may not be on the row yet. A quiet ending sends nothing and is never held."""
    from .handover_return import Refused
    from .handover_settle import QUIETS

    if form not in QUIETS and row is not None and still_open(job_intake._json(row["envelope_json"])):
        raise Refused(STILL_OPEN, STILL_OPEN_WHY)


__all__ = [
    "KEY", "OPEN_KEY", "STILL_OPEN", "STILL_OPEN_WHY", "TEXT_MAX", "TURN_LIMIT", "hold_reply", "keep", "opened",
    "still_open",
]  # fmt: skip
