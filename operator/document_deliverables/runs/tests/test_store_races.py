"""Races and leftovers at the store: two openers of a new file, two submits with one key, and the
reservations a kill leaves behind (review findings 1, 3 and 10d)."""

from __future__ import annotations

import sqlite3
import subprocess
import sys
from pathlib import Path
from typing import Any

from document_deliverables.runs.core import schema, spend, steps, store
from document_deliverables.runs.core.runtime import Runtime
from document_deliverables.runs.tests._support import OPERATOR, claim, make_runtime, submit


class _RacedConnection:
    """Another process migrates the file between this connection's version read and its BEGIN IMMEDIATE."""

    def __init__(self, conn: sqlite3.Connection, other: sqlite3.Connection) -> None:
        self._conn, self._other, self._raced = conn, other, False

    @property
    def in_transaction(self) -> bool:
        return self._conn.in_transaction

    def execute(self, sql: str, *args: Any) -> Any:
        cursor = self._conn.execute(sql, *args)
        if sql == "PRAGMA user_version" and not self._raced:
            self._raced = True
            rows = cursor.fetchall()
            schema.migrate(self._other)
            return _Rows(rows)
        return cursor


class _Rows:
    def __init__(self, rows: list[Any]) -> None:
        self._rows = rows

    def fetchone(self) -> Any:
        return self._rows[0]


def test_a_migration_raced_by_another_opener_is_skipped(tmp_path: Path) -> None:
    path = str(tmp_path / "state.db")
    mine = sqlite3.connect(path, isolation_level=None, timeout=5)
    other = sqlite3.connect(path, isolation_level=None, timeout=5)
    raced = _RacedConnection(mine, other)
    assert schema.migrate(raced) == len(schema.MIGRATIONS)  # type: ignore[arg-type]  # duck-typed connection
    assert mine.execute("SELECT COUNT(*) FROM allowance").fetchone()[0] == 1


_SUBMIT = """
import sys
from pathlib import Path
from document_deliverables.runs.core import intake
from document_deliverables.runs.core.registry import Registry
from document_deliverables.runs.core.store import Store
state = Path(sys.argv[1])
st = Store(state / "state.db")
reg = Registry([Path(sys.argv[2])])
print(intake.submit(st, reg, kind="quick_answer", inputs={"question": "q"}, routine_id="r", reply_to="x",
                    now=1.0, submit_key="one-key"))
"""


def test_two_processes_submitting_one_key_on_a_new_file_get_one_task(tmp_path: Path) -> None:
    """Two real processes, started together on a fresh state file, ten times over."""
    kinds = OPERATOR / "document_deliverables" / "runs" / "reference" / "kinds"
    for trial in range(10):
        state = tmp_path / str(trial)
        state.mkdir()
        procs = [
            subprocess.Popen(  # noqa: S603 - argv is the interpreter and a literal script; no shell
                [sys.executable, "-c", _SUBMIT, str(state), str(kinds)],
                cwd=OPERATOR,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                text=True,
            )
            for _ in range(2)
        ]
        results = [p.communicate(timeout=60) for p in procs]
        codes = [p.returncode for p in procs]
        assert codes == [0, 0], (trial, [err[-600:] for _, err in results])
        assert results[0][0].strip() == results[1][0].strip() == "1", trial


def test_recovery_presumes_every_reservation_a_kill_left(tmp_path: Path) -> None:
    """A retry that asks something different never meets the old reservation; recovery must count it."""
    rt: Runtime = make_runtime(tmp_path)
    task_id = submit(rt, "scripted", {"label": "x", "vary_calls": True})
    run = steps.begin_attempt(rt, claim(rt, task_id, cursor="work"), "work")
    spend._reserve(rt, run, "work", "hash-a", 1000, None)  # reserved, then the process is killed
    store.recover(rt.store, rt.now())
    run = steps.begin_attempt(rt, claim(rt, task_id), "work")
    spend.ctx_model(rt, run, "work", {"attempt": 2})
    runs = rt.store.conn.execute("SELECT spent, reserved, presumed FROM runs WHERE job_id = ?", (task_id,)).fetchone()
    allowance = rt.store.conn.execute("SELECT spent, reserved FROM allowance").fetchone()
    assert tuple(runs) == (100_000, 0, 1000)
    assert tuple(allowance) == (101_000, 0)
    assert spend.spend_of(rt.store.conn, task_id) == 101_000
