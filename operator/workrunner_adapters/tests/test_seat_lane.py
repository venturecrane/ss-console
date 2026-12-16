"""At most two of a workspace's reads of its seat at once, across processes (jobs/seat_slots.py, seat_lane.py).

Invented names. The seat is stood in at ``subprocess.run``; the locks are the real ones, held by real processes.
"""

from __future__ import annotations

import os
import signal
import subprocess
import sys
import threading
import time
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest

from jobs import seat_bound, seat_slots  # pyright: ignore[reportMissingImports] - the jobs runner

from workrunner_adapters import row_tools, seat_calls, seat_lane
from workrunner_adapters.seat_errors import unreachable

REPO = Path(__file__).resolve().parents[3]
SEAT = "example"
HOLD = """
import sys, time
from jobs import seat_slots
seat_slots.LOOK_EVERY_S = 0.05
with seat_slots.held(seat_slots.Slot("example", rehearsal=sys.argv[1] == "rehearsal")):
    print("held", flush=True)
    time.sleep(60)
"""


@pytest.fixture
def other(monkeypatch: pytest.MonkeyPatch) -> Iterator[Any]:
    """Another process of the workspace, holding a slot (``wait``: until it has it)."""
    made: list[subprocess.Popen[str]] = []
    monkeypatch.setattr(seat_slots, "LOOK_EVERY_S", 0.05)
    env = {**os.environ, "PYTHONPATH": os.pathsep.join([str(REPO / "operator" / "runners" / "jobs")])}

    def start(kind: str = "live", wait: bool = True) -> subprocess.Popen[str]:
        argv = [sys.executable, "-c", HOLD, kind]
        p = subprocess.Popen(argv, env=env, stdout=subprocess.PIPE, text=True)  # noqa: S603 - this test's own lines
        made.append(p)
        if wait:
            assert p.stdout is not None and p.stdout.readline() == "held\n"
        return p

    yield start
    for p in made:
        p.kill()
        p.wait()


def _end(p: subprocess.Popen[str], how: int = signal.SIGKILL) -> None:
    p.send_signal(how)
    p.wait()


def _takes(rehearsal: bool = False, within: float = 0.3) -> bool:
    """Whether a slot comes to this process ``within`` so many seconds."""
    try:
        with seat_slots.patience(within), seat_slots.held(seat_slots.Slot(SEAT, rehearsal)):
            return True
    except seat_slots.SeatUnreachable:
        return False


def _waiter(rehearsal: bool = False) -> tuple[threading.Thread, list[float]]:
    got: list[float] = []

    def run() -> None:
        with seat_slots.held(seat_slots.Slot(SEAT, rehearsal)):
            got.append(time.monotonic())
            time.sleep(0.3)

    t = threading.Thread(target=run, daemon=True)
    t.start()
    return t, got


def test_a_third_read_waits_until_one_ends_and_a_killed_process_frees_its_slot(other: Any) -> None:
    first, _second = other(), other()
    assert not _takes()
    t, got = _waiter()
    time.sleep(0.2)
    assert got == []
    _end(first)
    t.join(5)
    assert got


def test_a_rehearsal_uses_one_slot_only_and_stands_back_while_live_work_waits(other: Any) -> None:
    """FALSIFIER: let a rehearsal take any free slot and it takes the one a waiting firm request was next for."""
    rehearsal = other("rehearsal")
    assert not _takes(rehearsal=True) and _takes()  # one rehearsal at a time, the other slot free for live work
    live = other()
    t, got = _waiter()  # live work, waiting
    late = other("rehearsal", wait=False)
    time.sleep(0.3)
    _end(rehearsal)
    t.join(5)
    assert got and late.poll() is None
    _end(live)
    assert late.stdout is not None and late.stdout.readline() == "held\n"  # its turn, once nothing live waits


def test_a_wait_past_its_ceiling_is_a_seat_out_of_reach_asked_once_and_never_sent(
    other: Any, monkeypatch: pytest.MonkeyPatch, capsys: Any
) -> None:
    other(), other()
    monkeypatch.setattr(seat_slots, "CEILING_S", 0.4)
    monkeypatch.setattr(seat_slots, "SAY_AFTER_S", 0.1)
    seat, ran = _seat(monkeypatch)
    began = time.monotonic()
    got = seat("read_sha", {"matter_id": "m-1", "file_id": "f-1"})
    assert got == {"ok": False, "error": "seat_unreachable:every_slot_busy"} and unreachable(got["error"])
    assert ran == [] and time.monotonic() - began < 3  # not the read's own three tries on top
    assert "still waiting after" in capsys.readouterr().err


def _seat(monkeypatch: pytest.MonkeyPatch) -> tuple[Any, list[Any]]:
    """The real seat object, its commands answered here: what each was run with, and the slots held meanwhile."""
    ran: list[Any] = []

    def run(argv: list[str], **kw: Any) -> subprocess.CompletedProcess[Any]:
        ran.append({"timeout": kw.get("timeout"), "slots": _held()})
        out = b'@@SEAT@@{"ok": true, "version": "1", "folder_id": "", "name": "", "deleted": true}\n'
        return subprocess.CompletedProcess(argv, 0, out, b"")

    monkeypatch.setattr(subprocess, "run", run)
    return seat_calls.RealSeat(f"hermes-{SEAT}", REPO, log=lambda _l: None), ran


def _held() -> int:
    """How many slots are taken now."""
    at, n = seat_slots.folder(SEAT), 0
    for i in seat_slots.SLOTS:
        fd = seat_slots._locked(at / f"slot-{i}", 6) if (at / f"slot-{i}").exists() else 0  # LOCK_EX | LOCK_NB
        n += fd is None
        if fd:
            os.close(fd)
    return n


def test_a_read_holds_a_slot_for_its_call_alone_and_its_bound_starts_after_the_wait(
    other: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    seat, ran = _seat(monkeypatch)
    first, _second = other(), other()
    threading.Timer(0.5, lambda: _end(first)).start()
    before = seat_slots.waited()
    seat("read_sha", {"matter_id": "m-1", "file_id": "f-1"})
    assert [r["slots"] for r in ran] == [2] and ran[0]["timeout"] == seat_calls.TIMEOUT_S
    assert 0.2 < seat_slots.waited() - before < 5 and _held() == 1


@pytest.mark.parametrize("op", ["stop", "note_send", "handover_deliver", "file", "note_preview"])
def test_a_filing_or_a_reply_never_waits_behind_reads(other: Any, monkeypatch: pytest.MonkeyPatch, op: str) -> None:
    """FALSIFIER: put every op in the queue and a reply waits out two whole-case listings."""
    assert op not in seat_calls.QUEUED
    other(), other()
    seat, ran = _seat(monkeypatch)
    monkeypatch.setattr(seat, f"op_{op}", lambda: seat._connector("x") and seat._root(["true"]) and {"ok": True})
    began = time.monotonic()
    assert seat(op, {})["ok"] and len(ran) == 2 and time.monotonic() - began < 2


def test_a_command_that_files_or_replies_reads_without_waiting_too(other: Any, monkeypatch: pytest.MonkeyPatch) -> None:
    other(), other()
    seat, ran = _seat(monkeypatch)
    ask = seat_lane.files_or_replies(lambda: seat("read_sha", {"matter_id": "m-1", "file_id": "f-1"}))
    assert ask()["error"] == "not_readable" and len(ran) == 1


def test_every_read_the_seat_answers_is_in_the_queue() -> None:
    """Every op is a read that waits, or one named here that goes through: a new op is put on one side by hand."""
    through = {
        "ask", "chron_approve_standing", "chron_deliver", "chron_end", "chron_hold_allowance", "chron_progress",
        "chron_release", "chron_take", "deliver", "demand_deliver", "demand_end", "demand_progress", "demand_release",
        "demand_take", "file", "file_version", "handover_answered", "handover_deliver", "handover_end", "handover_matter",
        "handover_stage", "handover_stop_open", "litigation_allowance", "litigation_deliver", "litigation_end",
        "litigation_progress", "litigation_release", "litigation_take", "measures", "negotiation_end", "negotiation_enter",
        "negotiation_progress", "negotiation_release", "negotiation_take", "note_preview", "note_send", "records_end",
        "records_progress", "records_release", "records_send", "records_take", "stop",
    }  # fmt: skip
    ops = {n.removeprefix("op_") for n in dir(seat_calls.RealSeat) if n.startswith("op_")}
    assert ops - seat_calls.QUEUED == through


def test_a_child_job_on_the_workspace_takes_slots_for_its_reads_and_none_for_its_writes(
    other: Any, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """The litigation lane's jobs run reads the seat from its own process, never through RealSeat's ops."""
    pytest.importorskip("httpx", reason="the jobs runner's own venv")
    from jobs.workspace_seat import WorkspaceSeat  # pyright: ignore[reportMissingImports] - the jobs runner

    probe = tmp_path / "seat-probe.sh"
    probe.write_text("")
    monkeypatch.setenv(seat_bound.CALL_ENV, seat_bound.WORKSPACE_MARK)
    sent: list[int] = []

    def run(argv: list[str], **_kw: Any) -> subprocess.CompletedProcess[Any]:
        sent.append(_held())
        return subprocess.CompletedProcess(argv, 0, '@@SEAT@@{"ok": true, "value": {}, "documents": []}\n', "")

    monkeypatch.setattr(subprocess, "run", run)
    seat = WorkspaceSeat(SEAT, probe=str(probe))
    seat.list_files("m-1")
    seat.client.get("/matters")
    seat.create_folder("m-1", "Folder")
    seat.client.request("POST", "/x", json={})
    assert sent == [1, 1, 0, 0]
    other(), other()
    seat.add_file("m-1", "fo-1", "a.pdf", b"x")  # both slots in use, and it goes
    with seat_slots.patience(0.2), pytest.raises(ConnectionRefusedError):
        seat.list_files("m-1")


def test_a_call_that_is_no_workspaces_takes_no_slot() -> None:
    assert seat_slots.slot_for(SEAT) is None and seat_slots.slot_for(SEAT, "workspace") == seat_slots.Slot(SEAT)


def test_a_rehearsal_is_told_by_its_switch(monkeypatch: pytest.MonkeyPatch) -> None:
    from workrunner_adapters import rehearse_seat

    assert seat_slots.REHEARSAL_ENV == rehearse_seat.ENV
    monkeypatch.setenv(rehearse_seat.ENV, "/a/case/home")
    assert seat_slots.slot_for(SEAT, "workspace") == seat_slots.Slot(SEAT, rehearsal=True)


def test_the_slots_are_the_accounts_whatever_home_a_rehearsal_runs_with(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv(seat_slots.DIR_ENV)
    here = seat_slots.folder(SEAT)
    monkeypatch.setenv("HOME", "/a/case/home")
    assert seat_slots.folder(SEAT) == here and not here.is_relative_to("/a/case")


def test_a_disk_that_takes_no_lock_never_stops_the_work(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    (tmp_path / "file").write_text("")
    monkeypatch.setenv(seat_slots.DIR_ENV, str(tmp_path / "file"))
    assert _takes()


def test_a_lead_command_asked_again_while_the_first_still_goes_is_told_so(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: Any
) -> None:
    """FALSIFIER: no lock on the command, and one the lead's shell gave up on goes on beside its second run."""
    rid = "01ROWINVENTED0000000000000"
    (tmp_path / "workrunner" / rid).mkdir(parents=True)
    argv = [rid, "--seat-app", f"hermes-{SEAT}", "--repo", str(REPO), "--home", str(tmp_path / "workrunner")]
    monkeypatch.setattr(row_tools, "seat_token", lambda _p: None)
    inner: list[int] = []

    def run(verb: str, *_a: Any, **_k: Any) -> str:
        if verb == "list" and not inner:
            inner.append(row_tools.main(["list", *argv]))  # the very same, meanwhile
            inner.append(row_tools.main(["cases", *argv]))  # another command is its own
        return "1"

    monkeypatch.setattr(row_tools, "run", run)
    assert row_tools.main(["list", *argv]) == 0 and inner == [1, 0]
    assert f"LIST {rid} already_running" in capsys.readouterr().out
    assert row_tools.main(["list", *argv]) == 0  # over: asked again, it runs


def test_whether_a_new_email_came_is_asked_at_once_whoever_else_asks(
    other: Any, monkeypatch: pytest.MonkeyPatch, tmp_path: Path, capsys: Any
) -> None:
    """The monitor asks it between a result and its filing. FALSIFIER: queue it, and a reply waits out two listings."""
    other(), other()
    seat, ran = _seat(monkeypatch)
    monkeypatch.setattr(seat_calls, "RealSeat", lambda *_a, **_k: seat)
    monkeypatch.setattr(row_tools, "seat_token", lambda _p: None)
    monkeypatch.setattr(
        row_tools, "run", lambda *_a, **_k: seat("read_sha", {"matter_id": "m", "file_id": "f"})["error"]
    )
    argv = ["01ROWINVENTED0000000000000", "--seat-app", f"hermes-{SEAT}", "--repo", str(REPO), "--home", str(tmp_path)]
    row_tools.main(["new", *argv])
    assert len(ran) == 1 and "not_readable" in capsys.readouterr().out


def test_a_lead_command_ends_its_wait_before_the_shells_ten_minutes() -> None:
    longest_listing_s = 214
    assert seat_lane.LEAD_WAIT_S + longest_listing_s < 600 - 60
