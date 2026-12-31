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
from workspace_broker import (
    drafting_waiting,
    handover_return,
    medchron_identity,
    medchron_redo,
    medchron_redo_handled,
    task_tables,
)
from workspace_broker.medchron_ledger import MedchronLedger
from workspace_broker.work_kind_ledger import WorkKindLedger

OLD, NEW = 0, 1


def _ledgers(of: type = WorkKindLedger) -> set[type]:
    """Every ledger the broker has, found from the code so a new one is never left out of these tests."""
    for module in pkgutil.iter_modules(workspace_broker.__path__):
        if module.name.endswith("_ledger"):
            importlib.import_module(f"workspace_broker.{module.name}")
    below = {c for sub in of.__subclasses__() for c in _ledgers(sub)}
    return below | ({of} if "TASKS" in vars(of) and of is not WorkKindLedger else set())


LEDGERS = sorted(_ledgers(), key=lambda c: c.__name__)


def open_ledgers(path: Path) -> None:
    """What the broker's own code makes in an audit database."""
    for ledger in LEDGERS:
        ledger(str(path))
    with sqlite3.connect(path) as conn:
        conn.execute(medchron_identity.CREATE_SQL)
        conn.execute(medchron_redo.CREATE_SQL)
        if not conn.execute("SELECT 1 FROM sqlite_master WHERE name = 'records_tasks'").fetchone():
            conn.execute(
                "CREATE TABLE records_tasks (task_id TEXT PRIMARY KEY, request_ref TEXT, created_at TEXT)"
            )  # history


@pytest.fixture
def db(tmp_path: Path) -> sqlite3.Connection:
    open_ledgers(tmp_path / "audit.db")
    conn = sqlite3.connect(tmp_path / "audit.db")
    for count, name in enumerate(task_tables.TABLES.values(), start=1):
        columns = conn.execute(f"PRAGMA table_info({name})").fetchall()
        for n in range(count):
            values = [n if "INT" in kind else f"{column}-{n}" for _, column, kind, *_ in columns]
            conn.execute(f"INSERT INTO {name} VALUES ({', '.join('?' * len(columns))})", values)  # noqa: S608 - table names come only from TABLES
    conn.commit()
    task_tables.settle(conn, OLD)
    return conn


def rows(conn: sqlite3.Connection, side: int) -> dict[str, list]:
    return {pair[OLD]: conn.execute(f"SELECT * FROM {pair[side]}").fetchall() for pair in task_tables.TABLES.items()}  # noqa: S608 - table names come only from TABLES


def shape(conn: sqlite3.Connection) -> list:
    return conn.execute("SELECT type, name, tbl_name FROM sqlite_master ORDER BY type, name").fetchall()


def test_the_list_holds_every_table_named_for_a_task(db) -> None:
    task_tables.settle(db, NEW)
    made = {name for (name,) in db.execute("SELECT name FROM sqlite_master WHERE type = 'table'")}
    assert {name for name in made if re.search(r"_tasks?(_|$)", name)} == set(task_tables.TABLES.values())
    assert [name for name in made if re.search(r"_jobs?(_|$)", name)] == []


def test_the_broker_opens_its_tables_after_a_rename_and_back(db, tmp_path) -> None:
    """The boot settles the names, then the broker opens its ledgers: it finds its tables and makes nothing more."""
    task_tables.settle(db)
    resting, before = shape(db), rows(db, task_tables.IN_USE)
    task_tables.settle(db, 1 - task_tables.IN_USE)
    task_tables.settle(db)
    open_ledgers(tmp_path / "audit.db")
    assert (shape(db), rows(db, task_tables.IN_USE)) == (resting, before)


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
    db.execute("DROP VIEW demand_tasks")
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
    assert "TASKS CREATED OR UPDATED THAT DAY: 0" not in said[0]
    assert "NOT READ" not in said[0]


def test_a_task_opened_before_the_rename_is_claimed_and_finished_after_it(tmp_path) -> None:
    """A real chronology row, queued under the old names, runs to its end under this release's names and is whole
    again for the release before. MUTATION: leave one table off the list, and its rows are not found."""
    path = tmp_path / "audit.db"
    ledger = MedchronLedger(str(path), tmp_path / "queue")
    with sqlite3.connect(path) as conn:
        conn.execute(
            f"INSERT INTO {ledger.TASKS} (id, created_at, updated_at, state, matter_id, matter_number, envelope_digest) "  # noqa: S608 - the ledger's own table
            "VALUES ('01OPEN', 'then', 'then', 'submitted', 'm', '1', 'd')"
        )
    conn = sqlite3.connect(path)
    task_tables.settle(conn, OLD)
    assert conn.execute("SELECT state FROM medchron_jobs").fetchall() == [("submitted",)]
    task_tables.settle(conn)
    ledger = MedchronLedger(str(path), tmp_path / "queue")
    ledger.record("01OPEN", "running", {})
    ledger.record("01OPEN", "failed", {"reason": "stopped"})
    assert ledger.read("01OPEN")["state"] == "failed"
    task_tables.settle(conn, OLD)
    assert conn.execute("SELECT id, state FROM medchron_jobs").fetchall() == [("01OPEN", "failed")]


#: What each table of the second list holds one row of, by its old name.
_LATER_TABLES = {*task_tables.LATER_COLUMNS, *task_tables.LATER_TABLES}


def _later_rows(conn: sqlite3.Connection, side: int) -> dict[str, tuple[list[str], list]]:
    """Each table of the second list, read under the names of ``side``: its columns (in the old names) and rows."""
    out = {}
    for table in _LATER_TABLES:
        name = task_tables.LATER_TABLES.get(table, table) if side == NEW else table
        said = {pair[side]: pair[OLD] for pair in task_tables.LATER_COLUMNS.get(table, {}).items()}
        columns = [row[1] for row in conn.execute(f"PRAGMA table_info({name})")]
        assert set(said) <= set(columns), (name, columns)
        rows_ = conn.execute(f"SELECT rowid, * FROM {name}").fetchall()  # noqa: S608 - table names come only from the lists
        out[table] = ([said.get(c, c) for c in columns], rows_)
    return out


@pytest.fixture
def later_db(db) -> sqlite3.Connection:
    """The database as the release before leaves it at rest, with a row in each table this one renames, or renames a
    column of."""
    db.execute(handover_return.CREATE_SQL)
    db.execute(medchron_redo_handled.CREATE_SQL)
    drafting_waiting.ensure(db)
    for table in _LATER_TABLES:
        name = task_tables.LATER_TABLES.get(table, table)
        columns = db.execute(f"PRAGMA table_info({name})").fetchall()
        assert columns, f"{name} is on the list and no program makes it"
        values = [1 if "INT" in kind else f"{column}-1" for _, column, kind, *_ in columns]
        db.execute(f"INSERT INTO {name} VALUES ({', '.join('?' * len(columns))})", values)  # noqa: S608 - table names come only from the lists
    db.commit()
    task_tables.settle(db, later=OLD)
    return db


def test_the_second_list_moves_and_the_release_before_puts_it_back(later_db) -> None:
    """MUTATION: take a table or a column off the list and its name stays as it was."""
    before, resting, held = _later_rows(later_db, OLD), shape(later_db), task_tables.rows(later_db)
    for _ in range(2):
        moved = set(task_tables.settle(later_db))
        assert moved == {*task_tables.LATER_COLUMNS, *task_tables.LATER_TABLES.values()}
        assert (_later_rows(later_db, NEW), task_tables.rows(later_db)) == (before, held)
        assert task_tables.settle(later_db) == []
        task_tables.settle(later_db, later=OLD)
        assert (_later_rows(later_db, OLD), shape(later_db)) == (before, resting)
        assert later_db.execute("PRAGMA integrity_check").fetchone() == ("ok",)


def test_the_broker_opens_the_moved_tables_and_makes_no_second_one(later_db, tmp_path) -> None:
    """MUTATION: leave one writer's CREATE on the old name and a second, empty table stands beside the moved one."""
    task_tables.settle(later_db)
    moved = shape(later_db)
    open_ledgers(tmp_path / "audit.db")
    later_db.execute(handover_return.CREATE_SQL)
    later_db.execute(medchron_redo_handled.CREATE_SQL)
    drafting_waiting.ensure(later_db)
    assert shape(later_db) == moved


def test_every_column_that_names_a_task_is_on_one_of_the_lists(later_db) -> None:
    """MUTATION: add a table with a ``job_id`` and no entry, and it is left behind."""
    listed = {(t, c) for t, pairs in task_tables.LATER_COLUMNS.items() for c in pairs}
    found = {
        (table, row[1])
        for (table,) in later_db.execute("SELECT name FROM sqlite_master WHERE type = 'table'").fetchall()
        for row in later_db.execute(f"PRAGMA table_info({table})").fetchall()
        if re.fullmatch(r"(.*_)?job(_id)?", row[1])
    }
    assert found == listed


def test_both_names_of_a_later_table_holding_rows_stop_the_boot(later_db) -> None:
    later_db.execute("CREATE TABLE handed_deliveries (owed_id TEXT)")
    later_db.commit()
    task_tables.settle(later_db)  # an empty one gives way
    assert later_db.execute("SELECT owed_id FROM handed_deliveries").fetchall() == [("owed_id-1",)]
    later_db.execute("CREATE TABLE handover_deliveries (owed_id TEXT)")
    later_db.execute("INSERT INTO handover_deliveries VALUES ('x')")
    later_db.commit()
    before = shape(later_db)
    with pytest.raises(RuntimeError, match="both hold rows"):
        task_tables.settle(later_db)
    assert shape(later_db) == before


def test_a_row_lost_on_the_way_undoes_the_move(later_db, monkeypatch) -> None:
    """MUTATION: drop the count's comparison and the boot goes on without the row."""
    real = task_tables._settle_later

    def loses(conn, in_use):
        out = real(conn, in_use)
        conn.execute("DELETE FROM demand_spend")
        return out

    monkeypatch.setattr(task_tables, "_settle_later", loses)
    before, resting = _later_rows(later_db, OLD), shape(later_db)
    with pytest.raises(RuntimeError, match="the rows changed"):
        task_tables.settle(later_db)
    assert (_later_rows(later_db, OLD), shape(later_db)) == (before, resting)


def test_the_boot_says_what_it_moved_and_how_many_rows_it_holds(later_db, tmp_path, capsys) -> None:
    assert task_tables.main([str(tmp_path / "audit.db")]) == 0
    said = capsys.readouterr().out
    assert "handed_deliveries" in said.split("renamed;")[0] and "handed_deliveries 1" in said.split("renamed;")[1]
