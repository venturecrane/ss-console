"""One person's notes, for what is read or kept outside ``hermes-smd-peer-memory`` (Memory: Relationships).

Relationships governs what is written TO a person, whoever asked for it. So the workspace reads here the notes of
the person who asked, and of anyone at the client's a document is addressed to::

    <the Hermes Python, seat_layout> -I -m shared.person_notes <email address>

It prints one line, ``@@SEAT@@`` and JSON: ``{"ok": true, "staff": bool, "ways": [[source, date, line, how], ...]}``.
A line the person stated in words that are kept has those words as a fifth value: it is their own instruction. Those
come first and none is left out. Somebody who is not one of the client's own people has no notes here, whatever the
table holds (``staff`` is false). Notes that could not be read are ``{"ok": false, "error": "notes_unread"}``, never
an empty list.
"""

from __future__ import annotations

import json
import os
import sqlite3
import sys
from collections.abc import Callable
from contextlib import closing
from typing import Any

from shared.customer_config import CustomerConfig, CustomerConfigError
from shared.recipient_classifier import RecipientClass, classify_recipients_typed

DB = "/opt/data/agent-state.db"
#: How many notes that are not the person's own instruction are given, newest first.
OTHERS = 12

#: The plugin's own way in, set when it registers and None on a seat that keeps no notes: what
#: ``record_peer_preference`` does, for code that has read the instruction itself. Called with that tool's
#: arguments and ``session_id``; ``quote`` may be a list of runs of their words, in order. After the turn has ended the
#: person is given too: ``peer``, their address, and ``wrote``, what they wrote themselves in a verified email.
KEEP: Callable[..., str] | None = None


def is_staff(address: str, config: CustomerConfig) -> bool:
    """Whether ``address`` is one of the client's own people, as the send gates tell it."""
    found = classify_recipients_typed([address], config.inbound_roster, config.outbound_roster)
    return found is RecipientClass.INTERNAL


def ways(address: str, db: str = DB) -> list[list[Any]]:
    """The active notes kept under ``address``. No database or table: nothing was ever kept."""
    try:
        os.stat(db)
    except FileNotFoundError:
        return []
    with closing(sqlite3.connect(f"file:{db}?mode=ro", uri=True)) as conn:
        has = {c[1] for c in conn.execute("PRAGMA table_info(peer_preferences)")}
        if not has:
            return []
        own = "CASE source WHEN 'stated' THEN NULLIF(TRIM(quote), '') END"
        rows = conn.execute(
            f"SELECT source, recorded_at, preference, how_to_apply, {own if 'quote' in has else 'NULL'} AS own "
            "FROM peer_preferences WHERE peer_id = ? AND superseded_by IS NULL AND kind = 'preference' "
            "AND space = '' AND from_web = 0 ORDER BY recorded_at DESC, rowid DESC",
            (address,),
        ).fetchall()
    theirs = [list(row) for row in rows if row[4]]
    return theirs + [list(row[:4]) for row in rows if not row[4]][:OTHERS]


def listed(address: str, since: float, db: str = DB) -> list[dict[str, Any]]:
    """The notes kept under ``address``: ``tag``, ``text`` and ``ended``, those that ended after ``since`` included."""
    try:
        os.stat(db)
    except FileNotFoundError:
        return []
    with closing(sqlite3.connect(f"file:{db}?mode=ro", uri=True)) as conn:
        rows = conn.execute(
            "SELECT substr(id, 1, 8), preference, superseded_by IS NOT NULL FROM peer_preferences "
            "WHERE peer_id = ? AND kind = 'preference' AND space = '' AND from_web = 0 "
            "AND (superseded_by IS NULL OR ended_at >= datetime(?, 'unixepoch')) "
            "ORDER BY recorded_at DESC, rowid DESC",
            (address, since),
        ).fetchall()
    return [{"tag": tag, "text": text, "ended": bool(ended)} for tag, text, ended in rows]


def answer(address: str, db: str = DB) -> dict[str, Any]:
    address = address.strip().lower()
    try:
        staff = is_staff(address, CustomerConfig.from_volume())
        return {"ok": True, "staff": staff, "ways": ways(address, db) if staff else []}
    except (CustomerConfigError, OSError, sqlite3.Error):
        return {"ok": False, "error": "notes_unread"}


if __name__ == "__main__":
    print("@@SEAT@@" + json.dumps(answer(*sys.argv[1:2])))
