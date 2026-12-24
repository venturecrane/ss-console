"""The record's one SQLite file: its tables, and the transaction every write is made in.

The file's path is the caller's. Nothing is kept in the module. ``request_replies.text``,
``request_results.manifest_json`` and ``request_corrections.text`` hold a client's words; the rest is ids, addresses,
codes, hashes and names.
"""

from __future__ import annotations

import sqlite3
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

VERSION = 1

# DELETE, not WAL: a reader on another uid meets no -wal or -shm file it cannot open. FULL: a commit is a promise.
_PRAGMAS = (
    "PRAGMA journal_mode=DELETE",
    "PRAGMA synchronous=FULL",
    "PRAGMA foreign_keys=ON",
)

_TABLES = (
    """CREATE TABLE requests (
        n INTEGER PRIMARY KEY AUTOINCREMENT,
        id TEXT NOT NULL UNIQUE,
        state TEXT NOT NULL,
        why TEXT,
        origin TEXT NOT NULL CHECK (origin IN ('email', 'correction')),
        control TEXT NOT NULL CHECK (control IN ('live', 'shadow')),
        pass_n INTEGER NOT NULL DEFAULT 0,
        mail_seq INTEGER NOT NULL DEFAULT 0,
        matter_id TEXT NOT NULL DEFAULT '',
        follows TEXT REFERENCES requests (id),
        intake_class TEXT NOT NULL DEFAULT '',
        act TEXT NOT NULL DEFAULT '',
        heartbeat_at REAL,
        tries INTEGER NOT NULL DEFAULT 0,
        refusals INTEGER NOT NULL DEFAULT 0,
        next_try_at REAL,
        opened_at REAL NOT NULL,
        closed_at REAL,
        CHECK (origin <> 'correction' OR follows IS NOT NULL),
        CHECK ((state = 'closed') = (closed_at IS NOT NULL)),
        CHECK ((state = 'closed') = (why IS NOT NULL))
    )""",
    """CREATE TABLE request_conversations (
        request_id TEXT NOT NULL REFERENCES requests (id),
        conversation_id TEXT NOT NULL,
        joinable INTEGER NOT NULL CHECK (joinable IN (0, 1)),
        PRIMARY KEY (request_id, conversation_id)
    )""",
    # A conversation's next email joins one record at most, whatever else is still open in it.
    "CREATE UNIQUE INDEX one_joinable_per_conversation ON request_conversations (conversation_id) WHERE joinable = 1",
    # Read both ways round. beside 0: they may be one ask, and Intake could not say so. beside 1: the one is a plain
    # question asked while the other was open, so they are surely two.
    """CREATE TABLE request_related (
        request_id TEXT NOT NULL REFERENCES requests (id),
        other_id TEXT NOT NULL REFERENCES requests (id),
        beside INTEGER NOT NULL CHECK (beside IN (0, 1)),
        PRIMARY KEY (request_id, other_id)
    )""",
    """CREATE TABLE request_emails (
        graph_id TEXT PRIMARY KEY,
        internet_message_id TEXT UNIQUE,
        request_id TEXT NOT NULL REFERENCES requests (id),
        seq INTEGER NOT NULL,
        conversation_id TEXT,
        sender TEXT NOT NULL,
        received_at TEXT NOT NULL,
        near_json TEXT NOT NULL DEFAULT '[]',
        ask_id TEXT,
        ask_handle TEXT,
        verdict_due_at REAL NOT NULL,
        intake_class TEXT NOT NULL DEFAULT '',
        act TEXT NOT NULL DEFAULT '',
        UNIQUE (request_id, seq)
    )""",
    # SMD's word on delivered work. request_id: the record it is on, whose emails it is counted with; NULL while it
    # waits for the request it corrects to close.
    """CREATE TABLE request_corrections (
        n INTEGER PRIMARY KEY AUTOINCREMENT,
        id TEXT NOT NULL UNIQUE,
        corrects TEXT NOT NULL REFERENCES requests (id),
        request_id TEXT REFERENCES requests (id),
        seq INTEGER,
        text TEXT NOT NULL,
        at REAL NOT NULL,
        CHECK ((request_id IS NULL) = (seq IS NULL)),
        UNIQUE (request_id, seq)
    )""",
    """CREATE TABLE request_events (
        request_id TEXT NOT NULL REFERENCES requests (id),
        n INTEGER NOT NULL,
        at REAL NOT NULL,
        by TEXT NOT NULL,
        from_state TEXT NOT NULL,
        to_state TEXT NOT NULL,
        pass_n INTEGER NOT NULL,
        key TEXT NOT NULL,
        facts_json TEXT NOT NULL,
        PRIMARY KEY (request_id, n),
        UNIQUE (request_id, key)
    )""",
    """CREATE TABLE request_waits (
        request_id TEXT NOT NULL REFERENCES requests (id),
        limit_name TEXT NOT NULL,
        due_at REAL NOT NULL,
        PRIMARY KEY (request_id, limit_name)
    )""",
    # The accepted result of the pass that is current; a later pass's takes its place.
    """CREATE TABLE request_results (
        request_id TEXT PRIMARY KEY REFERENCES requests (id),
        pass_n INTEGER NOT NULL,
        result_sha TEXT NOT NULL,
        mail_seq_seen INTEGER NOT NULL,
        manifest_json TEXT NOT NULL
    )""",
    # begun: the practice system gave the file its id, kept here before any bytes move.
    """CREATE TABLE request_filings (
        request_id TEXT NOT NULL REFERENCES requests (id),
        item_sha256 TEXT NOT NULL,
        name TEXT NOT NULL,
        asked_for TEXT NOT NULL,
        folder_id TEXT NOT NULL,
        folder_path TEXT NOT NULL,
        file_id TEXT NOT NULL DEFAULT '',
        bytes INTEGER NOT NULL,
        state TEXT NOT NULL CHECK (state IN ('claimed', 'begun', 'done')),
        PRIMARY KEY (request_id, item_sha256, name, asked_for)
    )""",
    # An act on the matter's own files. key: the pass and the act itself, so asked again it is the same one.
    """CREATE TABLE request_acts (
        request_id TEXT NOT NULL REFERENCES requests (id),
        key TEXT NOT NULL,
        do TEXT NOT NULL CHECK (do IN ('move_file', 'make_folder')),
        target_id TEXT NOT NULL,
        state TEXT NOT NULL CHECK (state IN ('begun', 'done')),
        PRIMARY KEY (request_id, key)
    )""",
    """CREATE TABLE request_replies (
        request_id TEXT PRIMARY KEY REFERENCES requests (id),
        to_graph_id TEXT NOT NULL,
        recipient TEXT NOT NULL,
        text TEXT NOT NULL,
        text_sha256 TEXT NOT NULL,
        sent_id TEXT NOT NULL DEFAULT '',
        by TEXT NOT NULL CHECK (by IN ('operator', 'coordinator')),
        state TEXT NOT NULL CHECK (state IN ('claimed', 'unknown', 'lost', 'sent')),
        claimed_at REAL NOT NULL,
        sent_at REAL
    )""",
    "CREATE TABLE clock (id INTEGER PRIMARY KEY CHECK (id = 1), last_tick_at REAL NOT NULL)",
)


def connect(path: Path | str) -> sqlite3.Connection:
    """The store at ``path``, made when it is not there."""
    conn = sqlite3.connect(str(path), isolation_level=None, timeout=5.0)
    conn.row_factory = sqlite3.Row
    for pragma in _PRAGMAS:
        conn.execute(pragma)
    with tx(conn):
        have = int(conn.execute("PRAGMA user_version").fetchone()[0])
        if have == 0:
            for table in _TABLES:
                conn.execute(table)
            conn.execute("PRAGMA user_version = 1")
        elif have != VERSION:
            raise RuntimeError(f"the store is at version {have}, this code reads {VERSION}")
    return conn


def connect_read_only(path: Path | str) -> sqlite3.Connection:
    conn = sqlite3.connect(f"{Path(path).resolve().as_uri()}?mode=ro", uri=True, isolation_level=None, timeout=5.0)
    conn.row_factory = sqlite3.Row
    return conn


@contextmanager
def tx(conn: sqlite3.Connection) -> Iterator[None]:
    """One BEGIN IMMEDIATE transaction, all or nothing. Inside another it joins that one."""
    if conn.in_transaction:
        yield
        return
    conn.execute("BEGIN IMMEDIATE")
    try:
        yield
    except BaseException:
        conn.execute("ROLLBACK")
        raise
    conn.execute("COMMIT")
