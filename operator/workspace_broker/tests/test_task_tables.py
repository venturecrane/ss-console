"""The task tables are renamed at boot, forward and back, with nothing lost (``workspace_broker/task_tables.py``)."""

from __future__ import annotations

import datetime as dt
import importlib
import importlib.util
import pkgutil
import re
import sqlite3
import sys
from pathlib import Path

import pytest

import workspace_broker
from workspace_broker import medchron_identity, medchron_redo, task_tables
from workspace_broker.work_kind_ledger import WorkKindLedger

OLD, NEW = 0, 1


def _ledgers(of: type = WorkKindLedger) -> set[type]:
    """Every ledger the broker has, found from the code so a new one is never left out of these tests."""
    for module in pkgutil.iter_modules(workspace_broker.__path__):
        if module.name.endswith("_ledger"):
            importlib.import_module(f"workspace_broker.{module.name}")
    below = {c for sub in of.__subclasses__() for c in _ledgers(sub)}
    return below | ({of} if "JOBS" in vars(of) and of is not WorkKindLedger else set())


LEDGERS = sorted(_ledgers(), key=lambda c: c.__name__)


def open_ledgers(path: Path) -> None:
    """What the broker's own code makes in an audit database."""
    for ledger in LEDGERS:
        ledger(str(path))
    with sqlite3.connect(path) as conn:
        conn.execute(medchron_identity.CREATE_SQL)
        conn.execute(medchron_redo.CREATE_SQL)
        if not conn.execute("SELECT 1 FROM sqlite_master WHERE name = 'records_jobs'").fetchone():
            conn.execute(
                "CREATE TABLE records_jobs (job_id TEXT PRIMARY KEY, request_ref TEXT, created_at TEXT)"
            )  # history


@pytest.fixture
def db(tmp_path: Path) -> sqlite3.Connection:
    open_ledgers(tmp_path / "audit.db")
    conn = sqlite3.connect(tmp_path / "audit.db")
    for count, name in enumerate(task_tables.TABLES, start=1):
        columns = conn.execute(f"PRAGMA table_info({name})").fetchall()
        for n in range(count):
            values = [n if "INT" in kind else f"{column}-{n}" for _, column, kind, *_ in columns]
            conn.execute(f"INSERT INTO {name} VALUES ({', '.join('?' * len(columns))})", values)  # noqa: S608 - table names come only from TABLES
    conn.commit()
    return conn


def rows(conn: sqlite3.Connection, side: int) -> dict[str, list]:
    return {pair[OLD]: conn.execute(f"SELECT * FROM {pair[side]}").fetchall() for pair in task_tables.TABLES.items()}  # noqa: S608 - table names come only from TABLES


def shape(conn: sqlite3.Connection) -> list:
    return conn.execute("SELECT type, name, tbl_name FROM sqlite_master ORDER BY type, name").fetchall()


def test_the_list_holds_every_table_named_for_a_task(db) -> None:
    made = {name for (name,) in db.execute("SELECT name FROM sqlite_master WHERE type = 'table'")}
    assert {name for name in made if re.search(r"_jobs?(_|$)", name)} == set(task_tables.TABLES)


def test_the_broker_opens_its_tables_after_a_rename_and_back(db, tmp_path) -> None:
    task_tables.settle(db, OLD)
    resting, before = shape(db), rows(db, OLD)
    task_tables.settle(db, NEW)
    task_tables.settle(db, OLD)
    open_ledgers(tmp_path / "audit.db")
    assert (shape(db), rows(db, OLD)) == (resting, before)


def test_forward_back_and_forward_keep_every_row_and_index(db) -> None:
    before = rows(db, OLD)
    task_tables.settle(db, OLD)
    resting = shape(db)
    for side in (NEW, OLD, NEW):
        assert len(task_tables.settle(db, side)) == len(task_tables.TABLES)
        assert rows(db, side) == before
        assert db.execute("PRAGMA integrity_check").fetchone() == ("ok",)
    task_tables.settle(db, OLD)
    assert shape(db) == resting


def test_an_index_says_the_name_its_table_has(db, tmp_path) -> None:
    """MUTATION: leave the indexes alone, and a renamed table gets a second of each when its ledger opens."""
    for side, word in ((NEW, "_job"), (OLD, "_task")):
        task_tables.settle(db, side)
        named = [pair[side] for pair in task_tables.TABLES.items()]
        indexes = db.execute("SELECT name, tbl_name FROM sqlite_master WHERE type = 'index' AND sql IS NOT NULL")
        assert [i for i, table in indexes if table in named and word in i] == []


def test_a_second_boot_on_the_same_names_renames_nothing(db) -> None:
    for side in (OLD, NEW):
        task_tables.settle(db, side)
        once = shape(db)
        assert task_tables.settle(db, side) == []
        assert shape(db) == once


def test_a_program_outside_the_image_reads_either_name_and_its_rowid(db) -> None:
    task_tables.settle(db, NEW)
    assert (
        db.execute("SELECT rowid, job_id FROM medchron_job_units").fetchall()
        == db.execute("SELECT rowid, task_id FROM medchron_task_units").fetchall()
    )


def test_a_claim_on_a_renamed_table_reports_its_row(db) -> None:
    task_tables.settle(db, NEW)
    claim = "UPDATE demand_tasks SET state = 'running' WHERE id = 'id-0' AND state = 'state-0'"
    assert [db.execute(claim).rowcount, db.execute(claim).rowcount] == [1, 0]


def test_an_empty_twin_is_dropped_and_two_with_rows_stop_the_boot(db) -> None:
    db.execute("CREATE TABLE demand_tasks (id TEXT PRIMARY KEY, state TEXT NOT NULL)")
    kept = db.execute("SELECT * FROM demand_jobs").fetchall()
    task_tables.settle(db, OLD)
    assert db.execute("SELECT * FROM demand_jobs").fetchall() == kept

    db.execute("DROP VIEW drafting_tasks")
    db.execute("CREATE TABLE drafting_tasks (id TEXT PRIMARY KEY, state TEXT NOT NULL)")
    db.execute("INSERT INTO drafting_tasks VALUES ('x', 'queued')")
    before = shape(db)
    with pytest.raises(RuntimeError, match="both hold rows"):
        task_tables.settle(db, NEW)
    assert shape(db) == before


def test_a_seat_with_no_task_tables_boots(tmp_path, capsys) -> None:
    assert task_tables.main([str(tmp_path / "audit.db")]) == 0
    assert "none renamed" in capsys.readouterr().out


def test_the_daily_list_of_requests_reads_the_same_rows_after_a_rename(db, capsys, monkeypatch) -> None:
    monkeypatch.setattr(sys, "dont_write_bytecode", True)  # the laptop folder is copied whole by its installer
    source = Path(task_tables.__file__).parents[1] / "ops-machine" / "laptop" / "requests_digest.py"
    spec = importlib.util.spec_from_file_location("requests_digest", source)
    digest = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(digest)
    for name in task_tables.TABLES:
        if "_job_" not in name:
            db.execute(f"UPDATE {name} SET created_at = '2026-12-28T12:00:00+00:00'")  # noqa: S608 - table names come only from TABLES
    db.commit()
    noon = dt.datetime(2026, 12, 28, 12, tzinfo=dt.timezone.utc).timestamp()
    said = []
    for side in (OLD, NEW):
        db.row_factory = None
        task_tables.settle(db, side)
        db.row_factory = sqlite3.Row
        digest.print_jobs(db, noon - 60, noon + 60)
        said.append(capsys.readouterr().out)
    assert said[0] == said[1]
    assert "JOBS CREATED OR UPDATED THAT DAY: 0" not in said[0]
    assert "NOT READ" not in said[0]
