"""One ask, one reply, across records: what else is under way, or was already answered, that may be the same ask as
this record's. Two records may be one ask when Intake related them, or when they are on the same settled matter; never
when the one is a plain question asked during the other.
"""

from __future__ import annotations

import sqlite3
from typing import Any

from control.coordinator import attach, machine
from control.coordinator.limits import UNDER_WAY


def _near(conn: sqlite3.Connection, r: sqlite3.Row, matter: str) -> list[sqlite3.Row]:
    others, apart = set(attach.related(conn, r["id"])), attach.beside(conn, r["id"])
    found = conn.execute("SELECT * FROM requests WHERE id <> ? AND control = ? ORDER BY n", (r["id"], r["control"]))
    near = [o for o in found if o["id"] in others or (matter and o["matter_id"] == matter)]
    return [o for o in near if o["id"] not in apart]


def held_for(conn: sqlite3.Connection, r: sqlite3.Row) -> str:
    """The record that must end before this one is given to the workspace, or empty."""
    return next((str(o["id"]) for o in _near(conn, r, r["matter_id"]) if o["state"] in UNDER_WAY), "")


def answered(conn: sqlite3.Connection, r: sqlite3.Row, to: set[str], matter: str = "") -> list[dict[str, Any]]:
    """Replies sent to any of ``to`` on records that may be this ask, after this record was opened, that its holder
    has not been told of."""
    who = {a.strip().casefold() for a in to}
    said = {e.key.removeprefix("told:") for e in machine.receipts(conn, r["id"], "told:")}
    found = []
    for o in _near(conn, r, matter or r["matter_id"]):
        p = conn.execute("SELECT * FROM request_replies WHERE request_id = ? AND state = 'sent'", (o["id"],)).fetchone()
        if p and p["sent_at"] >= r["opened_at"] and p["recipient"].casefold() in who and p["sent_id"] not in said:
            found.append({"request_id": o["id"], "sent_id": p["sent_id"]})
    return found


def tell(conn: sqlite3.Connection, r: sqlite3.Row, replies: list[dict[str, Any]], by: str, now: float) -> None:
    """Keep that the record's holder knows of these replies, so it is stopped by each only once."""
    state = machine.row(conn, r["id"])["state"]
    for p in replies:
        machine.move(conn, r["id"], state, state, by, f"told:{p['sent_id']}", p, now=now)
