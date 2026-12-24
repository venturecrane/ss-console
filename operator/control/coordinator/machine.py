"""The record's states: the whole table of legal transitions, and :func:`move`, the only writer of ``state``.

A move is one conditioned update and one event row in one transaction. Its ``key`` is its receipt: asked for again
under the same key, the stored receipt is returned and nothing is written. Entering a state sets the waits that run
there (``request_waits``), which only the clock ends.
"""

from __future__ import annotations

import json
import os
import sqlite3
from dataclasses import dataclass
from typing import Any

from control.coordinator import schema
from control.coordinator.limits import (
    CLOSED,
    CORRECTABLE,
    EMAIL,
    FILED,
    JOINABLE,
    LIMITS,
    LISTED,
    OFFERED,
    OPEN,
    REPLIED,
    RETURNED,
    STUCK,
    WITH_OPERATOR,
    WITH_WORKSPACE,
)

NEW = ""

# Who makes a move.
POLLER = "poller"
INTAKE = "intake"
OPERATOR = "operator"
COORDINATOR = "coordinator"
WORKSPACE = "workspace"
CLOCK = "clock"
CORRECTOR = "corrector"
FILE_DOOR = "file"
REPLY_DOOR = "reply"
CLOSE_DOOR = "close"

#: (from, to, by). A move that is not here is refused. The clock never closes anything.
TRANSITIONS: frozenset[tuple[str, str, str]] = frozenset(
    {
        (NEW, LISTED, POLLER),
        (NEW, OFFERED, CORRECTOR),
        (LISTED, WITH_OPERATOR, INTAKE),
        (LISTED, OFFERED, INTAKE),
        (WITH_OPERATOR, REPLIED, REPLY_DOOR),
        # The Operator passes it on.
        (WITH_OPERATOR, OFFERED, OPERATOR),
        (WITH_OPERATOR, OFFERED, CLOCK),
        (OFFERED, WITH_WORKSPACE, WORKSPACE),
        (WITH_WORKSPACE, RETURNED, WORKSPACE),
        (WITH_WORKSPACE, OFFERED, CLOCK),
        (WITH_WORKSPACE, STUCK, CLOCK),
        # Only something new to look at offers it again.
        (STUCK, OFFERED, POLLER),
        (STUCK, OFFERED, CORRECTOR),
        # A correction of a file the firm has changed since.
        (WITH_WORKSPACE, STUCK, COORDINATOR),
        (RETURNED, STUCK, COORDINATOR),
        (RETURNED, FILED, FILE_DOOR),
        # What was asked for cannot be filed as asked; or the same person was answered elsewhere since, and nothing
        # is sent. The workspace looks again.
        (RETURNED, OFFERED, COORDINATOR),
        (FILED, OFFERED, COORDINATOR),
        (FILED, REPLIED, REPLY_DOOR),
        (LISTED, CLOSED, CLOSE_DOOR),
        (WITH_OPERATOR, CLOSED, CLOSE_DOOR),
        (OFFERED, CLOSED, CLOSE_DOOR),
        (WITH_WORKSPACE, CLOSED, CLOSE_DOOR),
        (STUCK, CLOSED, CLOSE_DOOR),
        (FILED, CLOSED, CLOSE_DOOR),
        (REPLIED, CLOSED, CLOSE_DOOR),
        # Receipts that change no state: a later email, or a correction; Intake's ask, or that the email may be
        # listed; the Operator's turn, or what it was told; that the work may be offered; a retake, a matter or a
        # refused result; a failed try; a limit that extends or only says so.
        *((state, state, POLLER) for state in JOINABLE if state != STUCK),
        *((state, state, CORRECTOR) for state in CORRECTABLE if state != STUCK),
        (OFFERED, OFFERED, COORDINATOR),
        (LISTED, LISTED, INTAKE),
        (WITH_OPERATOR, WITH_OPERATOR, COORDINATOR),
        (WITH_WORKSPACE, WITH_WORKSPACE, WORKSPACE),
        (RETURNED, RETURNED, FILE_DOOR),
        (FILED, FILED, REPLY_DOOR),
        *((state, state, CLOCK) for state in OPEN),
    }
)

#: The columns a move may set beside the state.
_SETTABLE = frozenset(
    {"why", "mail_seq", "matter_id", "heartbeat_at", "tries", "refusals", "next_try_at", "closed_at"},
)


class Refused(Exception):
    """The act was not done. ``code`` is fixed; ``detail`` holds ids, names and counts."""

    def __init__(self, code: str, **detail: Any) -> None:
        super().__init__(code)
        self.code, self.detail = code, detail


@dataclass(frozen=True)
class Receipt:
    request_id: str
    n: int
    at: float
    by: str
    from_state: str
    to_state: str
    pass_n: int
    key: str
    facts: dict[str, Any]
    replayed: bool = False


_ALPHABET = "0123456789ABCDEFGHJKMNPQRSTVWXYZ"


def new_id(now: float) -> str:
    """A ULID: the time, then chance."""
    value = (int(now * 1000) << 80) | int.from_bytes(os.urandom(10), "big")
    return "".join(_ALPHABET[(value >> shift) & 31] for shift in range(125, -1, -5))


def row(conn: sqlite3.Connection, request_id: str) -> sqlite3.Row:
    found = conn.execute("SELECT * FROM requests WHERE id = ?", (request_id,)).fetchone()
    if found is None:
        raise Refused("no_such_request")
    return found


def as_receipt(e: sqlite3.Row) -> Receipt:
    told = (e["request_id"], e["n"], e["at"], e["by"], e["from_state"], e["to_state"], e["pass_n"], e["key"])
    return Receipt(*told, json.loads(e["facts_json"]), replayed=True)


def receipt(conn: sqlite3.Connection, request_id: str, key: str) -> Receipt | None:
    """What was written under this key, or None."""
    e = conn.execute("SELECT * FROM request_events WHERE request_id = ? AND key = ?", (request_id, key)).fetchone()
    return as_receipt(e) if e else None


def receipts(conn: sqlite3.Connection, request_id: str, prefix: str) -> list[Receipt]:
    """Everything written under keys that begin so, in order."""
    found = conn.execute(
        "SELECT * FROM request_events WHERE request_id = ? AND substr(key, 1, ?) = ? ORDER BY n",
        (request_id, len(prefix), prefix),
    )
    return [as_receipt(e) for e in found]


# -- waits -----------------------------------------------------------------------------------------------------


def step_key(limit: str, do: str, n: int | str) -> str:
    return f"limit:{limit}:{do}:{n}"


def times_taken(conn: sqlite3.Connection, request_id: str, limit: str, do: str) -> int:
    return len(receipts(conn, request_id, step_key(limit, do, "")))


def _spent(conn: sqlite3.Connection, request_id: str, name: str) -> bool:
    """Whether the limit has nothing left to do for this request."""
    steps = LIMITS[name].then
    return all(s.times is not None and times_taken(conn, request_id, name, s.do) >= s.times for s in steps)


def _set_waits(conn: sqlite3.Connection, r: dict[str, Any], entered: bool, now: float) -> None:
    for name, limit in LIMITS.items():
        if r["state"] not in limit.states or r["intake_class"] in limit.unless:
            conn.execute("DELETE FROM request_waits WHERE request_id = ? AND limit_name = ?", (r["id"], name))
        elif (r[limit.counts] >= limit.most if limit.counts else entered) and not _spent(conn, r["id"], name):
            conn.execute(
                "INSERT INTO request_waits (request_id, limit_name, due_at) VALUES (?, ?, ?) "
                "ON CONFLICT (request_id, limit_name) DO NOTHING",
                (r["id"], name, now + limit.seconds),
            )


def wait_again(conn: sqlite3.Connection, request_id: str, name: str, now: float) -> None:
    """After a limit passed and the state did not change: its time again, or no more of it."""
    with schema.tx(conn):
        conn.execute("DELETE FROM request_waits WHERE request_id = ? AND limit_name = ?", (request_id, name))
        if not _spent(conn, request_id, name):
            conn.execute("INSERT INTO request_waits VALUES (?, ?, ?)", (request_id, name, now + LIMITS[name].seconds))


# -- moves -----------------------------------------------------------------------------------------------------


def _write(conn: sqlite3.Connection, was: sqlite3.Row, new: dict[str, Any], now: float) -> None:
    done = conn.execute(
        "UPDATE requests SET state = :state, why = :why, pass_n = :pass_n, mail_seq = :mail_seq, "
        "matter_id = :matter_id, heartbeat_at = :heartbeat_at, tries = :tries, refusals = :refusals, "
        "next_try_at = :next_try_at, closed_at = :closed_at "
        "WHERE id = :id AND state = :was_state AND pass_n = :was_pass",
        {**new, "was_state": was["state"], "was_pass": was["pass_n"]},
    )
    if done.rowcount != 1:
        raise Refused("moved_meanwhile")
    _set_waits(conn, new, new["state"] != was["state"], now)
    if new["state"] not in JOINABLE:
        conn.execute("UPDATE request_conversations SET joinable = 0 WHERE request_id = ?", (new["id"],))


def _event(
    conn: sqlite3.Connection,
    request_id: str,
    now: float,
    how: tuple[str, str, str],
    pass_n: int,
    key: str | None,
    facts: dict[str, Any],
) -> Receipt:
    frm, to, by = how
    last = conn.execute("SELECT COALESCE(MAX(n), 0) FROM request_events WHERE request_id = ?", (request_id,))
    n = int(last.fetchone()[0]) + 1
    named = key or f"{by}:{n}"
    conn.execute(
        "INSERT INTO request_events (request_id, n, at, by, from_state, to_state, pass_n, key, facts_json) "
        "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
        (request_id, n, now, by, frm, to, pass_n, named, json.dumps(facts, sort_keys=True)),
    )
    return Receipt(request_id, n, now, by, frm, to, pass_n, named, facts)


def open_request(
    conn: sqlite3.Connection,
    *,
    control: str,
    follows: str | None,
    key: str,
    now: float,
    origin: str = EMAIL,
    matter: str = "",
) -> str:
    """A new record: its id. One an email opens is ``listed``; a correction is already sorted, and is ``offered``. The
    caller writes the email, or the correction, in the same transaction."""
    request_id = new_id(now)
    state, by = (LISTED, POLLER) if origin == EMAIL else (OFFERED, CORRECTOR)
    pass_n = int(state == OFFERED)
    with schema.tx(conn):
        conn.execute(
            "INSERT INTO requests (id, state, origin, control, follows, matter_id, pass_n, mail_seq, opened_at) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, 1, ?)",
            (request_id, state, origin, control, follows, matter, pass_n, now),
        )
        _event(conn, request_id, now, (NEW, state, by), pass_n, key, {"seq": 1})
        _set_waits(conn, dict(row(conn, request_id)), True, now)
    return request_id


def move(
    conn: sqlite3.Connection,
    request_id: str,
    expect_from: str,
    to: str,
    by: str,
    key: str | None,
    facts: dict[str, Any] | None = None,
    *,
    now: float,
    sets: dict[str, Any] | None = None,
) -> Receipt:
    """Take the record from ``expect_from`` to ``to``, or raise :class:`Refused` with nothing written. ``key`` None
    names an event nobody will repeat (a failed try). Entering ``offered`` begins a new pass."""
    sets = sets or {}
    if unknown := set(sets) - _SETTABLE:
        raise ValueError(f"a move does not set {sorted(unknown)}")
    with schema.tx(conn):
        if key and (stored := receipt(conn, request_id, key)):
            if (stored.to_state, stored.by) != (to, by):
                raise Refused("key_reused")
            return stored
        was = row(conn, request_id)
        if (expect_from, to, by) not in TRANSITIONS:
            raise Refused("no_such_transition", state=expect_from, to=to, by=by)
        if was["state"] != expect_from:
            raise Refused("wrong_state", state=was["state"])
        if (to == CLOSED) != ("closed_at" in sets):
            raise ValueError("a record is closed by the close door alone")
        new = {**dict(was), "state": to}
        if to != expect_from:  # its tries begin again
            new |= {"tries": 0, "refusals": 0, "next_try_at": None}
        new["pass_n"] += to == OFFERED and to != expect_from
        new |= sets
        made = _event(conn, request_id, now, (expect_from, to, by), new["pass_n"], key, facts or {})
        _write(conn, was, new, now)
    return made


def beat(conn: sqlite3.Connection, request_id: str, now: float) -> None:
    """The workspace is still at work. No event: nothing changed."""
    with schema.tx(conn):
        conn.execute("UPDATE requests SET heartbeat_at = ? WHERE id = ?", (now, request_id))
