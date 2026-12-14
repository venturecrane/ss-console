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
import sys
import time
from pathlib import Path
from typing import Any

import pytest

from jobs import seat_bound

from workrunner_adapters import seat_calls
from workrunner_adapters.seat_errors import unreachable

REPO = Path(__file__).resolve().parents[3]
JOB = "01HZZZZZZZZZZZZZZZZZZGUARD0"


def _guard(run: Path) -> str:
    """The shipped guard, its run dir pointed at ``run`` (the seat's /run/smd-jobs)."""
    assert seat_bound.GUARD.count(seat_bound.QUIESCE_MARKER) == 1
    return seat_bound.GUARD.replace(seat_bound.QUIESCE_MARKER, str(run / "quiesce"))


def _on_seat(run: Path, *argv: str) -> subprocess.CompletedProcess[bytes]:
    words = seat_bound.guard_words(seat_bound.WORKSPACE_MARK, 900)
    words[2] = _guard(run)
    return subprocess.run(words + list(argv), capture_output=True, timeout=30, check=False)  # noqa: S603 - sh with the repo's own guard


def _marker(run: Path, until: float, workspace: bool = True) -> None:
    """The marker as bin/lib/fleet/remote_quiesce.py writes it (json.dump, its default separators)."""
    run.mkdir(parents=True, exist_ok=True)
    body: dict[str, Any] = {"until": until, "by": "fleet:test", "reason": "r", "set_at": 0}
    if workspace:
        body["workspace"] = True
    (run / "quiesce").write_text(json.dumps(body))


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
    assert seat_bound.DRAINING.encode() in done.stderr  # read there when the output goes to a file
    with pytest.raises(seat_bound.SeatDraining):
        seat_bound.raise_if_timed_out(done, 900)
    # A release waiting on the seat's own work (its marker not holding the workspace) holds nothing back here.
    _marker(run, time.time() + 600, workspace=False)
    assert _on_seat(run, "sh", "-c", "echo ran").stdout == b"ran\n"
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


# ---- a refused call is waited out where it is made, and only it runs again -------------------------------------

REFUSED = subprocess.CompletedProcess([], seat_bound.DRAINING_RC, seat_bound.DRAINING + "\n", seat_bound.DRAINING)


class FakeSeat:
    """``subprocess.run`` for every seat call, a stood-in clock, and a release that refuses one kind of call
    (``refuse``: its first two tries) before letting it through. Counts the calls that ran on the seat."""

    def __init__(self, monkeypatch: pytest.MonkeyPatch, refuse: str) -> None:
        self.refuse, self.refused, self.ran = refuse, 0, []  # type: list[str]
        self.now, self.slept = 0.0, []  # type: float, list[float]
        monkeypatch.setattr(subprocess, "run", self.run)
        monkeypatch.delenv(seat_bound.CALL_DEADLINE_ENV, raising=False)  # no job deadline: the drain alone
        monkeypatch.setattr(time, "sleep", self.sleep)
        monkeypatch.setattr(time, "monotonic", lambda: self.now)

    def sleep(self, s: float) -> None:
        self.slept.append(s)
        self.now += s

    @staticmethod
    def kind(argv: list[str]) -> str:
        text = " ".join(map(str, argv))
        if "-C" in argv:
            return "rm" if " rm -f " in f" {text} " else "root"
        if "add_file(" in text:
            return "add"
        if "b64decode" in text:
            return "list"  # the jobs runner's ssh seat (a read-back)
        return "connector"

    def run(self, argv: list[str], **kw: Any) -> subprocess.CompletedProcess[Any]:
        kind, text = self.kind(argv), kw.get("text")
        if kind == self.refuse and self.refused < 2:
            self.refused += 1
            out = REFUSED.stdout if text else REFUSED.stdout.encode()
            return subprocess.CompletedProcess(argv, REFUSED.returncode, out, out)
        self.ran.append(kind)
        if kind == "add":
            out = '@@SEAT@@{"ok": true, "folder_id": "F1", "value": {"fileId": "f1"}}\n'
        elif kind == "list":
            out = '@@SEAT@@{"documents": []}\n'
        else:
            out = ""
        return subprocess.CompletedProcess(argv, 0, out if text else out.encode(), "" if text else b"")


@pytest.mark.parametrize("refuse", ["add", "rm", "list"])
def test_a_filing_refused_at_any_of_its_calls_uploads_the_draft_exactly_once(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, refuse: str
) -> None:
    """The review's case: the release's marker went up during the upload, the spool's removal or the read-back.
    Each refused call waits and runs again alone; the upload (the add_file connector call) runs exactly once."""
    from jobs import filing

    fake = FakeSeat(monkeypatch, refuse)
    seat = seat_calls.RealSeat("hermes-example", REPO, log=lambda _line: None, scratch=tmp_path / "rb")
    seat.probe = tmp_path / "seat-probe.sh"
    seat.probe.write_text("#!/bin/sh\n")

    def prove_one(ssh: Any, *_a: Any, **_k: Any) -> dict[str, Any]:
        ssh.list_files("M")  # the read-back's own seat call
        return {"id": "f1"}

    monkeypatch.setattr(filing, "prove_one", prove_one)
    draft = tmp_path / "draft.docx"
    draft.write_bytes(b"a made-up draft")
    got = seat("file", {"matter_id": "M", "folder_id": "F1", "folder_name": "x", "name": "d.docx", "path": str(draft)})
    assert got["ok"] and got["file_id"] == "f1"
    assert fake.ran.count("add") == 1 and fake.refused == 2
    assert fake.slept == [seat_bound.DRAIN_PAUSE_S] * 2  # waited at the refused call, nowhere else


def test_the_litigation_childs_filing_refused_mid_send_waits_and_files_once(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """The litigation lane's jobs runner, a child of the workspace, files through its own seat
    (jobs/workspace_seat.py): a refusal during send_missing is waited out at that call, the file sent once and
    the send not held for a person."""
    from jobs import filing
    from jobs.workspace_seat import WorkspaceSeat

    fake = FakeSeat(monkeypatch, "add")
    monkeypatch.setenv(seat_bound.CALL_ENV, seat_bound.WORKSPACE_MARK)
    probe = tmp_path / "seat-probe.sh"
    probe.write_text("#!/bin/sh\n")
    local = tmp_path / "list.xlsx"
    local.write_bytes(b"a made-up list")
    import hashlib

    row = {"name": "list.xlsx", "local_path": str(local), "sha256": hashlib.sha256(local.read_bytes()).hexdigest()}
    row["bytes"] = local.stat().st_size
    sent, how = filing.send_missing(
        WorkspaceSeat("example", probe=str(probe)), "M", "F1", [row], {}, filing.SendRecord(tmp_path / "d.json"),
        lambda _line: None, scratch=tmp_path / "s", tries=1, pause=0.0,
    )  # fmt: skip
    assert how == "ok" and sent is not None and sent.sent == 1
    assert fake.ran.count("add") == 1 and fake.refused == 2


def test_a_text_store_stream_refused_is_waited_out_and_its_file_holds_only_the_store(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """The litigation store streams to a file, so the refusal is read from the error stream, and the file is
    emptied before the call runs again."""
    monkeypatch.delenv(seat_bound.CALL_DEADLINE_ENV, raising=False)
    tries: list[int] = []

    def run(argv: list[str], **kw: Any) -> subprocess.CompletedProcess[Any]:
        tries.append(1)
        out = kw["stdout"]
        if len(tries) == 1:
            out.write(seat_bound.DRAINING.encode() + b"\n")
            return subprocess.CompletedProcess(argv, seat_bound.DRAINING_RC, None, seat_bound.DRAINING.encode())
        out.write(b"STORE")
        return subprocess.CompletedProcess(argv, 0, None, b"")

    monkeypatch.setattr(subprocess, "run", run)
    monkeypatch.setattr(time, "sleep", lambda _s: None)
    dest = tmp_path / "store.tgz"
    got = _seat().op_litigation_textcache("01HZZZZZZZZZZZZZZZZZZZLITI", str(dest))
    assert got == {"ok": True, "bytes": 5} and dest.read_bytes() == b"STORE" and len(tries) == 2


def test_a_drain_that_never_ends_fails_as_out_of_reach_and_no_later(monkeypatch: pytest.MonkeyPatch) -> None:
    """Bounded: past DRAIN_WAIT_S the call raises SeatDraining, an unreachable code the claim reruns (RERUN)."""
    monkeypatch.delenv(seat_bound.CALL_DEADLINE_ENV, raising=False)
    now = [0.0]
    monkeypatch.setattr(time, "monotonic", lambda: now[0])
    monkeypatch.setattr(time, "sleep", lambda s: now.__setitem__(0, now[0] + s))
    monkeypatch.setattr(
        subprocess, "run", lambda argv, **_kw: subprocess.CompletedProcess(argv, 75, REFUSED.stdout.encode(), b"")
    )
    got = _seat()("deliver", {"job": JOB, "record": {}, "confirm": None})
    assert got == {"ok": False, "error": "seat_draining"} and unreachable(got["error"])
    assert now[0] <= seat_bound.DRAIN_WAIT_S
    assert seat_bound.DRAIN_WAIT_S > 1800  # longer than the release's own wait for a quiet seat


# ---- defence: the upload scripts never add bytes the file already holds ----------------------------------------

_FAKE_CLIENT = """
import json, os
LOG = os.environ["FAKE_LOG"]
HELD = os.environ["FAKE_HELD"].encode()
def note(what):
    open(LOG, "a").write(what + "\\n")
class C:
    def get(self, path, **params):
        return {"value": [{"id": "f1", "name": "d", "fileExtension": ".docx", "folder": {"id": "F1"}}]}
    def download_file(self, mid, fid):
        return {}, HELD
    def add_file(self, mid, name, data, folder_id=None):
        note("add_file")
    def add_file_version(self, mid, fid, data, **kw):
        note("add_file_version")
    def create_folder(self, mid, name):
        return {"id": "F2"}
def build_client_from_env():
    return C()
"""


def _run_script(tmp_path: Path, script: str, held: bytes, args: list[str]) -> tuple[str, str]:
    pkg = tmp_path / "lib" / "smokeball_connector"
    pkg.mkdir(parents=True, exist_ok=True)
    (pkg / "__init__.py").write_text("")
    (pkg / "client.py").write_text(_FAKE_CLIENT)
    log = tmp_path / "calls.log"
    log.write_text("")
    spool = tmp_path / "spool"
    spool.write_bytes(b"our bytes")
    done = subprocess.run(  # noqa: S603 - this interpreter on the repo's own seat script, a stand-in client
        [sys.executable, "-c", script, *[str(spool) if a == "<spool>" else a for a in args]],
        capture_output=True, text=True, timeout=30, check=True,
        env={"PYTHONPATH": str(tmp_path / "lib"), "FAKE_LOG": str(log), "FAKE_HELD": held.decode()},
    )  # fmt: skip
    return done.stdout, log.read_text()


@pytest.mark.parametrize(("held", "adds"), [(b"our bytes", 0), (b"other bytes", 1)])
def test_the_file_script_adds_nothing_the_folder_already_holds(tmp_path: Path, held: bytes, adds: int) -> None:
    out, calls = _run_script(tmp_path, seat_calls.FILE_SCRIPT, held, ["M", "F1", "x", "<spool>", "d.docx"])
    assert calls.count("add_file") == adds and '"ok": true' in out


@pytest.mark.parametrize(("held", "adds"), [(b"our bytes", 0), (b"other bytes", 1)])
def test_the_version_script_uploads_nothing_the_file_already_holds(tmp_path: Path, held: bytes, adds: int) -> None:
    out, calls = _run_script(tmp_path, seat_calls.VERSION_SCRIPT, held, ["M", "f1", "v1", "F1", "d.docx", "<spool>"])
    assert calls.count("add_file_version") == adds and '"ok": true' in out


# ---- a refused call never waits past the job's own deadline ----------------------------------------------------


def _refusing(monkeypatch: pytest.MonkeyPatch) -> list[float]:
    """A seat that refuses every call, and one clock for both the wait and the wall: returns its seconds."""
    now = [1_000_000.0]
    monkeypatch.setattr(time, "monotonic", lambda: now[0])
    monkeypatch.setattr(time, "time", lambda: now[0])
    monkeypatch.setattr(time, "sleep", lambda s: now.__setitem__(0, now[0] + s))
    monkeypatch.setattr(
        subprocess, "run", lambda argv, **_kw: subprocess.CompletedProcess(argv, 75, REFUSED.stdout.encode(), b"")
    )
    return now


def test_a_refusal_late_in_a_job_stops_waiting_at_its_deadline_not_at_its_wall(monkeypatch: pytest.MonkeyPatch) -> None:
    """Review item d: a hold late in a run waited the full 45 minutes and the job was killed at its wall. With
    95 s left before its deadline it waits what fits (three pauses) and ends out of reach, which the claim runs
    again (RERUN), long before the wall."""
    now = _refusing(monkeypatch)
    start = now[0]
    with pytest.raises(seat_bound.SeatDraining):
        seat_bound.run_call(
            ["x"], 900, run=subprocess.run, sleep=time.sleep, clock=time.monotonic, wall=time.time, deadline=start + 95
        )
    assert now[0] - start == 3 * seat_bound.DRAIN_PAUSE_S  # the pauses that fit, the last try at 90 s
    # The deadline the job's driver set reaches every call it and its children make, a RealSeat op included.
    now[0] = start
    monkeypatch.setenv(seat_bound.CALL_DEADLINE_ENV, repr(start + 10))
    got = _seat()("deliver", {"job": JOB, "record": {}, "confirm": None})
    assert got == {"ok": False, "error": "seat_draining"} and unreachable(got["error"]) and now[0] == start


def test_with_no_deadline_known_a_refused_call_waits_the_whole_drain(monkeypatch: pytest.MonkeyPatch) -> None:
    now = _refusing(monkeypatch)
    monkeypatch.delenv(seat_bound.CALL_DEADLINE_ENV, raising=False)
    start = now[0]
    with pytest.raises(seat_bound.SeatDraining):
        seat_bound.run_call(["x"], 900, run=subprocess.run, sleep=time.sleep, clock=time.monotonic, wall=time.time)
    assert seat_bound.DRAIN_WAIT_S - seat_bound.DRAIN_PAUSE_S <= now[0] - start <= seat_bound.DRAIN_WAIT_S


def test_a_drivers_deadline_is_set_once_as_a_wall_time(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv(seat_bound.CALL_DEADLINE_ENV, raising=False)
    assert seat_bound.call_deadline() is None
    seat_bound.set_call_deadline(time.monotonic() + 600)
    assert abs(seat_bound.call_deadline() - (time.time() + 600)) < 5  # type: ignore[operator]
    monkeypatch.setenv(seat_bound.CALL_DEADLINE_ENV, "not a time")
    assert seat_bound.call_deadline() is None
