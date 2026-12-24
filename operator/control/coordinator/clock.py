"""The one clock. :func:`tick` is the only thing that acts on a limit running out, by the steps limits.py gives it.
Every call on the Coordinator runs it first.
"""

from __future__ import annotations

import sqlite3

from control.coordinator import elsewhere, machine, schema
from control.coordinator.limits import (
    EXTEND,
    FILED,
    FLAG,
    GAP_S,
    HEARTBEAT_LOST_S,
    LIMITS,
    OFFERED,
    RETURNED,
    WITH_OPERATOR,
    Step,
)


def tick(conn: sqlite3.Connection, now: float) -> None:
    _forgive_downtime(conn, now)
    due = conn.execute("SELECT * FROM request_waits WHERE due_at <= ? ORDER BY due_at, rowid", (now,)).fetchall()
    for wait in due:
        with schema.tx(conn):
            still = conn.execute(
                "SELECT 1 FROM request_waits WHERE request_id = ? AND limit_name = ? AND due_at <= ?",
                (wait["request_id"], wait["limit_name"], now),
            ).fetchone()
            if still:  # an earlier one of this tick may have moved the record
                _passed(conn, wait["request_id"], wait["limit_name"], now)


def _forgive_downtime(conn: sqlite3.Connection, now: float) -> None:
    """While the seat was down nobody could have acted: every wait still running is put off by that long."""
    with schema.tx(conn):
        last = conn.execute("SELECT last_tick_at FROM clock").fetchone()
        gap = now - last[0] if last else 0.0
        if gap > GAP_S:
            conn.execute("UPDATE request_waits SET due_at = due_at + ?", (gap,))
            conn.execute("UPDATE requests SET heartbeat_at = heartbeat_at + ? WHERE state <> 'closed'", (gap,))
            conn.execute("UPDATE request_emails SET verdict_due_at = verdict_due_at + ?", (gap,))
        conn.execute(
            "INSERT INTO clock VALUES (1, ?) ON CONFLICT (id) DO UPDATE SET last_tick_at = excluded.last_tick_at",
            (now,),
        )


def silent(r: sqlite3.Row, now: float) -> bool:
    """Whether the workspace that holds the record has not been heard from in time."""
    return now - (r["heartbeat_at"] or 0.0) > HEARTBEAT_LOST_S


def in_flight(conn: sqlite3.Connection, r: sqlite3.Row) -> bool:
    """Whether a file or a reply of this record may be on its way out now."""
    if r["state"] not in (WITH_OPERATOR, RETURNED, FILED):
        return False
    found = conn.execute(
        "SELECT 1 FROM request_filings WHERE request_id = :id AND state <> 'done' "
        "UNION ALL SELECT 1 FROM request_replies WHERE request_id = :id AND state IN ('claimed', 'unknown')",
        {"id": r["id"]},
    ).fetchone()
    return found is not None


def _next(conn: sqlite3.Connection, r: sqlite3.Row, name: str, now: float) -> Step | None:
    for step in LIMITS[name].then:
        left = step.times is None or machine.times_taken(conn, r["id"], name, step.do) < step.times
        if left and step.alive in (None, not silent(r, now)):
            return step
    return None


def _passed(conn: sqlite3.Connection, request_id: str, name: str, now: float) -> None:
    r = machine.row(conn, request_id)
    if r["state"] == OFFERED and elsewhere.held_for(conn, r):
        if name == "OFFER_TAKE_S":  # not yet anybody's to take, so nobody is late
            machine.wait_again(conn, request_id, name, now)
            return
    step = _next(conn, r, name, now)
    if step is None:
        machine.wait_again(conn, request_id, name, now)
        return
    stays = step.do in (EXTEND, FLAG)
    if not stays and in_flight(conn, r):
        return  # still due: looked at again on the next tick
    to = r["state"] if stays else step.do
    key = machine.step_key(name, step.do, machine.times_taken(conn, request_id, name, step.do) + 1)
    facts = {"limit": name, "do": step.do, "flag": step.flag}
    machine.move(conn, request_id, r["state"], to, machine.CLOCK, key, facts, now=now)
    if stays:
        machine.wait_again(conn, request_id, name, now)
