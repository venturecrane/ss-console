"""Which record an email is on. Every email is listed on a record of its own first, so its listing is kept whatever
happens next; when Intake says it belongs to an open record, that record takes it in and its own is gone.
"""

from __future__ import annotations

import sqlite3
from dataclasses import dataclass
from typing import Any

from control.coordinator import machine, schema
from control.coordinator.limits import INTAKE_S, JOINABLE, OFFERED, STUCK
from control.coordinator.machine import Refused
from control.ports import Message

LIVE, SHADOW = "live", "shadow"

_FORGET = (
    "DELETE FROM request_conversations WHERE request_id = ?",
    "DELETE FROM request_waits WHERE request_id = ?",
    "DELETE FROM request_events WHERE request_id = ?",
)


@dataclass(frozen=True)
class Attached:
    request_id: str
    seq: int
    new: bool  # whether this listing is the email's first


def known(conn: sqlite3.Connection, email: Message) -> Attached | None:
    """The email's place, found by either of its two ids: the same message may reach a mailbox twice."""
    found = conn.execute(
        "SELECT request_id, seq FROM request_emails WHERE graph_id = ? OR internet_message_id = ?",
        (email.message_id, email.internet_message_id or None),
    ).fetchone()
    return Attached(found["request_id"], found["seq"], new=False) if found else None


def attach(conn: sqlite3.Connection, email: Message, *, now: float, control: str = LIVE) -> Attached:
    """List the email, on a record of its own. Listing it again changes nothing."""
    with schema.tx(conn):
        if found := known(conn, email):
            return found
        conversation = email.conversation_id or None
        request_id = _open(conn, conversation, email.message_id, control, _before(conn, conversation), now)
        conn.execute(
            "INSERT INTO request_emails (graph_id, internet_message_id, request_id, seq, conversation_id, sender, "
            "received_at, verdict_due_at) VALUES (?, ?, ?, 1, ?, ?, ?, ?)",
            (
                email.message_id,
                email.internet_message_id or None,
                request_id,
                conversation,
                email.sender,
                email.received_at,
                now + INTAKE_S,
            ),
        )
    return Attached(request_id, 1, new=True)


def joinable(conn: sqlite3.Connection, conversation: str | None, but: str) -> str:
    """The record of this conversation, other than ``but``, that its next email joins; or empty."""
    found = conn.execute(
        "SELECT request_id FROM request_conversations WHERE conversation_id = ? AND joinable = 1 AND request_id <> ?",
        (conversation, but),
    ).fetchone()
    return str(found[0]) if found else ""


def _before(conn: sqlite3.Connection, conversation: str | None) -> str | None:
    """The conversation's last request that takes no more mail: what a new one in it follows."""
    if joinable(conn, conversation, ""):
        return None
    found = conn.execute(
        "SELECT r.id FROM requests r JOIN request_conversations c ON c.request_id = r.id "
        "WHERE c.conversation_id = ? AND r.why IS NOT 'not_a_request' ORDER BY r.n DESC LIMIT 1",
        (conversation,),
    ).fetchone()
    return found[0] if found else None


def _open(
    conn: sqlite3.Connection, conversation: str | None, graph_id: str, control: str, follows: str | None, now: float
) -> str:
    request_id = machine.open_request(conn, control=control, follows=follows, key=f"email:{graph_id}", now=now)
    _speaks_for(conn, request_id, conversation)
    return request_id


def _speaks_for(conn: sqlite3.Connection, request_id: str, conversation: str | None) -> None:
    if conversation:
        free = not joinable(conn, conversation, request_id)
        conn.execute(
            "INSERT INTO request_conversations VALUES (?, ?, ?) ON CONFLICT (request_id, conversation_id) DO NOTHING",
            (request_id, conversation, int(free)),
        )


def join(conn: sqlite3.Connection, own: str, into: str, *, now: float, why: str) -> None:
    """Put a listed record's emails on ``into`` and remove it. Raises ``too_late`` when ``into`` takes no more mail.
    A stuck record is offered again: there is something new to look at."""
    with schema.tx(conn):
        held = machine.row(conn, into)
        if held["state"] not in JOINABLE:
            raise Refused("too_late", state=held["state"])
        emails = conn.execute("SELECT * FROM request_emails WHERE request_id = ? ORDER BY seq", (own,)).fetchall()
        # Its place in the conversation is given up before the other record takes it.
        for forget in _FORGET:
            conn.execute(forget, (own,))
        for email in emails:
            _add(conn, into, email, why, now)
        conn.execute("UPDATE requests SET follows = ? WHERE follows = ?", (into, own))
        for near in related(conn, own):
            relate(conn, into, near)
        conn.execute("DELETE FROM request_related WHERE request_id = ? OR other_id = ?", (own, own))
        conn.execute("DELETE FROM requests WHERE id = ?", (own,))


def _add(conn: sqlite3.Connection, into: str, email: sqlite3.Row, why: str, now: float) -> None:
    held = machine.row(conn, into)
    seq = held["mail_seq"] + 1
    conn.execute("UPDATE request_emails SET request_id = ?, seq = ? WHERE graph_id = ?", (into, seq, email["graph_id"]))
    _speaks_for(conn, into, email["conversation_id"])
    to = OFFERED if held["state"] == STUCK else held["state"]
    facts: dict[str, Any] = {"seq": seq, "why": why}
    key = f"email:{email['graph_id']}"
    machine.move(conn, into, held["state"], to, machine.POLLER, key, facts, now=now, sets={"mail_seq": seq})


def carry(conn: sqlite3.Connection, ended: str, seen: int, now: float) -> None:
    """Emails the ending did not cover each go on a record of their own that follows the ended one. Intake runs on
    them again, and the later of them join the first as any email of its conversation would."""
    held = machine.row(conn, ended)
    later = conn.execute("SELECT * FROM request_emails WHERE request_id = ? AND seq > ? ORDER BY seq", (ended, seen))
    for e in later.fetchall():
        request_id = _open(conn, e["conversation_id"], e["graph_id"], held["control"], ended, now)
        conn.execute(
            "UPDATE request_emails SET request_id = ?, seq = 1, near_json = '[]', ask_id = NULL, ask_handle = NULL, "
            "verdict_due_at = ? WHERE graph_id = ?",
            (request_id, now + INTAKE_S, e["graph_id"]),
        )


def relate(conn: sqlite3.Connection, request_id: str, other: str) -> None:
    if request_id != other:
        conn.execute("INSERT OR IGNORE INTO request_related VALUES (?, ?)", (request_id, other))


def related(conn: sqlite3.Connection, request_id: str) -> list[str]:
    """The records that may be the same ask, whichever of the two said so."""
    found = conn.execute(
        "SELECT r.id FROM requests r WHERE r.id IN (SELECT other_id FROM request_related WHERE request_id = ?) "
        "OR r.id IN (SELECT request_id FROM request_related WHERE other_id = ?) ORDER BY r.n",
        (request_id, request_id),
    )
    return [str(r["id"]) for r in found]
