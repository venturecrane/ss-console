"""The one reader of the seat's stop: is the Operator paused, and can the file that says so be read?

A client's pause leaves HARD_STOP in the seat's stop file. This reader says "paused" for that, "" when nothing holds, and
a word of its own when the file is there and cannot be read: unread is held, never taken for "not paused".

Names the builder conforms to (the plan names the module and the two codes, not its functions):
  ``seat_stop.level(path=None) -> str | None``  what ``tasks.seat_probes.sticky_level`` answers today, moved here: None
      with no file, "unknown" when it cannot be read, "OK" for a table with no row, else the worst level;
  ``seat_stop.held(path=None) -> str``          "", "seat_paused" or "seat_stop_unread".
With no path both read ``SMD_STICKY_STOP_DB_PATH`` when they are asked, else ``/opt/data/smd/sticky_stop.db``.

Every value is invented."""

from __future__ import annotations

import os
import sqlite3
from pathlib import Path
from typing import Any

import pytest

ENV = "SMD_STICKY_STOP_DB_PATH"


class Reader:
    """The module, looked for when a test asks it something, so a missing one fails that test in its own words."""

    def __getattr__(self, name: str) -> Any:
        from operator_connector_sdk import seat_stop

        return getattr(seat_stop, name)


@pytest.fixture
def reader() -> Any:
    return Reader()


def stop(db: Path, *levels: str) -> Path:
    """The stop file as the seat's breaker keeps it: one row for each persona."""
    db.unlink(missing_ok=True)
    con = sqlite3.connect(db)
    con.execute("CREATE TABLE sticky_stop_state (customer TEXT, persona TEXT, level TEXT, updated_at TEXT)")
    rows = [("example-seat", f"persona-{n}", level, "2031-03-04T10:00:00Z") for n, level in enumerate(levels)]
    con.executemany("INSERT INTO sticky_stop_state VALUES (?, ?, ?, ?)", rows)
    con.commit()
    con.close()
    return db


def test_no_file_is_a_seat_nobody_paused(reader: Any, tmp_path: Path) -> None:
    assert reader.level(str(tmp_path / "none.db")) is None
    assert reader.held(str(tmp_path / "none.db")) == ""


def test_a_hard_stop_is_a_pause(reader: Any, tmp_path: Path) -> None:
    db = stop(tmp_path / "s.db", "HARD_STOP")
    assert (reader.level(str(db)), reader.held(str(db))) == ("HARD_STOP", "seat_paused")


def test_one_persona_stopped_among_several_is_a_pause(reader: Any, tmp_path: Path) -> None:
    """FALSIFIER: read the first row only, and a pause on the second persona goes unseen."""
    assert reader.held(str(stop(tmp_path / "s.db", "OK", "HARD_STOP", "WARN"))) == "seat_paused"


@pytest.mark.parametrize("levels", [(), ("OK",), ("WARN",), ("SOFT_STOP",), ("OK", "SOFT_STOP")])
def test_only_a_hard_stop_is_a_pause(reader: Any, tmp_path: Path, levels: tuple[str, ...]) -> None:
    db = stop(tmp_path / "s.db", *levels)
    assert reader.held(str(db)) == ""
    assert reader.level(str(db)) == (levels[-1] if levels else "OK")


def test_a_file_that_is_no_database_holds_with_its_own_word(reader: Any, tmp_path: Path) -> None:
    db = tmp_path / "s.db"
    db.write_bytes(b"not a database" * 100)
    assert (reader.level(str(db)), reader.held(str(db))) == ("unknown", "seat_stop_unread")


def test_a_database_without_the_table_holds_with_its_own_word(reader: Any, tmp_path: Path) -> None:
    """FALSIFIER: take "no such table" for "no row", and a half-made stop file reads as not paused."""
    sqlite3.connect(tmp_path / "s.db").executescript("CREATE TABLE other (level TEXT)")
    assert reader.held(str(tmp_path / "s.db")) == "seat_stop_unread"


def test_a_file_this_process_may_not_read_holds(reader: Any, tmp_path: Path) -> None:
    db = stop(tmp_path / "s.db", "OK")
    db.chmod(0)
    try:
        assert not os.access(db, os.R_OK), "run as root this test measures nothing"
        assert reader.held(str(db)) == "seat_stop_unread"
    finally:
        db.chmod(0o600)


def test_a_file_in_a_folder_this_process_may_not_search_holds(reader: Any, tmp_path: Path) -> None:
    """The file is there and paused; only the folder is closed to us. FALSIFIER: ask ``os.path.exists`` first, as
    ``sticky_level`` does today: it answers False here, and a paused seat reads as one nobody paused."""
    shut = tmp_path / "shut"
    shut.mkdir()
    db = stop(shut / "s.db", "HARD_STOP")
    shut.chmod(0)
    try:
        assert not os.access(shut, os.X_OK), "run as root this test measures nothing"
        assert reader.held(str(db)) == "seat_stop_unread"
    finally:
        shut.chmod(0o700)


def test_with_no_path_the_seats_own_variable_is_read_each_time_it_is_asked(
    reader: Any, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """FALSIFIER: read the variable at import, and a process started before it was set never sees the pause."""
    monkeypatch.setenv(ENV, str(tmp_path / "s.db"))
    assert reader.held() == ""
    stop(tmp_path / "s.db", "HARD_STOP")
    assert (reader.level(), reader.held()) == ("HARD_STOP", "seat_paused")
    stop(tmp_path / "s.db", "OK")
    assert reader.held() == ""


def test_the_reader_only_reads(reader: Any, tmp_path: Path) -> None:
    """A read never makes the file: a stop file made empty by a reader would hold the seat for ever."""
    reader.held(str(tmp_path / "none.db"))
    db = stop(tmp_path / "s.db", "HARD_STOP")
    before = db.read_bytes()
    reader.held(str(db))
    assert db.read_bytes() == before and sorted(p.name for p in tmp_path.iterdir()) == ["s.db"]
