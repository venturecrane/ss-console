"""A release waits for a client workspace's seat call in flight, and never past the call's own bound.

The incident class (2026-12-14): every release restarts the seat, and a workspace call in flight at that moment
was cut off. One scheduled slot failed three times in one day (09:20, 10:21, 12:04 MST) and a revision task was
mid-read at the 12:04 restart. The release holds no token for the workspace app (ADR 0054), so the workspace's
calls show themselves on the seat: each runs under the release guard's shell (seat/wire/seat_bound.py), whose
argument names the most the call can run. The busy probe reads those shells; the gate waits for them; one past
its bound is named and not waited on. Every pid, mark and age here is made up.
"""

from __future__ import annotations

import json
import os
import re
import subprocess
import sys
import time
from pathlib import Path

from bin.lib.fleet import busy
from bin.tests.fleet_fakes import FakeFly

HERE = Path(busy.__file__).resolve().parent
TAG = "smd-workspace-call"


def _facts(**kw):
    base = {"lanes": [], "children": [], "crons": [], "errors": []}
    base.update(kw)
    return base


def _call(age: float | None, most: int | None = 880, pid: int = 4100) -> dict:
    return {"pid": pid, "mark": "workspace", "most_s": most, "age_s": age}


def _gate(fly: FakeFly) -> tuple[busy.BusyGate, list[float]]:
    clock = [0.0]

    def sleep(s: float) -> None:
        clock[0] += s

    return busy.BusyGate(fly, "test", sleep=sleep, clock=lambda: clock[0]), clock


# ---- the judgement ---------------------------------------------------------------------------------------------


def test_a_workspace_call_in_flight_holds_the_release_and_the_rollback() -> None:
    """FALSIFIER: drop _workspace_calls from decide and a slot mid-read is restarted under (the 12-14 class)."""
    facts = _facts(workspace_calls=[_call(40.0)])
    verdict = busy.decide(facts)
    assert verdict.busy and "client workspace seat call (pid 4100) in flight for 40s" in verdict.reasons[0]
    assert busy.decide_rollback(facts).busy  # a rollback restart would cut it off just the same
    assert not busy.decide(_facts(workspace_calls=[])).busy


def test_a_call_past_its_own_bound_is_named_and_not_waited_on() -> None:
    """The seat's ``timeout`` ends every call by its bound; one still there after it is not working, and a
    stuck call never holds releases. A call with no bound read is held to the longest any call takes."""
    over = busy.decide(_facts(workspace_calls=[_call(880 + busy.WORKSPACE_CALL_SLACK_S + 1)]))
    assert not over.busy
    assert over.overdue and "past its" in over.overdue[0] and over.overdue[0] in over.notes
    # A variation the rule was not built from: a long bound (an hour's stream) is honoured up to itself...
    assert busy.decide(_facts(workspace_calls=[_call(3000.0, most=3610)])).busy
    # ...and a claimed bound past the longest any call takes is capped.
    capped = busy.decide(_facts(workspace_calls=[_call(busy.WORKSPACE_CALL_MAX_S + 1, most=99999)]))
    assert not capped.busy and capped.overdue
    unbounded = busy.decide(_facts(workspace_calls=[_call(busy.WORKSPACE_CALL_MAX_S - 1, most=None)]))
    assert unbounded.busy
    # An age that could not be read is never idle.
    assert busy.decide(_facts(workspace_calls=[_call(None)])).busy


# ---- the gate's wait -------------------------------------------------------------------------------------------


def test_the_release_waits_for_the_call_then_proceeds_when_it_ends() -> None:
    fly = FakeFly()
    fly.probe_facts["captain-mark"] = [
        _facts(workspace_calls=[_call(10.0)]),
        _facts(workspace_calls=[_call(40.0)]),
        _facts(),
    ]
    gate, clock = _gate(fly)
    log: list[str] = []
    verdict = gate.wait_idle("captain-mark", 1800, log.append)
    assert not verdict.busy
    assert clock[0] == 2 * busy.POLL_S  # two polls, no more: it went the moment the call ended
    # The marker stood before the first probe, so no new workspace call could start (the guard refuses it).
    assert fly.quiesce_calls[0] == ("captain-mark", "set")
    assert any("client workspace seat call" in line for line in log)
    assert gate.take_pause_note("captain-mark") == ""


def test_the_release_proceeds_at_the_bound_and_says_so_in_the_seats_outcome() -> None:
    fly = FakeFly()
    stuck = 880 + busy.WORKSPACE_CALL_SLACK_S
    fly.probe_facts["captain-mark"] = [
        _facts(workspace_calls=[_call(stuck - 30)]),
        _facts(workspace_calls=[_call(stuck + 1)]),
    ]
    gate, _clock = _gate(fly)
    log: list[str] = []
    verdict = gate.wait_idle("captain-mark", 1800, log.append)
    assert not verdict.busy
    note = gate.take_pause_note("captain-mark")
    assert "client workspace seat call (pid 4100)" in note and "goes ahead without it" in note
    assert any("WARNING" in line and "past its" in line for line in log)
    assert gate.take_pause_note("captain-mark") == ""  # said once


# ---- the probe, run for real on a made-up /proc ----------------------------------------------------------------


def _at(src: str, run: Path) -> str:
    """A seat-side script with its run dir (``RUN``, and ``RUN_BEFORE_R2`` beside it) pointed into ``run``'s parent."""
    src = re.sub(r'^RUN = "[^"]*"$', f"RUN = {json.dumps(str(run))}", src, count=1, flags=re.M)
    return re.sub(
        r'^RUN_BEFORE_R2 = "[^"]*"$', f"RUN_BEFORE_R2 = {json.dumps(str(run) + '-before')}", src, count=1, flags=re.M
    )


def _fake_proc(tmp: Path, procs: dict[int, tuple[int, list[str], float]], now: float) -> Path:
    proc = tmp / "proc"
    proc.mkdir()
    hz = os.sysconf("SC_CLK_TCK")
    btime = int(now) - 5000
    (proc / "stat").write_text(f"cpu  1 2 3\nbtime {btime}\n")
    for pid, (ppid, argv, age) in procs.items():
        d = proc / str(pid)
        d.mkdir()
        (d / "cmdline").write_bytes(b"\0".join(a.encode() for a in argv) + b"\0")
        fields = ["S", str(ppid)] + ["0"] * 17 + [str(int((now - age - btime) * hz))]
        (d / "stat").write_text(f"{pid} (sh) " + " ".join(fields) + "\n")
    return proc


def test_the_probe_finds_the_guard_shell_of_each_call_and_not_its_wrapper(tmp_path: Path) -> None:
    run_dir = tmp_path / "run" / "jobs"
    run_dir.mkdir(parents=True)
    (tmp_path / "opt" / "data" / "profiles" / "operator" / "cron").mkdir(parents=True)
    now = time.time()
    tag = f"{TAG}:workspace:880"
    guard = ["/bin/sh", "-c", "guard text", tag, "timeout", "--kill-after=10", "870", "/bin/sh", "-c", "x"]
    proc = _fake_proc(
        tmp_path,
        {
            41: (1, ["/usr/bin/tini", "--", "/opt/smd/bootstrap.sh"], 900.0),
            500: (41, ["runuser", "-u", "hermes", "--", *guard], 120.0),  # a wrapper with the same word
            501: (500, guard, 120.0),
            502: (501, ["timeout", "--kill-after=10", "870", "/bin/sh", "-c", "x"], 120.0),
            600: (41, ["/bin/sh", "-c", f"echo {tag} in a string"], 30.0),  # the word inside text is not a call
        },
        now,
    )
    src = (HERE / "remote_busy_probe.py").read_text(encoding="utf-8")
    src = _at(src, run_dir)
    src = src.replace('"/opt/data/', '"' + str(tmp_path / "opt" / "data") + "/")
    src = src.replace('PROC = "/proc"', f"PROC = {json.dumps(str(proc))}")
    src = src.replace('PROC_STAT = "/proc/stat"', f"PROC_STAT = {json.dumps(str(proc / 'stat'))}")
    run = subprocess.run(
        [sys.executable, "-I", "-"], input=src, capture_output=True, text=True, timeout=30, check=False
    )
    assert run.returncode == 0, run.stderr
    facts = busy.parse_probe(run.stdout)
    calls = facts["workspace_calls"]
    assert [(c["pid"], c["mark"], c["most_s"]) for c in calls] == [(500, "workspace", 880)]
    assert 110 <= calls[0]["age_s"] <= 130
    assert "guard text" not in run.stdout  # never the command line itself
    assert busy.decide(facts).busy


# ---- the workspace is held back only when nothing else holds the release ---------------------------------------


class _MarkerFly(FakeFly):
    """A FakeFly recording, in order, each marker write (whether it holds the workspace back) and each probe."""

    def __init__(self) -> None:
        super().__init__()
        self.events: list[str] = []

    def run_python(self, app: str, source: str, timeout: float = 90):  # type: ignore[no-untyped-def]
        if "SMD_QUIESCE" in source and "ARGS = json.loads" in source:
            if '\\"action\\": \\"set\\"' in source:
                self.events.append("hold" if '\\"workspace\\": true' in source else "mark")
        elif "SMD_SELFTEST_PLANT" not in source:
            self.events.append("probe")
        return super().run_python(app, source, timeout)


CHILD = {"file": "demand-child.pid", "pid": "77", "alive": True}


def test_a_seat_busy_with_its_own_work_does_not_hold_the_workspace_back() -> None:
    """The review's case: a seat-side task kept the release waiting, and the marker held the workspace's calls
    back the whole time, then nothing restarted. Now the first probe that shows other work frees them, and
    the hold returns only when nothing else stands, with one more probe after it before the answer."""
    fly = _MarkerFly()
    fly.probe_facts["captain-mark"] = [_facts(children=[CHILD]), _facts(children=[CHILD]), _facts(), _facts()]
    gate, _clock = _gate(fly)
    verdict = gate.wait_idle("captain-mark", 1800, lambda _l: None)
    assert not verdict.busy
    assert fly.events[:3] == ["hold", "probe", "mark"]  # freed seconds after the first probe
    assert fly.events[-2:] == ["hold", "probe"]  # the idle answer comes from a probe after the hold


def test_a_seat_that_stays_busy_never_holds_the_workspace_during_the_wait() -> None:
    fly = _MarkerFly()
    fly.probe_facts["captain-mark"] = [_facts(children=[CHILD])]
    gate, _clock = _gate(fly)
    assert gate.wait_idle("captain-mark", 300, lambda _l: None).busy
    assert fly.events[0] == "hold" and "hold" not in fly.events[1:]
    gate.clear("captain-mark")  # the release decided not to restart: its marker goes, nothing held
    assert "captain-mark" not in gate._ws


def _write_marker(tmp_path: Path, run: Path, **kw: bool) -> str:
    src = busy.quiesce_source("set", "fleet:t", time.time() + 60, "r", **kw)
    src = _at(src, run).replace("os.chown(tmp, 0, 0)", "pass")
    done = subprocess.run(
        [sys.executable, "-I", "-"], input=src, capture_output=True, text=True, timeout=30, check=False
    )
    assert done.returncode == 0, done.stderr
    return (run / "quiesce").read_text()


def test_the_marker_says_workspace_true_as_the_guard_reads_it(tmp_path: Path) -> None:
    run = tmp_path / "run" / "jobs"
    run.mkdir(parents=True)
    assert '"workspace": true' in _write_marker(tmp_path, run, workspace=True)  # the guard's own grep
    assert "workspace" not in _write_marker(tmp_path, run)
    assert "restarted" not in _write_marker(tmp_path, run, workspace=True)
    both = _write_marker(tmp_path, run, workspace=True, restarted=True)  # its mail goes through, its calls do not
    assert '"workspace": true' in both and '"restarted": true' in both
