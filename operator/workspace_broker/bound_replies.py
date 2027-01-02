"""The durable once-only record for the verified reply binding (reply_binding.py).

Its own module so the ORDINARY reply verb (transmit_verbs.msgraph) can consult
it without importing the binding: once an email has had its bound reply, a
held inbound reply released afterwards must not answer it a second time.

One row per binding key, in the broker-owned audit DB file:

    claimed     taken immediately before the POST; nothing has been sent yet
    sent        the POST returned
    unknown     the POST was attempted and failed in transport: it may have
                been delivered, so the claim stays and a person decides

The claim is taken AT the POST (reply_binding.py), so a refusal or a lookup
failure before it never spends the one reply. A POST Graph refuses with a 4xx,
with nothing in Sent Items since, is RELEASED (the row deleted).

A key names the kind it is bound to, which a later release says another way: every statement here asks for
both spellings, so a reply claimed under either is claimed.
"""

from __future__ import annotations

import logging
import sqlite3
from collections.abc import Callable
from typing import Any

from records_contract import both_names

from core.recorder.ids import iso_utc as _iso_utc

logger = logging.getLogger(__name__)

CREATE_SQL = (
    "CREATE TABLE IF NOT EXISTS bound_replies ("
    "binding_key TEXT PRIMARY KEY, "
    "graph_message_id TEXT NOT NULL, "
    "internet_message_id TEXT NOT NULL, "
    "claimed_at TEXT NOT NULL, "
    "session_id TEXT, "
    "outcome TEXT NOT NULL DEFAULT 'claimed'"
    ")"
)
CREATE_INDEX_SQL = "CREATE INDEX IF NOT EXISTS idx_bound_replies_graph ON bound_replies(graph_message_id)"


def _connect(db_path: str) -> sqlite3.Connection:
    conn = sqlite3.connect(db_path, timeout=5.0)
    conn.execute("PRAGMA journal_mode=DELETE")
    conn.execute("PRAGMA busy_timeout=5000")
    conn.execute(CREATE_SQL)
    conn.execute(CREATE_INDEX_SQL)
    # ``located`` (proven delivery, 2026-10-13): whether the send's own Sent
    # Items lookup found the message by its audit header
    # (``msgraph_ops._locate_sent``). NULL until a ``sent`` is settled, and on
    # rows written before the column. The runner daemon's reply watch reads it
    # (``delivery_proof.reply_rows``): a POST that returned is the vendor
    # accepting, not the requester's mailbox receiving.
    cols = {r[1] for r in conn.execute("PRAGMA table_info(bound_replies)")}
    if "located" not in cols:
        conn.execute("ALTER TABLE bound_replies ADD COLUMN located INTEGER")
    return conn


def claimed(db_path: str, key: str) -> bool:
    conn = _connect(db_path)
    try:
        return (
            conn.execute(
                "SELECT 1 FROM bound_replies WHERE binding_key IN (?, ?)", both_names.spellings(key)
            ).fetchone()
            is not None
        )
    finally:
        conn.close()


def claimed_for_graph_id(db_path: str, graph_message_id: str) -> bool:
    """Whether ANY bound reply has been claimed against this email."""
    if not graph_message_id:
        return False
    conn = _connect(db_path)
    try:
        row = conn.execute("SELECT 1 FROM bound_replies WHERE graph_message_id=?", (graph_message_id,)).fetchone()
        return row is not None
    finally:
        conn.close()


def no_reply_handed_answered(db_path: str, internet_message_id: str) -> bool:
    """Whether the workspace has answered this email as a request NOTHING had answered. Then the whole
    email was its to answer. A handed request for another reason (one ask of the email, passed on at intake) says
    nothing about the email's other asks, so a task's own reply still goes. Keyed on the RFC id, which a
    message keeps when it is moved between folders."""
    conn = _connect(db_path)
    try:
        keys = conn.execute(
            "SELECT binding_key FROM bound_replies WHERE internet_message_id = ?", (internet_message_id,)
        ).fetchall()
        rows = [str(k).split(":")[1] for (k,) in keys if both_names.heard(str(k)).startswith("handed_task:")]
        return any(
            conn.execute("SELECT 1 FROM smd_owed WHERE id = ? AND reason = 'no_reply'", (row,)).fetchone()
            for row in rows
        )
    finally:
        conn.close()


def claim(db_path: str, key: str, graph_message_id: str, internet_message_id: str, session_id: str) -> bool:
    """True exactly once per key, in either spelling: one statement, under the PRIMARY KEY, is the compare-and-set."""
    conn = _connect(db_path)
    try:
        cur = conn.execute(
            "INSERT OR IGNORE INTO bound_replies "
            "(binding_key, graph_message_id, internet_message_id, claimed_at, session_id) "
            "SELECT ?,?,?,?,? WHERE NOT EXISTS (SELECT 1 FROM bound_replies WHERE binding_key IN (?, ?))",
            (
                both_names.stored_word(key),
                graph_message_id,
                internet_message_id,
                _iso_utc(),
                session_id or None,
                *both_names.spellings(key),
            ),
        )
        conn.commit()
        return cur.rowcount == 1
    finally:
        conn.close()


def release(db_path: str, key: str) -> None:
    """Undo a claim whose POST Graph refused outright (a 4xx, nothing sent,
    and nothing in Sent Items): the one reply stays available."""
    conn = _connect(db_path)
    try:
        conn.execute("DELETE FROM bound_replies WHERE binding_key IN (?, ?)", both_names.spellings(key))
        conn.commit()
    finally:
        conn.close()


def outcome(db_path: str, key: str) -> str | None:
    """The key's recorded outcome (claimed, sent, unknown), or None when unclaimed."""
    conn = _connect(db_path)
    try:
        row = conn.execute(
            "SELECT outcome FROM bound_replies WHERE binding_key IN (?, ?)", both_names.spellings(key)
        ).fetchone()
        return str(row[0]) if row else None
    finally:
        conn.close()


def settled(db_path: str, key: str) -> tuple[str, bool | None] | None:
    """The key's (outcome, located), or None when unclaimed. ``located`` is
    None until a ``sent`` is settled with its Sent Items lookup, and on rows
    written before the column."""
    conn = _connect(db_path)
    try:
        row = conn.execute(
            "SELECT outcome, located FROM bound_replies WHERE binding_key IN (?, ?)", both_names.spellings(key)
        ).fetchone()
    finally:
        conn.close()
    if row is None:
        return None
    return str(row[0]), None if row[1] is None else bool(row[1])


def asked_again(outcome: str) -> str:
    """What a repeat ask for a claimed reply is told. ``already_sent`` only when it is settled ``sent``: a claim left
    ``unknown``, or never settled (the broker stopped mid-POST), may have gone or not, so it is never sent again and
    never called sent; a person decides."""
    return "already_sent" if outcome == "sent" else "unknown"


def spent(db_path: str, key: str, who: str, reply: str) -> tuple[str, str] | None:
    """Why ``who`` gets no further ``reply``: (the sentence, its ``BindingRefused.code``). None: it is unclaimed."""
    state = outcome(db_path, key)
    if state is None:
        return None
    if asked_again(state) == "already_sent":
        return f"{who} has already had its {reply}", "already_replied"
    return (
        f"{who} had its {reply} attempted, and whether it went is not known; it is never resent, and a person looks "
        "in Sent Items",
        "reply_unknown",
    )


def unreplied(ledger: Any, ident: str, key: str) -> bool:
    """Whether a task's own ledger still shows this outcome unreplied: what its ``mark_replied`` would answer, read and
    never written. The mark is the reply's time, written once the reply went (``went``); the claim holds the one reply."""
    row = ledger.read(ident)
    if row is None:
        return False
    return row["reply_key"] != key if row["reply_key"] else not row["reply_sent_at"]


def went(ledger: Callable[[], Any], ident: str, key: str) -> None:
    """The reply went: its time, on the task's own ledger, before the claim settles. The message is gone, so a time
    that could not be written is logged and is never a failed send."""
    try:
        ledger().mark_replied(ident, key)
    except Exception:
        logger.exception("could not record the time of the reply for %s", ident)


def settle(db_path: str, key: str, outcome: str, located: bool | None = None) -> None:
    if outcome not in ("sent", "unknown"):
        raise ValueError(f"unknown bound reply outcome {outcome!r}")
    conn = _connect(db_path)
    try:
        conn.execute(
            "UPDATE bound_replies SET outcome=?, located=? WHERE binding_key IN (?, ?)",
            (outcome, None if located is None else int(bool(located)), *both_names.spellings(key)),
        )
        conn.commit()
    finally:
        conn.close()


__all__ = [
    "asked_again",
    "claim",
    "claimed",
    "claimed_for_graph_id",
    "outcome",
    "release",
    "settle",
    "settled",
    "spent",
    "unreplied",
    "went",
]
