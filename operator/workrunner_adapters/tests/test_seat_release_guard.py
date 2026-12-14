"""A client workspace's seat calls are marked for the release and held back while it restarts the seat.

The incident class (2026-12-14): every release restarts the seat, and a workspace call in flight at that moment
was cut off. One scheduled slot failed three times in one day (09:20, 10:21, 12:04 MST) and a revision job was
mid-read at the 12:04 restart. Two patches waited out the restart after the fact (a call that never reached the
seat, a read cut in flight); the cause is a restart that did not know the call was there. Now each call runs on
the seat under the release guard (jobs/seat_bound.py): the release sees it and waits (bin/tests/
test_fleet_workspace_calls.py), and while the release's marker stands a new call is refused before it runs, so
no job starts seat work in the gap between the release's idle verdict and its restart. The workspace waits the
release out and goes on. Every app, job and path here is made up.
"""

from __future__ import annotations

import base64
import json
import shlex
import subprocess
import time
from pathlib import Path
from typing import Any

import pytest

from jobs import seat_bound

from workrunner_adapters import seat_calls
from workrunner_adapters.seat_errors import SeatUnreachable, unreachable

REPO = Path(__file__).resolve().parents[3]
JOB = "01HZZZZZZZZZZZZZZZZZZGUARD0"


def _guard(run: Path) -> str:
    """The shipped guard, its run dir pointed at ``run`` (the seat's /run/smd-jobs)."""
    assert seat_bound.GUARD.count("/run/smd-jobs/quiesce") == 1
    return seat_bound.GUARD.replace("/run/smd-jobs/quiesce", str(run / "quiesce"))


def _on_seat(run: Path, *argv: str) -> subprocess.CompletedProcess[bytes]:
    words = seat_bound.guard_words(seat_bound.WORKSPACE_MARK, 900)
    words[2] = _guard(run)
    return subprocess.run(words + list(argv), capture_output=True, timeout=30, check=False)  # noqa: S603 - sh with the repo's own guard


def _marker(run: Path, until: float) -> None:
    run.mkdir(parents=True, exist_ok=True)
    (run / "quiesce").write_text(json.dumps({"until": until, "by": "fleet:test", "reason": "r", "set_at": 0}))


# ---- the guard, run for real ------------------------------------------------------------------------------------


def test_with_no_release_marker_the_call_runs_and_its_exit_comes_back(tmp_path: Path) -> None:
    done = _on_seat(tmp_path / "run", "sh", "-c", "echo ran; exit 3")
    assert done.stdout == b"ran\n" and done.returncode == 3
    seat_bound.raise_if_timed_out(done, 900)  # an exit the command chose is not a drain


def test_while_a_release_marker_stands_nothing_starts_on_the_seat(tmp_path: Path) -> None:
    """The drain: a job's call (its first, or any) is refused before it runs, and says so."""
    run, made = tmp_path / "run", tmp_path / "made"
    _marker(run, time.time() + 600)
    done = _on_seat(run, "sh", "-c", f"touch {shlex.quote(str(made))}")
    assert not made.exists()
    assert done.returncode == seat_bound.DRAINING_RC and seat_bound.DRAINING.encode() in done.stdout
    with pytest.raises(seat_bound.SeatDraining):
        seat_bound.raise_if_timed_out(done, 900)
    # A marker past its expiry stops nothing (a release that died never starves the workspace).
    _marker(run, time.time() - 5)
    assert _on_seat(run, "sh", "-c", f"touch {shlex.quote(str(made))}").returncode == 0 and made.exists()


def test_a_command_exiting_75_on_its_own_is_not_read_as_a_drain() -> None:
    done = subprocess.CompletedProcess(["x"], seat_bound.DRAINING_RC, b"some output\n", b"")
    seat_bound.raise_if_timed_out(done, 900)


# ---- every route a workspace call takes is marked ---------------------------------------------------------------


def _seat() -> seat_calls.RealSeat:
    return seat_calls.RealSeat("hermes-example", REPO, log=lambda _line: None)


def test_every_route_of_a_workspace_call_carries_the_guard(monkeypatch: pytest.MonkeyPatch) -> None:
    seen: list[dict[str, Any]] = []

    def run(argv: list[str], **kw: Any) -> subprocess.CompletedProcess[bytes]:
        seen.append({"argv": argv, "env": kw.get("env")})
        return subprocess.CompletedProcess(argv, 0, b"@@SEAT@@{}\n", b"")

    monkeypatch.setattr(seat_calls.subprocess, "run", run)
    seat = _seat()
    seat._root(["true"])  # fly ssh, root
    seat._connector("print(1)")  # seat-probe.sh, the agent user
    words = shlex.split(seen[0]["argv"][seen[0]["argv"].index("-C") + 1])
    assert words[3:6] == ["/bin/sh", "-c", seat_bound.GUARD]
    assert words[6] == f"{seat_bound.CALL_TAG}:{seat_bound.WORKSPACE_MARK}:880" and words[7] == "timeout"
    env = seen[1]["env"]
    assert env["SMD_SEAT_CALL"] == words[6]
    assert base64.b64decode(env["SMD_SEAT_GUARD_B64"]).decode() == seat_bound.GUARD


def test_the_jobs_runner_seat_and_a_child_carry_the_mark(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    """The matter pulls and read-backs go through the jobs runner's ssh seat (seat-probe.sh); the litigation
    lane's jobs runner is a child process with a seat of its own. Both carry the workspace's mark."""
    from jobs import seat as jobs_seat

    from workrunner_adapters import litigation_sitting

    monkeypatch.delenv(seat_bound.CALL_ENV, raising=False)
    envs: list[dict[str, str]] = []

    def run(argv: list[str], **kw: Any) -> subprocess.CompletedProcess[str]:
        envs.append(kw["env"])
        return subprocess.CompletedProcess(argv, 0, '@@SEAT@@{"documents": []}\n', "")

    monkeypatch.setattr(jobs_seat.subprocess, "run", run)
    probe = tmp_path / "seat-probe.sh"
    probe.write_text("#!/bin/sh\n")
    seat = _seat()
    seat.probe = probe
    ssh = seat._ssh_seat()
    assert ssh.mark == seat.mark == seat_bound.WORKSPACE_MARK
    ssh.list_files("m-1")
    assert envs[-1]["SMD_SEAT_CALL"].startswith(seat_bound.CALL_TAG + ":workspace:")
    jobs_seat.SshSeat("example", probe=str(probe)).list_files("m-1")  # a seat no workspace made: unmarked
    assert "SMD_SEAT_CALL" not in envs[-1]
    env = litigation_sitting.child_env(tmp_path / "home", tmp_path / "job", JOB, str(probe))
    assert env[seat_bound.CALL_ENV] == seat_bound.WORKSPACE_MARK
    monkeypatch.setenv(seat_bound.CALL_ENV, env[seat_bound.CALL_ENV])  # the child's own seat, from that
    jobs_seat.SshSeat("example", probe=str(probe)).list_files("m-1")
    assert "SMD_SEAT_CALL" in envs[-1]


def test_a_call_with_no_mark_is_as_it_was(monkeypatch: pytest.MonkeyPatch) -> None:
    """A hand probe, the triage's probes, the fleet's own: no guard, nothing held back by a release."""
    monkeypatch.delenv(seat_bound.CALL_ENV, raising=False)
    assert seat_bound.seat_command(["true"], 900).split()[3] == "timeout"
    assert set(seat_bound.probe_env(900)) == {seat_bound.PROBE_ENV}
    for bad in ("Workspace", "x;rm", "", "a" * 41):  # a mark that is not a short word is no mark
        assert seat_bound.call_mark(bad) is None


# ---- the workspace waits the release out ------------------------------------------------------------------------


class Clock:
    def __init__(self) -> None:
        self.now = 0.0
        self.slept: list[float] = []

    def monotonic(self) -> float:
        return self.now

    def sleep(self, s: float) -> None:
        self.slept.append(s)
        self.now += s


def _timed_seat(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> tuple[seat_calls.RealSeat, Clock]:
    clock = Clock()
    monkeypatch.setattr(seat_calls, "time", clock)
    return seat_calls.RealSeat("hermes-example", REPO, log=lambda _line: None, scratch=tmp_path / "rb"), clock


def _drained_then(clock: Clock, drain_until: float, down_until: float, answer: dict[str, Any]) -> Any:
    tries: list[float] = []

    def op(**_: Any) -> dict[str, Any]:
        tries.append(clock.now)
        if clock.now < drain_until:
            raise seat_bound.SeatDraining("a release is restarting the seat")
        if clock.now < down_until:
            raise SeatUnreachable("no answer from the seat")
        return answer

    op.tries = tries  # type: ignore[attr-defined]
    return op


@pytest.mark.parametrize("op", ["deliver", "file", "stop"])
def test_a_refused_write_waits_the_release_out_and_is_sent_once_it_is_over(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, op: str
) -> None:
    """A refused call did nothing on the seat, so even a write (asked once on any other failure) is asked again
    while the release's marker stands: 20 minutes here, the release's wait for its other work."""
    seat, clock = _timed_seat(monkeypatch, tmp_path)
    fn = _drained_then(clock, 1200, 0, {"ok": True})
    monkeypatch.setattr(seat, f"op_{op}", fn)
    assert seat(op, {}) == {"ok": True}
    assert 1200 <= clock.now <= 1200 + seat_calls.DRAIN_PAUSE_S and len(fn.tries) > 2


@pytest.mark.parametrize("op", ["negotiation_plan", "envelope", "chron_release"])
def test_a_refused_read_waits_out_the_drain_and_then_the_restart_from_its_own_start(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, op: str
) -> None:
    """After the drain the seat restarts for two minutes: the restart patience (RESTART_WAIT_S) counts from the
    restart, not from the call, so a 20-minute drain does not use it up. chron_release (a take write) and
    envelope are kinds the 12-14 slot was not."""
    seat, clock = _timed_seat(monkeypatch, tmp_path)
    fn = _drained_then(clock, 1200, 1200 + 120, {"ok": True})
    monkeypatch.setattr(seat, f"op_{op}", fn)
    assert seat(op, {}) == {"ok": True}
    assert clock.now < 1200 + seat_calls.DRAIN_PAUSE_S + seat_calls.RESTART_WAIT_S


def test_a_drain_that_never_ends_fails_as_out_of_reach_and_no_later(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """Bounded: past DRAIN_WAIT_S the call fails with an unreachable code, which the claim reruns (RERUN)."""
    seat, clock = _timed_seat(monkeypatch, tmp_path)
    fn = _drained_then(clock, 10**9, 0, {"ok": True})
    monkeypatch.setattr(seat, "op_deliver", fn)
    got = seat("deliver", {})
    assert got == {"ok": False, "error": "seat_draining"} and unreachable(got["error"])
    assert clock.now <= seat_calls.DRAIN_WAIT_S
    assert seat_calls.DRAIN_WAIT_S > 1800  # longer than the release's own wait for a quiet seat
