"""The seat's own writer for a task the firm's workspace decided, while the client has the Operator paused: exit 3 and
``retry``, nothing written, and the same command after resume writes once.

The kind, writer and record are those of test_workspace_write.py, a made-up tally. The stop file is named both ways a
builder may read it: the daemon's ``sticky_db`` and ``SMD_STICKY_STOP_DB_PATH``. Every value is invented."""

from __future__ import annotations

import sqlite3
from collections.abc import Callable
from pathlib import Path

import pytest

import test_workspace_write as tally

from tasks import workspace_write as ww

TASK = tally.TASK
Stop = Callable[[tally.WorkKind, str], None]


@pytest.fixture
def stop(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Stop:
    db = tmp_path / "sticky_stop.db"
    monkeypatch.setenv("SMD_STICKY_STOP_DB_PATH", str(db))

    def put(work_kind: tally.WorkKind, level: str) -> None:
        work_kind.sticky_db = str(db)  # type: ignore[attr-defined] - the real daemon's own attribute
        db.unlink(missing_ok=True)
        if level == "unreadable":
            db.write_bytes(b"not a database" * 100)
            return
        con = sqlite3.connect(db)
        con.execute("CREATE TABLE sticky_stop_state (customer TEXT, persona TEXT, level TEXT, updated_at TEXT)")
        con.execute("INSERT INTO sticky_stop_state VALUES ('example-seat', 'one', ?, '2031-03-04')", (level,))
        con.commit()
        con.close()

    return put


@pytest.mark.parametrize("level", ["HARD_STOP", "unreadable"])
def test_a_confirm_while_paused_writes_nothing_and_is_asked_again(tmp_path, capsys, stop: Stop, level: str) -> None:
    """FALSIFIER: refuse it (exit 2), and the workspace gives the task up for good."""
    work_kind = tally._taken(tmp_path)
    dry = tally._dry(work_kind, capsys)
    stop(work_kind, level)
    code, out = tally._confirm(work_kind, capsys, dry)
    assert (code, out["ok"], out["retry"]) == (ww.PARTWAY, False, True) and ww.PARTWAY == 3
    assert work_kind.written == [] and ww.WRITING not in work_kind.states[TASK]
    stop(work_kind, "OK")
    code, out = tally._confirm(work_kind, capsys, dry)
    assert code == ww.DONE and work_kind.written == [3, 4, 5]


def test_a_write_begun_before_the_pause_goes_on_from_where_it_was_after_it(tmp_path, capsys, stop: Stop) -> None:
    work_kind = tally._taken(tmp_path)
    dry = tally._dry(work_kind, capsys)
    work_kind.crash_after = 1
    tally._confirm(work_kind, capsys, dry)
    stop(work_kind, "HARD_STOP")
    code, out = tally._confirm(work_kind, capsys, dry)
    assert code == ww.PARTWAY and out["retry"] is True and work_kind.written == [3]
    stop(work_kind, "OK")
    code, _out = tally._confirm(work_kind, capsys, dry)
    assert code == ww.DONE and work_kind.written == [3, 4, 5]


def test_the_seat_finishing_a_begun_write_itself_waits_too(tmp_path, capsys, stop: Stop) -> None:
    """``finish``: the seat's own pick-up of a confirm that broke partway."""
    work_kind = tally._taken(tmp_path)
    dry = tally._dry(work_kind, capsys)
    work_kind.crash_after = 1
    tally._confirm(work_kind, capsys, dry)
    stop(work_kind, "HARD_STOP")
    assert ww.finish(work_kind, TASK, tally.WRITER) is False and work_kind.written == [3]
    stop(work_kind, "OK")
    assert ww.finish(work_kind, TASK, tally.WRITER) is True and work_kind.written == [3, 4, 5]


def test_a_dry_run_is_answered_while_paused(tmp_path, capsys, stop: Stop) -> None:
    work_kind = tally._taken(tmp_path)
    stop(work_kind, "HARD_STOP")
    assert tally._dry(work_kind, capsys)["adds"] == 3 and work_kind.written == []


@pytest.mark.parametrize("level", ["OK", "WARN", "SOFT_STOP"])
def test_a_seat_nobody_paused_writes_as_today(tmp_path, capsys, stop: Stop, level: str) -> None:
    work_kind = tally._taken(tmp_path)
    stop(work_kind, level)
    code, _out = tally._confirm(work_kind, capsys, tally._dry(work_kind, capsys))
    assert code == ww.DONE and work_kind.written == [3, 4, 5]
