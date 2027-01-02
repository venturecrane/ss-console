"""Whole-case listings take turns, two at once, and none ever fails or stops for want of one (seat/wire/case_turn.py).

Invented names. The holders are real processes with the real locks; the seat's command is stood in at ``_call``.
"""

from __future__ import annotations

import os
import signal
import subprocess
import sys
import threading
import time
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Any

import pytest

pytest.importorskip("httpx", reason="the task runner's seat needs it")

from document_deliverables.seat.wire import case_turn
from document_deliverables.seat.wire.seat import SshSeat  # pyright: ignore[reportMissingImports] - the task runner

from document_deliverables.support import rehearse_seat, row_tools
from document_deliverables.seat.calls import seat_calls, seat_errors

REPO = Path(__file__).resolve().parents[4]
HOLD = """
import time
from document_deliverables.seat.wire import case_turn
with case_turn.turn("workspace"):
    print("running", flush=True)
    time.sleep(60)
"""


@pytest.fixture
def listing(monkeypatch: pytest.MonkeyPatch) -> Iterator[Callable[..., subprocess.Popen[str]]]:
    """Another process of the workspace, in the middle of a whole-case listing."""
    made: list[subprocess.Popen[str]] = []
    monkeypatch.setattr(case_turn, "LOOK_EVERY_S", 0.05)

    def start(**env: str) -> subprocess.Popen[str]:
        where = {**os.environ, **env, "PYTHONPATH": str(REPO / "operator" / "runners" / "tasks")}
        argv = [sys.executable, "-c", HOLD]
        p = subprocess.Popen(argv, env=where, stdout=subprocess.PIPE, text=True)  # noqa: S603 - this test's own lines
        made.append(p)
        assert p.stdout is not None and p.stdout.readline() == "running\n"
        return p

    yield start
    for p in made:
        p.kill()
        p.wait()


@pytest.fixture
def seat(monkeypatch: pytest.MonkeyPatch) -> Any:
    """The real seat object; the command a listing runs on the seat answers one file."""
    monkeypatch.setattr(SshSeat, "_call", lambda _s, mode, *_a: {"documents": [{"id": "f-1"}], "folders": []})
    return seat_calls.RealSeat("hermes-example", REPO, log=lambda _line: None)


def _took(seat: Any, waits: bool) -> float:
    """The seconds one listing took; it always comes back with the case's files."""
    began = time.monotonic()
    if waits:
        with case_turn.may_wait():
            got = seat("matter_listing", {"matter_id": "m-1"})
    else:
        got = seat("matter_listing", {"matter_id": "m-1"})
    assert got["ok"] and [f["id"] for f in got["files"]] == ["f-1"]
    return time.monotonic() - began


def test_two_listings_run_and_a_third_waits_until_one_of_them_is_killed(listing: Any, seat: Any) -> None:
    first, _second = listing(), listing()
    threading.Timer(0.6, first.kill).start()
    assert 0.5 < _took(seat, waits=True) < 10


def test_a_holder_stopped_in_its_tracks_is_waited_for_once_then_listed_past(
    listing: Any, seat: Any, monkeypatch: pytest.MonkeyPatch, capsys: Any
) -> None:
    """FALSIFIER: wait on the lock itself, or twice over for one command's two walks, and a stopped process holds up
    everyone's work."""
    monkeypatch.setattr(case_turn, "WAIT_S", 0.5)
    for p in (listing(), listing()):
        p.send_signal(signal.SIGSTOP)
    assert 0.4 < _took(seat, waits=True) < 0.95
    assert "listing anyway" in capsys.readouterr().err


def test_a_listing_inside_a_filing_never_waits(listing: Any, seat: Any) -> None:
    """The read-back of a filed document lists the case. FALSIFIER: let it wait and a filed document is not proven in
    time. Nothing has to be said for it: only a command that says it can wait does."""
    from tasks import filing  # pyright: ignore[reportMissingImports] - the task runner

    listing(), listing()
    began = time.monotonic()
    assert filing.file_row(seat._ssh_seat(), "m-1", "fo-1", "a.pdf") is None
    assert _took(seat, waits=False) < 0.5 and time.monotonic() - began < 1


def test_a_listing_that_does_not_wait_still_holds_a_free_turn(listing: Any, seat: Any, monkeypatch: Any) -> None:
    listing()
    free: list[Any] = []

    def call(_s: Any, _mode: str, *_a: Any) -> dict[str, Any]:
        free.append(case_turn._free())
        return {"documents": [{"id": "f-1"}], "folders": []}

    monkeypatch.setattr(SshSeat, "_call", call)
    _took(seat, waits=False)
    assert free == [None, None]


def test_a_rehearsal_holds_one_turn_at_most(listing: Any, monkeypatch: pytest.MonkeyPatch) -> None:
    assert case_turn.REHEARSAL_ENV == rehearse_seat.ENV
    listing(**{rehearse_seat.ENV: "/a/case/home"})
    with monkeypatch.context() as m:
        m.setenv(rehearse_seat.ENV, "/a/case/home")
        assert case_turn._free() is None
    fd = case_turn._free()
    assert fd is not None
    os.close(fd)


def test_a_lock_that_cannot_be_made_never_stops_a_listing(
    seat: Any, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    (tmp_path / "file").write_text("")
    monkeypatch.setenv(case_turn.DIR_ENV, str(tmp_path / "file"))
    assert _took(seat, waits=True) < 0.5


def test_the_turns_are_the_accounts_whatever_home_a_rehearsal_runs_with(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.delenv(case_turn.DIR_ENV)
    monkeypatch.setenv("HOME", str(tmp_path / "case-home"))
    monkeypatch.setattr(case_turn.pwd, "getpwuid", lambda _uid: type("Account", (), {"pw_dir": str(tmp_path / "real")}))
    fd = case_turn._free()
    assert fd is not None and (tmp_path / "real" / ".case-turns" / "1").exists()
    os.close(fd)


def test_only_the_verbs_that_list_and_file_nothing_wait_and_the_wait_fits_the_leads_shell(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    waits: dict[str, bool] = {}
    monkeypatch.setattr("document_deliverables.seat.wire.seat_env.seat_token", lambda _p: None)
    monkeypatch.setattr(
        row_tools, "run", lambda verb, *_a, **_k: str(waits.setdefault(verb, case_turn._WAIT.get() is not None))
    )
    for verb in row_tools.VERBS:
        row_tools.main([verb, "row", "--seat-app", "hermes-example", "--repo", str(REPO), "--home", str(tmp_path)])
    assert {v for v, w in waits.items() if w} == {"list", "prepare-run", "recipe-run"}
    longest_listing_s, shell_s = 214, 600
    assert longest_listing_s < case_turn.WAIT_S and case_turn.WAIT_S + longest_listing_s < shell_s - 60


def test_a_wait_for_a_turn_is_no_part_of_the_wait_for_a_seat_that_restarts(
    listing: Any, seat: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    """FALSIFIER: count it, and a listing that waited its turn gives up on a restarting seat that much sooner."""
    monkeypatch.setattr(case_turn, "WAIT_S", 0.5)
    listing(), listing()
    opened: list[float] = []

    class Once(seat_errors.Restart):
        def pause(self, exc: BaseException, tried_at: float, queued: float, floor: float | None) -> None:
            super().pause(exc, tried_at, queued, floor)
            opened.append(time.monotonic() - float(self.since or 0))

    monkeypatch.setattr(seat_calls, "Restart", Once)
    monkeypatch.setattr(SshSeat, "_call", lambda *_a: (_ for _ in ()).throw(ConnectionRefusedError()))
    with case_turn.may_wait():
        assert seat("matter_listing", {"matter_id": "m-1"})["error"] == "connection_refused_error"
    assert opened[0] < 0.3
