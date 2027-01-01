"""The audit database as the image before this one leaves it is the one this broker opens, row for row."""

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
from workspace_broker import drafting_waiting, handed_return, medchron_identity, medchron_redo, medchron_redo_handled
from workspace_broker.audit_ledger import LedgerWriter
from workspace_broker.work_kind_ledger import WorkKindLedger

sys.path.insert(0, str(Path(__file__).parent))
import names_before


def _ledgers(of: type = WorkKindLedger) -> set[type]:
    """Every ledger the broker has, found from the code so a new one is never left out of these tests."""
    for module in pkgutil.iter_modules(workspace_broker.__path__):
        if module.name.endswith("_ledger"):
            importlib.import_module(f"workspace_broker.{module.name}")
    below = {c for sub in of.__subclasses__() for c in _ledgers(sub)}
    return below | ({of} if "TASKS" in vars(of) and of is not WorkKindLedger else set())


def open_broker(path: Path) -> None:
    """What the broker's own code makes in an audit database."""
    LedgerWriter(str(path)).ensure_schema()
    for ledger in sorted(_ledgers(), key=lambda c: c.__name__):
        ledger(str(path))
    with sqlite3.connect(path) as conn:
        for module in (medchron_identity, medchron_redo, handed_return, medchron_redo_handled):
            conn.execute(module.CREATE_SQL)
        drafting_waiting.ensure(conn)
    conn.close()


def _names(conn: sqlite3.Connection, kind: str) -> list[str]:
    return [n for (n,) in conn.execute("SELECT name FROM sqlite_master WHERE type = ? ORDER BY name", (kind,))]


def held(conn: sqlite3.Connection) -> tuple[list, dict[str, list]]:
    """Every table and index, and every row with its rowid."""
    shape = conn.execute("SELECT type, name, sql FROM sqlite_master WHERE type != 'view' ORDER BY type, name")
    return shape.fetchall(), {t: conn.execute(f'SELECT rowid, * FROM "{t}"').fetchall() for t in _names(conn, "table")}  # noqa: S608 - this database's own tables


@pytest.fixture
def conn(tmp_path: Path) -> sqlite3.Connection:
    """A row in each table, and the image before's views."""
    open_broker(tmp_path / "audit.db")
    conn = sqlite3.connect(tmp_path / "audit.db")
    conn.execute("CREATE TABLE records_tasks (task_id TEXT PRIMARY KEY, request_ref TEXT, created_at TEXT)")  # history
    for table in _names(conn, "table"):
        columns = conn.execute(f'PRAGMA table_info("{table}")').fetchall()
        values = [1 if "INT" in kind else f"{column}-1" for _, column, kind, *_ in columns]
        conn.execute(f'INSERT INTO "{table}" VALUES ({", ".join("?" * len(columns))})', values)  # noqa: S608 - this database's own tables
    conn.commit()
    names_before.views(conn)
    return conn


def test_the_broker_opens_what_the_image_before_left_and_changes_no_row(conn, tmp_path) -> None:
    """MUTATION: leave one writer's CREATE on a name before, and a second, empty table stands beside the seat's."""
    before = held(conn)
    assert len(_names(conn, "view")) == len(names_before.TABLES) and len(before[1]) >= 20
    for _ in range(2):
        open_broker(tmp_path / "audit.db")
        assert held(conn) == before
        assert _names(conn, "view") == []  # nothing reads by the older names, and the image before makes them again


def test_no_table_or_column_is_named_for_a_job(conn) -> None:
    columns = {c[1] for t in _names(conn, "table") for c in conn.execute(f'PRAGMA table_info("{t}")')}
    named = [*_names(conn, "table"), *columns]
    assert [n for n in named if re.search(r"(^|_)jobs?(_|$)", n)] == []


def test_the_daily_list_of_requests_knows_every_task_table(conn, capsys, monkeypatch) -> None:
    monkeypatch.setattr(sys, "dont_write_bytecode", True)  # the laptop folder is copied whole by its installer
    source = Path(workspace_broker.__file__).parents[1] / "ops-machine" / "laptop" / "requests_digest.py"
    spec = importlib.util.spec_from_file_location("requests_digest", source)
    assert spec is not None and spec.loader is not None
    digest = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(digest)
    for table in _names(conn, "table"):
        if table.endswith("_tasks"):
            conn.execute(f"UPDATE {table} SET created_at = '2026-12-28T12:00:00+00:00'")  # noqa: S608 - this database's own tables
    conn.commit()
    conn.row_factory = sqlite3.Row
    noon = dt.datetime(2026, 12, 28, 12, tzinfo=dt.timezone.utc).timestamp()
    digest.print_tasks(conn, noon - 60, noon + 60)
    said = capsys.readouterr().out
    assert "THAT DAY: 0 (" not in said and "NOT READ" not in said
