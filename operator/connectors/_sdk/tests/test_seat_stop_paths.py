"""The stop reader on paths and levels its first examples do not have. Every value is invented."""

from __future__ import annotations

import sqlite3
from pathlib import Path

import pytest

from operator_connector_sdk import seat_stop


def made(db: Path, *levels: str) -> Path:
    con = sqlite3.connect(db)
    con.execute("CREATE TABLE sticky_stop_state (persona TEXT, level TEXT)")
    con.executemany("INSERT INTO sticky_stop_state VALUES ('one', ?)", [(name,) for name in levels])
    con.commit()
    con.close()
    return db


@pytest.mark.parametrize("name", ["a b.db", "a?mode=rwc.db", "a#b.db", "a%41.db"])
def test_a_path_with_a_mark_in_it_is_still_that_file(name: str, tmp_path: Path) -> None:
    """FALSIFIER: put the path in the database address as it is, and ``?`` or ``#`` cuts it short."""
    assert seat_stop.held(str(made(tmp_path / name, "HARD_STOP"))) == "seat_paused"
    assert [p.name for p in tmp_path.iterdir()] == [name]


def test_an_empty_path_is_no_file_and_never_the_seats_own(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """A kind with no stop file set passes "": as before, that is nobody's pause, not the default file's."""
    monkeypatch.setenv(seat_stop.ENV, str(made(tmp_path / "s.db", "HARD_STOP")))
    assert (seat_stop.level(""), seat_stop.held("")) == (None, "")


def test_a_level_nobody_knows_never_hides_a_stop(tmp_path: Path) -> None:
    assert seat_stop.held(str(made(tmp_path / "s.db", "PAUSED_BY_HAND", "HARD_STOP"))) == "seat_paused"


def test_an_empty_file_holds(tmp_path: Path) -> None:
    (tmp_path / "s.db").touch()
    assert seat_stop.held(str(tmp_path / "s.db")) == "seat_stop_unread"
