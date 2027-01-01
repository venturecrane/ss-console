"""The store: one connection, BEGIN IMMEDIATE transactions, the one transition(), epoch fences,
the process lock and startup recovery.

Every transition is one transaction holding the state change, its event and
whatever rides with it. Every write on a claimed task carries
``WHERE id=? AND lease_epoch=?``; zero rows means another owner took the task
and raises LeaseLost. One runner process per database, held by flock: at
startup, under the lock, every running task goes back to queued with its epoch
bumped, so recovery never waits on a timer and there is no lease expiry.
"""

from __future__ import annotations

import fcntl
import json
import os
import sqlite3
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import Any

from document_deliverables.runs.core import events, schema, states
from document_deliverables.runs.ports.errors import LeaseLost

_FAULT_MESSAGES = {"busy": "database is locked", "disk_full": "database or disk is full"}


class StoreFault(Exception):
    """The store stayed busy past the timeout, or the disk is full. The transaction rolled back."""


class RunnerLocked(Exception):
    """Another runner process holds this database."""


def _is_fault(exc: sqlite3.OperationalError) -> bool:
    text = str(exc).lower()
    return "locked" in text or "busy" in text or "disk is full" in text


class Store:
    def __init__(self, path: Path | str, *, pragmas: tuple[str, ...] = schema.PRAGMAS) -> None:
        self.path = Path(path)
        self._conn = sqlite3.connect(str(self.path), isolation_level=None, timeout=5.0)
        self._conn.row_factory = sqlite3.Row
        for pragma in pragmas:
            self._conn.execute(pragma)
        schema.migrate(self._conn)
        self._fault: str | None = None

    @property
    def conn(self) -> sqlite3.Connection:
        """For reads outside a transaction. Writes go through tx()."""
        return self._conn

    def close(self) -> None:
        self._conn.close()

    def inject_fault(self, fault: str) -> None:
        """The next commit fails once with this fault (the harness's InjectStoreFault)."""
        if fault not in _FAULT_MESSAGES:
            raise ValueError(fault)
        self._fault = fault

    @contextmanager
    def tx(self) -> Iterator[sqlite3.Connection]:
        conn = self._conn
        try:
            conn.execute("BEGIN IMMEDIATE")
        except sqlite3.OperationalError as exc:
            if _is_fault(exc):
                raise StoreFault(str(exc)) from exc
            raise
        try:
            yield conn
            if self._fault is not None:
                fault, self._fault = self._fault, None
                raise sqlite3.OperationalError(_FAULT_MESSAGES[fault])
            conn.execute("COMMIT")
        except BaseException as exc:
            if conn.in_transaction:
                conn.execute("ROLLBACK")
            if isinstance(exc, sqlite3.OperationalError) and _is_fault(exc):
                raise StoreFault(str(exc)) from exc
            raise


def task(conn: sqlite3.Connection, task_id: int) -> sqlite3.Row:
    row = conn.execute("SELECT * FROM jobs WHERE id = ?", (task_id,)).fetchone()
    if row is None:
        raise KeyError(f"no task {task_id}")
    return row


def fence(conn: sqlite3.Connection, task_id: int, epoch: int) -> None:
    """Prove the caller still holds the task's lease inside its transaction."""
    cur = conn.execute("UPDATE jobs SET updated_at = updated_at WHERE id = ? AND lease_epoch = ?", (task_id, epoch))
    if cur.rowcount != 1:
        raise LeaseLost(f"task {task_id} is no longer at epoch {epoch}")


def transition(
    conn: sqlite3.Connection,
    task_id: int,
    to: str,
    event: str,
    *,
    now: float,
    epoch: int | None = None,
    reason: str | None = None,
    data: dict[str, Any] | None = None,
    bump_epoch: bool = False,
) -> int:
    """The one writer of jobs.state. Refuses anything not in states.TRANSITIONS. Returns the epoch after."""
    row = conn.execute("SELECT state, lease_epoch FROM jobs WHERE id = ?", (task_id,)).fetchone()
    if row is None:
        raise KeyError(f"no task {task_id}")
    current = int(row["lease_epoch"])
    if epoch is not None and current != epoch:
        raise LeaseLost(f"task {task_id} is at epoch {current}, not {epoch}")
    states.check(row["state"], to, event, reason)
    bump = 1 if bump_epoch else 0
    cur = conn.execute(
        "UPDATE jobs SET state = ?, reason_code = ?, lease_epoch = lease_epoch + ?, updated_at = ? "
        "WHERE id = ? AND lease_epoch = ?",
        (to, reason, bump, now, task_id, current),
    )
    if cur.rowcount != 1:
        raise LeaseLost(f"task {task_id} moved during its transition")
    events.append(conn, task_id, event, now, data)
    return current + bump


def insert_task(
    conn: sqlite3.Connection,
    *,
    submit_key: str | None,
    kind: str,
    kind_version: int,
    routine_id: str,
    reply_to: str | None,
    inputs: dict[str, Any],
    inputs_hash: str,
    max_attempts: int,
    cost_cap: int,
    now: float,
) -> int:
    """Insert a queued task, its first run and its `submitted` event (the table's creation row)."""
    states.check(states.NEW, "queued", "submitted", None)
    cur = conn.execute(
        "INSERT INTO jobs (submit_key, kind, kind_version, routine_id, reply_to, inputs_json, inputs_hash, state, "
        "max_attempts, created_at, updated_at) VALUES (?, ?, ?, ?, ?, ?, ?, 'queued', ?, ?, ?)",
        (
            submit_key,
            kind,
            kind_version,
            routine_id,
            reply_to,
            json.dumps(inputs, sort_keys=True),
            inputs_hash,
            max_attempts,
            now,
            now,
        ),
    )
    task_id = int(cur.lastrowid or 0)
    conn.execute(
        "INSERT INTO runs (job_id, generation, cost_cap, started_at) VALUES (?, 1, ?, ?)", (task_id, cost_cap, now)
    )
    events.append(conn, task_id, "submitted", now, {"kind": kind})
    return task_id


def recover(store: Store, now: float) -> list[int]:
    """Under the runner lock: every running task back to queued, epoch bumped, event `recovered`.

    In the same transaction every call the task reserved and never settled
    becomes presumed spend: the kill may have come after the provider was paid.
    Doing it here, not when the step next asks the same call, means a retry that
    asks something different (risk 10) cannot leave the reservation behind.
    """
    with store.tx() as conn:
        ids = [int(r[0]) for r in conn.execute("SELECT id FROM jobs WHERE state = 'running' ORDER BY id")]
        for task_id in ids:
            transition(conn, task_id, "queued", "recovered", now=now, bump_epoch=True)
            presume_reserved(conn, task_id)
    return ids


def presume_reserved(conn: sqlite3.Connection, task_id: int) -> None:
    """Move every reserved, unsettled call of the task to presumed, in the calls, runs and the allowance."""
    rows = conn.execute(
        "SELECT id, generation, reserved FROM calls WHERE job_id = ? AND reserved > 0 AND settled IS NULL", (task_id,)
    ).fetchall()
    for call_id, generation, reserved in rows:
        conn.execute("UPDATE calls SET presumed = presumed + reserved, reserved = 0 WHERE id = ?", (call_id,))
        conn.execute(
            "UPDATE runs SET reserved = reserved - ?, presumed = presumed + ? WHERE job_id = ? AND generation = ?",
            (reserved, reserved, task_id, generation),
        )
        conn.execute(
            "UPDATE allowance SET reserved = reserved - ?, spent = spent + ? WHERE id = 1", (reserved, reserved)
        )


class RunnerLock:
    """flock on a file beside the database. Held for the life of the runner process."""

    def __init__(self, path: Path | str) -> None:
        self.path = Path(path)
        self._fd: int | None = None

    def acquire(self) -> None:
        fd = os.open(self.path, os.O_RDWR | os.O_CREAT, 0o600)
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError as exc:
            os.close(fd)
            raise RunnerLocked(f"another runner holds {self.path}") from exc
        self._fd = fd

    def release(self) -> None:
        if self._fd is not None:
            fcntl.flock(self._fd, fcntl.LOCK_UN)
            os.close(self._fd)
            self._fd = None
