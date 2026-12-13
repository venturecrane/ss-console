"""Every root command the workspace sends the seat runs under the seat's own ``timeout``, shorter than the
workspace's own wait (seat_errors ``seat_command``), so a command the workspace gives up on is stopped on the
seat and never left running there.

The incident (2026-12-13): a negotiation plan read ran past the 900 s seat-call timeout three times; the
local timeout killed only the workspace's fly client, so each try could leave its plan process running on the
seat, up to three at once. Made-up apps and jobs only."""

from __future__ import annotations

import re
import shlex
import subprocess
from pathlib import Path
from typing import Any

import pytest

from workrunner_adapters import seat_calls, seat_errors, seat_litigation

REPO = Path(__file__).resolve().parents[3]
ADAPTERS = Path(__file__).resolve().parents[1]


def _seat() -> seat_calls.RealSeat:
    return seat_calls.RealSeat("hermes-example", REPO, log=lambda _line: None)


def _remote(argv: list[str]) -> list[str]:
    """The words of the command the seat runs, from a ``fly ssh console ... -C <command>`` line."""
    return shlex.split(argv[argv.index("-C") + 1])


def test_a_root_command_runs_under_the_seats_timeout_shorter_than_the_workspaces(monkeypatch: Any) -> None:
    seen: list[tuple[list[str], float]] = []

    def run(argv: list[str], **kw: Any) -> subprocess.CompletedProcess[bytes]:
        seen.append((argv, kw["timeout"]))
        return subprocess.CompletedProcess(argv, 0, b"", b"")

    monkeypatch.setattr(seat_calls.subprocess, "run", run)
    seat = _seat()
    seat._root(["/py", "-m", "jobs.negotiation.plan_by_workspace", "--held", "--ids-only", "--by", "workrunner"])
    with seat._placed("/tmp/example-record.json", b"{}") as placed:  # two more root commands: the put and the rm
        assert placed
    assert len(seen) == 3
    for argv, local in seen:
        words = _remote(argv)
        assert words[:3] == ["env", "-i", "PATH=/usr/bin:/bin"] and words[3] == "timeout"
        bound = int(words[5])
        assert words[4] == f"--kill-after={seat_errors.KILL_AFTER_S}"
        assert bound + seat_errors.KILL_AFTER_S < local == seat_calls.TIMEOUT_S


def test_a_command_the_seat_stopped_is_a_timeout_and_its_read_is_asked_again(monkeypatch: Any) -> None:
    tries: list[list[str]] = []

    def run(argv: list[str], **_kw: Any) -> subprocess.CompletedProcess[bytes]:
        tries.append(argv)
        return subprocess.CompletedProcess(argv, seat_errors.TIMED_OUT, b"", b"")

    monkeypatch.setattr(seat_calls.subprocess, "run", run)
    monkeypatch.setattr(seat_calls, "READ_PAUSE_S", 0.0)
    got = _seat()("negotiation_plan", {"job": "dry-sitting-negotiation", "files": ["x1"]})
    assert got == {"ok": False, "error": "timeout_expired"}  # as a local timeout ended before
    assert len(tries) == seat_calls.READ_TRIES
    assert all(_remote(a)[3] == "timeout" for a in tries)


def test_the_litigation_text_store_keeps_its_own_longer_bound(monkeypatch: Any, tmp_path: Path) -> None:
    seen: list[tuple[list[str], float]] = []

    def run(argv: list[str], **kw: Any) -> subprocess.CompletedProcess[bytes]:
        seen.append((argv, kw["timeout"]))
        return subprocess.CompletedProcess(argv, 0, b"", b"")

    monkeypatch.setattr(seat_litigation.subprocess, "run", run)
    _seat().op_litigation_textcache("01HZZZZZZZZZZZZZZZZZZZLITI", str(tmp_path / "store.tgz"))
    ((argv, local),) = seen
    words = _remote(argv)
    assert local == seat_litigation.TEXTCACHE_TIMEOUT_S and words[3] == "timeout"
    assert int(words[5]) + seat_errors.KILL_AFTER_S < local and int(words[5]) > seat_calls.TIMEOUT_S


@pytest.mark.parametrize("local", [5, seat_errors.SEAT_MARGIN_S + seat_errors.KILL_AFTER_S])
def test_a_wait_too_short_to_leave_the_seat_its_margin_is_refused(local: int) -> None:
    with pytest.raises(ValueError):
        seat_errors.seat_command(["true"], local)


def test_every_fly_ssh_command_in_the_adapters_goes_through_the_seats_bound() -> None:
    """A class guard, not the one call: any adapter that opens ``fly ssh console -C`` builds its command with
    ``seat_command``, so a new op cannot leave a seat process running after the workspace gives up."""
    missing = []
    for path in sorted(ADAPTERS.glob("*.py")):
        text = path.read_text(encoding="utf-8")
        for m in re.finditer(r'"ssh",\s*"console"', text):
            call = text[m.start() : m.start() + 400]
            body = text[: m.start()]
            near = body[body.rfind("\n    def ") :]  # the function this call is made in
            if "seat_command(" not in near and "seat_command(" not in call:
                missing.append(path.name)
    assert missing == []
