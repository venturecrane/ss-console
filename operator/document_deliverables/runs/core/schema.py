"""The runner's one SQLite file: pragmas, tables, and migrations by PRAGMA user_version.

Written only by runner code (the runner loop, and the intake and signal calls
that insert a task or a signal). Payloads hold ids and codes, never document
text; a document result is a path plus sha256. Money is integer micro-dollars.

No STRICT tables and no RETURNING: CI's Python may bundle an SQLite older than
either (plan, risk 14). The closed vocabularies are written out in CHECK
constraints; tests/test_store.py holds each list equal to its Python constant.
"""

from __future__ import annotations

import sqlite3

# journal_mode=DELETE for the reason workspace_broker/audit_ledger.py gives: a
# read-only reader on another uid never meets -wal/-shm files it cannot open.
# synchronous=FULL because a commit is a promise that a kill cannot take back.
PRAGMAS: tuple[str, ...] = (
    "PRAGMA journal_mode=DELETE",
    "PRAGMA synchronous=FULL",
    "PRAGMA foreign_keys=ON",
    "PRAGMA busy_timeout=5000",
)

_V1 = """
CREATE TABLE jobs (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    submit_key TEXT UNIQUE,
    kind TEXT NOT NULL,
    kind_version INTEGER NOT NULL,
    routine_id TEXT NOT NULL,
    reply_to TEXT,
    generation INTEGER NOT NULL DEFAULT 1,
    inputs_json TEXT NOT NULL,
    inputs_hash TEXT NOT NULL,
    state TEXT NOT NULL CHECK (state IN ('queued', 'running', 'waiting_client', 'waiting_approval',
        'waiting_help', 'finished', 'could_not', 'stopped')),
    reason_code TEXT,
    cursor_step TEXT,
    run_after REAL,
    attempt INTEGER NOT NULL DEFAULT 0,
    max_attempts INTEGER NOT NULL,
    help_round INTEGER NOT NULL DEFAULT 0,
    step_in INTEGER NOT NULL DEFAULT 0,
    stop_requested INTEGER NOT NULL DEFAULT 0,
    pending_rerun_json TEXT,
    lease_epoch INTEGER NOT NULL DEFAULT 0,
    created_at REAL NOT NULL,
    updated_at REAL NOT NULL,
    CHECK ((state IN ('could_not', 'stopped')) = (reason_code IS NOT NULL))
);
CREATE INDEX jobs_by_state ON jobs (state, id);

CREATE TABLE runs (
    job_id INTEGER NOT NULL REFERENCES jobs (id),
    generation INTEGER NOT NULL,
    cost_cap INTEGER NOT NULL,
    cost_granted INTEGER NOT NULL DEFAULT 0,
    allowance_override INTEGER NOT NULL DEFAULT 0,
    spent INTEGER NOT NULL DEFAULT 0,
    reserved INTEGER NOT NULL DEFAULT 0,
    presumed INTEGER NOT NULL DEFAULT 0,
    started_at REAL NOT NULL,
    PRIMARY KEY (job_id, generation)
);

CREATE TABLE attempts (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    job_id INTEGER NOT NULL REFERENCES jobs (id),
    generation INTEGER NOT NULL,
    step TEXT NOT NULL,
    number INTEGER NOT NULL,
    input_hash TEXT NOT NULL,
    started_at REAL NOT NULL,
    ended_at REAL,
    outcome TEXT
);

CREATE TABLE step_results (
    job_id INTEGER NOT NULL REFERENCES jobs (id),
    step TEXT NOT NULL,
    input_hash TEXT NOT NULL,
    generation INTEGER NOT NULL,
    result_json TEXT NOT NULL,
    result_hash TEXT NOT NULL,
    fingerprints_json TEXT NOT NULL DEFAULT '[]',
    source TEXT NOT NULL CHECK (source IN ('step', 'step_in')),
    committed_at REAL NOT NULL,
    PRIMARY KEY (job_id, step, input_hash)
);

CREATE TABLE calls (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    job_id INTEGER NOT NULL REFERENCES jobs (id),
    generation INTEGER NOT NULL,
    step TEXT NOT NULL,
    step_input_hash TEXT NOT NULL,
    call_key TEXT NOT NULL,
    request_hash TEXT NOT NULL,
    price INTEGER NOT NULL,
    reserved INTEGER NOT NULL DEFAULT 0,
    settled INTEGER,
    presumed INTEGER NOT NULL DEFAULT 0,
    reply_json TEXT,
    created_at REAL NOT NULL,
    settled_at REAL,
    UNIQUE (job_id, step, step_input_hash, call_key, request_hash)
);

CREATE TABLE checkpoints (
    job_id INTEGER NOT NULL REFERENCES jobs (id),
    step TEXT NOT NULL,
    input_hash TEXT NOT NULL,
    value_json TEXT NOT NULL,
    saved_at REAL NOT NULL,
    PRIMARY KEY (job_id, step, input_hash)
);

CREATE TABLE effects (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    job_id INTEGER NOT NULL REFERENCES jobs (id),
    generation INTEGER NOT NULL,
    step TEXT,
    idem_key TEXT NOT NULL UNIQUE,
    act TEXT NOT NULL CHECK (act IN ('tell', 'prepare', 'act', 'ask_helper', 'ask_approver')),
    verb TEXT NOT NULL,
    target TEXT NOT NULL,
    payload_json TEXT NOT NULL,
    level_at_stage TEXT CHECK (level_at_stage IS NULL OR level_at_stage IN ('surfaces', 'prepares', 'handles')),
    needs TEXT NOT NULL DEFAULT '[]',
    state TEXT NOT NULL CHECK (state IN ('held', 'pending', 'sent', 'confirmed', 'unknown', 'failed',
        'cancelled')),
    attempted INTEGER NOT NULL DEFAULT 0,
    receipt_json TEXT,
    staged_at REAL NOT NULL,
    updated_at REAL NOT NULL
);
CREATE INDEX effects_by_job ON effects (job_id, generation);

CREATE TABLE waits (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    job_id INTEGER NOT NULL REFERENCES jobs (id),
    generation INTEGER NOT NULL,
    step TEXT,
    wait_kind TEXT NOT NULL CHECK (wait_kind IN ('client_answer', 'cost_consent', 'approval')),
    code TEXT,
    effect_id INTEGER REFERENCES effects (id),
    limit_hit TEXT CHECK (limit_hit IS NULL OR limit_hit IN ('cap', 'allowance')),
    deadline REAL NOT NULL,
    state TEXT NOT NULL CHECK (state IN ('open', 'answered', 'expired', 'cancelled')),
    answer_json TEXT,
    opened_at REAL NOT NULL,
    closed_at REAL
);
CREATE INDEX waits_open ON waits (state, deadline);

CREATE TABLE help_requests (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    job_id INTEGER NOT NULL REFERENCES jobs (id),
    generation INTEGER NOT NULL,
    step TEXT,
    stop_code TEXT NOT NULL,
    tried TEXT NOT NULL DEFAULT '',
    mode TEXT NOT NULL CHECK (mode IN ('clear', 'step_in')),
    state TEXT NOT NULL CHECK (state IN ('open', 'cleared', 'stepped_in', 'expired', 'cancelled')),
    deadline REAL NOT NULL,
    step_in_deadline REAL,
    clearance_json TEXT,
    result_json TEXT,
    opened_at REAL NOT NULL,
    closed_at REAL
);
CREATE INDEX help_open ON help_requests (state, deadline);

-- Every help row is an obstacle from the moment it opens (D13): the list of things to fix.
CREATE VIEW obstacles AS
    SELECT id, job_id, generation, step, stop_code, tried, mode, state, clearance_json, opened_at, closed_at
    FROM help_requests;

CREATE TABLE signals (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    idem_key TEXT NOT NULL,
    job_id INTEGER NOT NULL REFERENCES jobs (id),
    type TEXT NOT NULL CHECK (type IN ('answer', 'approval', 'help_clear', 'help_step_in', 'stop', 'rerun')),
    payload_json TEXT NOT NULL,
    payload_hash TEXT NOT NULL,
    state TEXT NOT NULL CHECK (state IN ('new', 'applied', 'stored', 'ignored', 'duplicate', 'conflict')),
    received_at REAL NOT NULL,
    applied_at REAL
);
CREATE INDEX signals_by_key ON signals (idem_key);
CREATE INDEX signals_new ON signals (state, id);

CREATE TABLE allowance (
    id INTEGER PRIMARY KEY CHECK (id = 1),
    limit_micros INTEGER,
    spent INTEGER NOT NULL DEFAULT 0,
    reserved INTEGER NOT NULL DEFAULT 0
);
INSERT INTO allowance (id, limit_micros) VALUES (1, NULL);

CREATE TABLE control (
    id INTEGER PRIMARY KEY CHECK (id = 1),
    drain INTEGER NOT NULL DEFAULT 0,
    drain_at REAL
);
INSERT INTO control (id, drain) VALUES (1, 0);

CREATE TABLE events (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    job_id INTEGER REFERENCES jobs (id),
    type TEXT NOT NULL,
    at REAL NOT NULL,
    data_json TEXT
);
CREATE INDEX events_by_job ON events (job_id, id);
CREATE TRIGGER events_no_update BEFORE UPDATE ON events
    BEGIN SELECT RAISE(ABORT, 'events are append-only'); END;
CREATE TRIGGER events_no_delete BEFORE DELETE ON events
    BEGIN SELECT RAISE(ABORT, 'events are append-only'); END;
"""

# A checkpoint's save point in the step's calls: the newest call id of the step when the value was
# saved. After help, a step of single work runs runs anew every run made after it (work.py,
# set_aside_last_run). NULL on a checkpoint saved before this column: every run of the step then.
# An attempt's ``progressed``: it settled a successful work run of its own (not a replay). A run of
# usage-limit deferrals of a step is counted back to the last attempt that progressed (work.py).
_V2 = """
ALTER TABLE checkpoints ADD COLUMN call_mark INTEGER;
ALTER TABLE attempts ADD COLUMN progressed INTEGER NOT NULL DEFAULT 0;
"""

# The second agent (core/second.py). A call's request (its brief and reads), so a consult can be shown
# what the step's runs were asked. A help row a consult cleared (``cleared_by`` 'second') or declined
# (``second_json`` on a row a person then answers): the consult's answer and what it set aside, codes and
# the agent's words about the step, never a document. The obstacles view carries both: the fix list.
_V3 = """
ALTER TABLE calls ADD COLUMN request_json TEXT;
ALTER TABLE help_requests ADD COLUMN cleared_by TEXT;
ALTER TABLE help_requests ADD COLUMN second_json TEXT;
DROP VIEW obstacles;
CREATE VIEW obstacles AS
    SELECT id, job_id, generation, step, stop_code, tried, mode, state, clearance_json, opened_at, closed_at,
        cleared_by, second_json
    FROM help_requests;
"""

# The seat's ``limits.mode: proceed`` (Captain, 2026-12-08; core/spend.py ``set_proceed``): set, no reservation
# is refused for the task's cap or the month's allowance, and what the task went past is read on the seat
# (workspace_broker/task_measures.py). 0 on every file made before it: every limit binds, as it did.
_V4 = """
ALTER TABLE allowance ADD COLUMN proceed INTEGER NOT NULL DEFAULT 0;
"""

# One entry per schema version; entry i takes user_version i to i + 1.
MIGRATIONS: tuple[str, ...] = (_V1, _V2, _V3, _V4)

_VERSION_SET: tuple[str, ...] = (
    "PRAGMA user_version=1",
    "PRAGMA user_version=2",
    "PRAGMA user_version=3",
    "PRAGMA user_version=4",
)


def migrate(conn: sqlite3.Connection) -> int:
    """Bring the file to the newest version, each step in one transaction. Returns the version.

    The version is read again inside the write lock: two processes opening a new
    file at once (the runner, a submit, a signal) both see version 0 outside it,
    and only the first may migrate. The second finds the step done and skips it.
    """
    version = int(conn.execute("PRAGMA user_version").fetchone()[0])
    while version < len(MIGRATIONS):
        try:
            conn.execute("BEGIN IMMEDIATE")
            current = int(conn.execute("PRAGMA user_version").fetchone()[0])
            if current == version:
                for statement in _statements(MIGRATIONS[version]):
                    conn.execute(statement)
                conn.execute(_VERSION_SET[version])
                current = version + 1
            conn.execute("COMMIT")
        except BaseException:
            if conn.in_transaction:
                conn.execute("ROLLBACK")
            raise
        version = current
    return version


def _statements(script: str) -> list[str]:
    """Split a script on statement ends; executescript would commit on its own and break the transaction."""
    out: list[str] = []
    buf = ""
    for line in script.splitlines(keepends=True):
        if line.strip().startswith("--"):
            continue
        buf += line
        if sqlite3.complete_statement(buf):
            out.append(buf.strip())
            buf = ""
    if buf.strip():
        raise ValueError(f"an incomplete statement ends the migration: {buf.strip()[:60]}")
    return out
