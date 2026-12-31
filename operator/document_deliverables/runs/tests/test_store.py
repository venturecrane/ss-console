"""The store's guards, each with a falsifier showing the guard is what holds."""

from __future__ import annotations

import sqlite3
import subprocess
import sys
from pathlib import Path

import pytest

from document_deliverables.runs.core import events, intake, schema, states, store
from document_deliverables.runs.core.runner import Runner
from document_deliverables.runs.core.runtime import Runtime
from document_deliverables.runs.ports.errors import LeaseLost
from document_deliverables.runs.reference import scenarios
from document_deliverables.runs.reference.scenarios import schema as table
from document_deliverables.runs.reference.scenarios.schema_second import SECOND_TABLE_EVENTS

NOW = 1_800_000_000.0
OPERATOR = Path(__file__).resolve().parents[3]


def _task(rt: Runtime) -> int:
    return intake.submit(
        rt.store,
        rt.registry,
        kind="quick_answer",
        inputs={"question": "q"},
        routine_id="r",
        reply_to="someone",
        now=NOW,
    )


def test_vocabularies_match_the_scenario_table() -> None:
    assert set(events.EVENT_TYPES) == set(SECOND_TABLE_EVENTS)
    assert states.STATES == table.STATES and states.TERMINAL == table.TERMINAL_STATES
    assert set(states.REASON_CODES) == set(table.REASON_CODES)
    # The runner's own stop codes are the table's, less the one a kind declares for itself, plus
    # usage_limit, which no row reaches (tests/test_work_limits.py pins it).
    assert set(states.RUNNER_STOP_CODES) == set(table.STOP_CODES) - {"scripted_block"} | {"usage_limit"}


def test_every_transition_event_is_in_some_row() -> None:
    used = {ev for row in scenarios.ALL for ev in row.expect.events}
    assert {event for _, _, event in states.TRANSITIONS} <= used


def test_transition_refuses_a_change_absent_from_the_table(rt: Runtime, monkeypatch: pytest.MonkeyPatch) -> None:
    task_id = _task(rt)
    with pytest.raises(states.TransitionRefused), rt.store.tx() as conn:
        store.transition(conn, task_id, "finished", "finished", now=NOW)
    assert store.task(rt.store.conn, task_id)["state"] == "queued"
    # Falsifier: with the row added, the same call goes through, so the table is what refused it.
    monkeypatch.setattr(states, "TRANSITIONS", states.TRANSITIONS | {("queued", "finished", "finished")})
    with rt.store.tx() as conn:
        store.transition(conn, task_id, "finished", "finished", now=NOW)
    assert store.task(rt.store.conn, task_id)["state"] == "finished"


def test_an_ending_needs_its_reason_code(rt: Runtime, monkeypatch: pytest.MonkeyPatch) -> None:
    task_id = _task(rt)
    with pytest.raises(states.TransitionRefused), rt.store.tx() as conn:
        store.transition(conn, task_id, "stopped", "stopped", now=NOW)
    with pytest.raises(states.TransitionRefused), rt.store.tx() as conn:
        store.transition(conn, task_id, "stopped", "stopped", now=NOW, reason="cost_declined")
    with rt.store.tx() as conn:
        store.transition(conn, task_id, "stopped", "stopped", now=NOW, reason="stop_requested")
    # Falsifier: without the rule the check lets a bare ending through, and the table's CHECK is the last line.
    monkeypatch.setattr(states, "REASON_REQUIRED", ())
    states.check("queued", "stopped", "stopped", None)
    with pytest.raises(sqlite3.IntegrityError), rt.store.tx() as conn:
        conn.execute("UPDATE jobs SET reason_code = NULL WHERE id = ?", (task_id,))


def test_a_stale_epoch_write_raises_lease_lost(rt: Runtime) -> None:
    task_id = _task(rt)
    with rt.store.tx() as conn:
        epoch = store.transition(conn, task_id, "running", "claimed", now=NOW, bump_epoch=True)
    with pytest.raises(LeaseLost), rt.store.tx() as conn:
        store.fence(conn, task_id, epoch - 1)
    with pytest.raises(LeaseLost), rt.store.tx() as conn:
        store.transition(conn, task_id, "queued", "requeued", now=NOW, epoch=epoch - 1)
    # Falsifier: the current epoch passes the same fence.
    with rt.store.tx() as conn:
        store.fence(conn, task_id, epoch)
        store.transition(conn, task_id, "queued", "requeued", now=NOW, epoch=epoch)


def test_events_cannot_be_updated_or_deleted(rt: Runtime, tmp_path: Path) -> None:
    task_id = _task(rt)
    with pytest.raises(sqlite3.DatabaseError), rt.store.tx() as conn:
        conn.execute("UPDATE events SET type = 'finished' WHERE job_id = ?", (task_id,))
    with pytest.raises(sqlite3.DatabaseError), rt.store.tx() as conn:
        conn.execute("DELETE FROM events WHERE job_id = ?", (task_id,))
    assert events.types(rt.store.conn, task_id) == ["submitted"]
    # Falsifier: the triggers are what refuse; without them the same delete goes through.
    with rt.store.tx() as conn:
        conn.execute("DROP TRIGGER events_no_delete")
        conn.execute("DELETE FROM events WHERE job_id = ?", (task_id,))
    assert events.types(rt.store.conn, task_id) == []


def test_unknown_event_and_state_are_refused(rt: Runtime) -> None:
    with pytest.raises(events.UnknownEvent), rt.store.tx() as conn:
        events.append(conn, None, "vanished", NOW)
    task_id = _task(rt)
    with pytest.raises(sqlite3.IntegrityError), rt.store.tx() as conn:
        conn.execute("UPDATE jobs SET state = 'done' WHERE id = ?", (task_id,))
    for state in states.STATES:  # Falsifier: every real state passes the same CHECK.
        if state not in states.REASON_REQUIRED:
            with rt.store.tx() as conn:
                conn.execute("UPDATE jobs SET state = ? WHERE id = ?", (state, task_id))


_LOCKER = """
import sys
from document_deliverables.runs.core.store import RunnerLock, RunnerLocked
try:
    RunnerLock(sys.argv[1]).acquire()
except RunnerLocked:
    sys.exit(9)
"""


def _try_lock(path: Path) -> int:
    proc = subprocess.run(  # noqa: S603 - argv is the interpreter and a literal script; no shell
        [sys.executable, "-c", _LOCKER, str(path)], cwd=OPERATOR, capture_output=True, check=False
    )
    return proc.returncode


def test_a_second_runner_process_cannot_take_the_lock(tmp_path: Path) -> None:
    lock = store.RunnerLock(tmp_path / "runner.lock")
    lock.acquire()
    assert _try_lock(tmp_path / "runner.lock") == 9
    lock.release()
    # Falsifier: once released, the same second process takes it.
    assert _try_lock(tmp_path / "runner.lock") == 0


def test_startup_recovery_returns_running_tasks_to_queued(rt: Runtime) -> None:
    task_id = _task(rt)
    with rt.store.tx() as conn:
        epoch = store.transition(conn, task_id, "running", "claimed", now=NOW, bump_epoch=True)
    runner = Runner(rt)
    assert runner.start() == [task_id]
    try:
        row = store.task(rt.store.conn, task_id)
        assert (row["state"], int(row["lease_epoch"])) == ("queued", epoch + 1)
        assert events.types(rt.store.conn, task_id)[-1] == "recovered"
    finally:
        runner.close()


def test_a_store_fault_at_commit_changes_nothing(rt: Runtime) -> None:
    task_id = _task(rt)
    for fault in ("busy", "disk_full"):
        rt.store.inject_fault(fault)
        with pytest.raises(store.StoreFault), rt.store.tx() as conn:
            store.transition(conn, task_id, "running", "claimed", now=NOW, bump_epoch=True)
        assert store.task(rt.store.conn, task_id)["state"] == "queued"
        assert events.types(rt.store.conn, task_id) == ["submitted"]


def test_a_store_held_by_another_writer_is_a_store_fault(tmp_path: Path) -> None:
    quick = tuple(p if "busy_timeout" not in p else "PRAGMA busy_timeout=100" for p in schema.PRAGMAS)
    st = store.Store(tmp_path / "state.db", pragmas=quick)
    other = sqlite3.connect(str(tmp_path / "state.db"), isolation_level=None)
    other.execute("BEGIN IMMEDIATE")
    try:
        with pytest.raises(store.StoreFault), st.tx():
            pass
    finally:
        other.execute("ROLLBACK")
    with st.tx():
        pass  # Falsifier: with the other writer gone, the same transaction commits.


def test_migration_sets_the_version_once(tmp_path: Path) -> None:
    st = store.Store(tmp_path / "state.db")
    assert st.conn.execute("PRAGMA user_version").fetchone()[0] == len(schema.MIGRATIONS)
    assert schema.migrate(st.conn) == len(schema.MIGRATIONS)
    assert st.conn.execute("PRAGMA journal_mode").fetchone()[0] == "delete"


def test_sqlite_is_new_enough() -> None:
    """Risk 14: no STRICT and no RETURNING are used, so 3.24 (upsert-era) is the floor the schema needs."""
    assert sqlite3.sqlite_version_info >= (3, 24, 0)
    assert "STRICT" not in schema.MIGRATIONS[0] and "RETURNING" not in schema.MIGRATIONS[0]
