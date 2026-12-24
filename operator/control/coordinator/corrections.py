"""SMD's word that delivered work is wrong. It is a request like any other, without an email, and nobody is written to:
the files the first request filed get a new version in place, or the work shows that nothing was wrong.

A correction goes on the record that can still take it: the work itself while its result is not made, or a correction of
the same request that is open. Between the two it waits, on record, until the request closes; the driver places it then.
"""

from __future__ import annotations

import sqlite3
from typing import Any

from control.coordinator import machine, schema
from control.coordinator.attach import LIVE
from control.coordinator.doors import Doors
from control.coordinator.facts import Checks, Work
from control.coordinator.limits import CLOSED, CORRECTABLE, CORRECTION, LISTED, OFFERED, STUCK, WITH_OPERATOR
from control.coordinator.machine import Refused
from control.ports import PortFailed

#: The receipt that the work may be offered: the driver's, before any worker is shown it.
ALLOWED = "allowed"


def _root(conn: sqlite3.Connection, request_id: str) -> sqlite3.Row:
    """The request whose work it is: a correction of a correction is one of the same request."""
    r = machine.row(conn, request_id)
    while r["origin"] == CORRECTION:
        r = machine.row(conn, r["follows"])
    return r


def _takes_it(conn: sqlite3.Connection, root: sqlite3.Row) -> sqlite3.Row:
    """The record whose state decides where a correction goes: one of this request's that is open, or the request."""
    found = conn.execute(
        "SELECT * FROM requests WHERE follows = ? AND origin = 'correction' AND state <> 'closed'", (root["id"],)
    ).fetchone()
    return found or root


def files(conn: sqlite3.Connection, request_id: str) -> list[dict[str, str]]:
    """The files the corrected request filed, each as the control last left it, whichever record did."""
    found = conn.execute(
        "SELECT file_id FROM request_filings WHERE request_id = ? AND state = 'done' ORDER BY rowid",
        (_root(conn, request_id)["id"],),
    )
    return _as_left(conn, [f[0] for f in found])


def delivered(conn: sqlite3.Connection, request_id: str) -> list[dict[str, str]]:
    """What the work on this record may be a new version of, each file as the control last left it. Of a correction,
    only what it may correct; of any other, what it filed itself and what every request it follows did, latest first."""
    if machine.row(conn, request_id)["origin"] == CORRECTION:
        return files(conn, request_id)
    found = conn.execute(
        "WITH RECURSIVE line (id) AS (SELECT :id UNION SELECT r.follows FROM requests r JOIN line ON r.id = line.id "
        "WHERE r.follows IS NOT NULL) SELECT file_id FROM request_filings WHERE request_id IN (SELECT id FROM line) "
        "AND state = 'done' ORDER BY rowid DESC",
        {"id": request_id},
    )
    return _as_left(conn, [f[0] for f in found])


def _as_left(conn: sqlite3.Connection, file_ids: list[str]) -> list[dict[str, str]]:
    last = (
        "SELECT file_id, name, item_sha256 AS sha256, folder_id, folder_path FROM request_filings "
        "WHERE file_id = ? AND state = 'done' ORDER BY rowid DESC LIMIT 1"
    )
    return [dict(conn.execute(last, (i,)).fetchone()) for i in dict.fromkeys(file_ids)]


def text(conn: sqlite3.Connection, request_id: str, upto: int) -> str:
    """What SMD said on this record, as far as its mail count stood at ``upto``."""
    found = conn.execute(
        "SELECT text FROM request_corrections WHERE request_id = ? AND seq <= ? ORDER BY seq", (request_id, upto)
    )
    return "\n\n".join(c["text"] for c in found)


def correct(
    conn: sqlite3.Connection, doors: Doors, checks: Checks, request_id: str, words: str, named: str, now: float
) -> dict[str, Any]:
    """Take the correction on record, or raise :class:`Refused` with nothing kept. ``named``: the caller's own id of it,
    the same when it asks again; with none, the same words are the same correction while that one is still open."""
    if not words.strip():
        raise Refused("empty_correction")
    with schema.tx(conn):
        root = _root(conn, request_id)
        if held := _known(conn, root["id"], words, named):
            return _said(held)
        r = _takes_it(conn, root)
        if root["control"] != LIVE:
            raise Refused("not_live")
        if r["state"] in (LISTED, WITH_OPERATOR) or (r["state"] == OFFERED and not _allowed(conn, r)):
            raise Refused("nothing_made_yet", state=r["state"])
        if r["state"] not in CORRECTABLE and not files(conn, root["id"]) and not _to_be_filed(doors, r):
            raise Refused("nothing_filed")
        name = named or machine.new_id(now)
        conn.execute(
            "INSERT INTO request_corrections (id, corrects, text, at) VALUES (?, ?, ?, ?)",
            (name, root["id"], words, now),
        )
        _place(conn, checks, _row(conn, name), now)
        return _said(_row(conn, name))


def place_waiting(conn: sqlite3.Connection, checks: Checks, now: float) -> bool:
    """Put each waiting correction where it can go now; whether any went. One the seat's checks stop goes on waiting."""
    moved = False
    for c in conn.execute("SELECT * FROM request_corrections WHERE request_id IS NULL ORDER BY n").fetchall():
        try:
            with schema.tx(conn):
                moved |= _place(conn, checks, c, now)
        except (Refused, PortFailed):
            continue
    return moved


def _place(conn: sqlite3.Connection, checks: Checks, c: sqlite3.Row, now: float) -> bool:
    root = _root(conn, c["corrects"])
    r, key = _takes_it(conn, root), f"correction:{c['id']}"
    if r["state"] in CORRECTABLE:
        seq, to = r["mail_seq"] + 1, OFFERED if r["state"] == STUCK else r["state"]
        machine.move(
            conn, r["id"], r["state"], to, machine.CORRECTOR, key, {"seq": seq}, now=now, sets={"mail_seq": seq}
        )
        return _on(conn, c["id"], r["id"], seq)
    if r["state"] != CLOSED or not files(conn, root["id"]):
        return False
    if why := checks.offering(Work(root["id"], CORRECTION, (), root["matter_id"], root["intake_class"], root["act"])):
        raise Refused("not_allowed", why=why)
    opened = machine.open_request(
        conn,
        control=root["control"],
        follows=root["id"],
        key=key,
        now=now,
        origin=CORRECTION,
        matter=root["matter_id"],
    )
    machine.move(conn, opened, OFFERED, OFFERED, machine.COORDINATOR, ALLOWED, now=now)
    return _on(conn, c["id"], opened, 1)


def _on(conn: sqlite3.Connection, name: str, request_id: str, seq: int) -> bool:
    conn.execute("UPDATE request_corrections SET request_id = ?, seq = ? WHERE id = ?", (request_id, seq, name))
    return True


def _row(conn: sqlite3.Connection, name: str) -> sqlite3.Row:
    return conn.execute("SELECT * FROM request_corrections WHERE id = ?", (name,)).fetchone()


def _known(conn: sqlite3.Connection, root: str, words: str, named: str) -> sqlite3.Row | None:
    if named:
        held = _row(conn, named)
        if held and (held["corrects"], held["text"]) != (root, words):
            raise Refused("key_reused")
        return held
    return conn.execute(
        "SELECT c.* FROM request_corrections c LEFT JOIN requests r ON r.id = c.request_id "
        "WHERE c.corrects = ? AND c.text = ? AND r.state IS NOT 'closed' ORDER BY c.n DESC LIMIT 1",
        (root, words),
    ).fetchone()


def _said(c: sqlite3.Row) -> dict[str, Any]:
    return {"correction_id": c["id"], "request_id": c["request_id"], "waits": c["request_id"] is None}


def _allowed(conn: sqlite3.Connection, r: sqlite3.Row) -> bool:
    return machine.receipt(conn, r["id"], ALLOWED) is not None


def _to_be_filed(doors: Doors, r: sqlite3.Row) -> bool:
    """Whether its result is made and files something. A request the Operator answered has none."""
    try:
        return r["state"] != CLOSED and bool(doors.items(r["id"]))
    except Refused:
        return False


def stop(conn: sqlite3.Connection, r: sqlite3.Row, code: str, now: float) -> None:
    """The firm has changed the file since, or removed it: nothing is filed, now or on a later pass, and it is raised.
    It ends when SMD says to leave it, in another correction, which the work then answers with ``refutes``."""
    facts = {"code": code, "flag": True}
    machine.move(conn, r["id"], r["state"], STUCK, machine.COORDINATOR, f"stopped:{r['pass_n']}", facts, now=now)


__all__ = ["ALLOWED", "correct", "delivered", "files", "place_waiting", "stop", "text"]
