"""Every answer the one reader of the pause gives, and that nothing else reads the stop file.

Two readers stood before this one: the gateway's (``shared/cost_breaker.py``) and the one everything outside the
gateway used. They agreed on every file a seat has ever held and differed on two it has not; both answers are kept,
each by the caller that gave it, and both are in this table. The gateway's half is
``hermes-smd-overlay/tests/test_pause_one_reader.py``. Every value is invented."""

from __future__ import annotations

import ast
import os
import sqlite3
from collections.abc import Callable
from pathlib import Path

import pytest

from core.enforcer import pause, pause_state

OPERATOR = Path(__file__).resolve().parents[2]


def rows(*levels: object, table: str = "level, reason, condition, updated_at") -> Callable[[Path], None]:
    def make(db: Path) -> None:
        conn = sqlite3.connect(db)
        conn.execute(f"CREATE TABLE sticky_stop_state ({table})")
        for level in levels:
            conn.execute("INSERT INTO sticky_stop_state (level) VALUES (?)", (level,))
        conn.commit()
        conn.close()

    return make


def _closed_folder(db: Path) -> None:
    rows("HARD_STOP")(db)
    db.parent.chmod(0)


def _closed_file(db: Path) -> None:
    rows("OK")(db)
    db.chmod(0)


#: name: (how the file is made, state, level, held)
CELLS: dict[str, tuple[Callable[[Path], object], str, str | None, str]] = {
    "missing": (lambda db: None, "ok", None, ""),
    "no rows": (rows(), "ok", "OK", ""),
    "clear": (rows("OK"), "ok", "OK", ""),
    "set": (rows("HARD_STOP"), "paused", "HARD_STOP", "seat_paused"),
    "set on one of three": (rows("OK", "HARD_STOP", "WARN"), "paused", "HARD_STOP", "seat_paused"),
    "set, no cause columns": (rows("HARD_STOP", table="level"), "paused", "HARD_STOP", "seat_paused"),
    "an old level": (rows("SOFT_STOP"), "ok", "SOFT_STOP", ""),
    "a word nobody knows beside a stop": (rows("PANIC", "HARD_STOP"), "paused", "HARD_STOP", "seat_paused"),
    "a word nobody knows beside OK": (rows("OK", "PANIC"), "ok", "OK", ""),
    "only a word nobody knows": (rows("PANIC"), "unread", "PANIC", ""),
    "no level in the row": (rows(None), "unread", "None", ""),
    "not a database": (lambda db: db.write_bytes(b"not a database" * 99), "unread", "unknown", "seat_stop_unread"),
    "empty file": (lambda db: db.touch(), "unread", "unknown", "seat_stop_unread"),
    "no level column": (rows(table="other"), "unread", "unknown", "seat_stop_unread"),
    "a folder in its place": (lambda db: db.mkdir(), "unread", "unknown", "seat_stop_unread"),
    "closed file": (_closed_file, "unread", "unknown", "seat_stop_unread"),
    "closed folder": (_closed_folder, "unread", "unknown", "seat_stop_unread"),
}


@pytest.fixture
def db(tmp_path: Path):
    folder = tmp_path / "smd"
    folder.mkdir()
    yield folder / "s.db"
    folder.chmod(0o700)


@pytest.mark.parametrize("cell", CELLS)
def test_what_each_file_says(cell: str, db: Path) -> None:
    make, state, level, held = CELLS[cell]
    if cell.startswith("closed") and os.geteuid() == 0:
        pytest.skip("root may read anything")
    make(db)
    assert (pause_state.state(str(db)), pause_state.level(str(db)), pause_state.held(str(db))) == (state, level, held)


def test_a_locked_file_is_unread(db: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """A writer holding the whole file for longer than the reader waits."""
    rows("OK")(db)
    connect = sqlite3.connect
    monkeypatch.setattr(pause_state.sqlite3, "connect", lambda *a, **k: connect(*a, **{**k, "timeout": 0.01}))
    writer = connect(db)
    writer.execute("BEGIN EXCLUSIVE")
    assert (pause_state.state(str(db)), pause_state.held(str(db))) == ("unread", "seat_stop_unread")
    writer.rollback()
    writer.close()
    assert pause_state.state(str(db)) == "ok"


def test_the_writer_and_the_reader_are_one_thing(db: Path) -> None:
    assert pause.state is pause_state.state
    assert {level.value for level in pause.StickyStopLevel} | pause.LEGACY_LEVELS == set(pause_state._ORDER)


#: Who may name the table in a query: the reader, its copy, and the writer's own three places.
MAY_QUERY = {
    "core/enforcer/pause_state.py",
    "connectors/_sdk/operator_connector_sdk/seat_stop.py",
    "core/enforcer/pause.py",
    "hermes-smd-overlay/shared/cost_breaker.py",
}


def _queries(source: str) -> bool:
    return any(
        isinstance(node, ast.Constant) and isinstance(node.value, str) and "FROM sticky_stop_state" in node.value
        for node in ast.walk(ast.parse(source))
    )


def test_nothing_else_reads_the_stop_file() -> None:
    """FALSIFIER: a second ``SELECT ... FROM sticky_stop_state`` anywhere a seat runs, and it is named here."""
    skipped = {"tests", "tests_e2e", "node_modules", ".venv", "build", "__pycache__"}
    found = {
        str(path.relative_to(OPERATOR))
        for path in OPERATOR.rglob("*.py")
        if not skipped & set(path.relative_to(OPERATOR).parts)
        and "sticky_stop_state" in (text := path.read_text(encoding="utf-8"))
        and _queries(text)
    }
    assert found == MAY_QUERY
    assert _queries("x = 'SELECT level FROM sticky_stop_state'") and not _queries("# FROM sticky_stop_state")
