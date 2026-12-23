"""A cancelled release run frees its leases (2026-10-30).

A release-tick run cancelled at 21:37Z died holding A&P's seat lease. Python's
default SIGTERM ran no ``__exit__``, and the workflow shell never passed the
runner's signal to fleet at all, so the lease sat in D1 for its 2 h TTL and every
tick recorded A&P waiting_idle while nothing reached A&P or the seats behind it.
These run real processes and send real signals: a fake would prove nothing about
either half.
"""

from __future__ import annotations

import json
import os
import re
import signal
import subprocess
import sys
import textwrap
import threading
import time
from pathlib import Path
from typing import Any, Callable

import pytest

from bin.tests.fleet_fakes import settle_clock  # noqa: F401 - a fixture, used by name

OPERATOR = Path(__file__).resolve().parents[2]
REPO = OPERATOR.parent
WORKFLOW = REPO / ".github/workflows/release-tick.yml"


def _wait_for(path: Path, timeout: float = 60.0, parse: Any = None) -> Any:
    """A deadline, not a sleep: returns the moment ``path`` exists, or with ``parse``, the moment its text is
    whole and parses (a file can exist before its writer has written it), and returns what it parsed."""
    deadline = time.monotonic() + timeout
    while True:
        if path.exists():
            if parse is None:
                return None
            try:
                return parse(path.read_text())
            except (OSError, ValueError):
                pass
        if time.monotonic() > deadline:
            raise AssertionError(f"{path.name} never appeared whole")
        time.sleep(0.05)


def _holder(tmp_path: Path, install: bool) -> subprocess.Popen[bytes]:
    """A process holding a 'lease' whose __exit__ writes a file, as SeatLease's deletes the row.

    "ready" is written in the with-body, after __enter__ has returned. Written
    inside __enter__, the signal could land before the lease was held at all,
    so the test failed whenever the runner was slow (CI run 49183272573) and the
    falsifier could pass for the wrong reason. A signal inside the take itself
    is covered on the real leases by the gap tests below.
    """
    script = tmp_path / "hold.py"
    script.write_text(
        textwrap.dedent(
            f"""
            import sys, time
            from pathlib import Path
            from bin.lib.fleet import cli

            class Lease:
                def __enter__(self):
                    return self
                def __exit__(self, *exc):
                    Path({str(tmp_path / "released")!r}).write_text("1")

            if {install!r}:
                cli.install_signal_exits()
            with Lease():
                Path({str(tmp_path / "ready")!r}).write_text("1")
                time.sleep(30)
            """
        )
    )
    env = {**os.environ, "PYTHONPATH": str(OPERATOR)}
    return subprocess.Popen([sys.executable, str(script)], cwd=OPERATOR, env=env)  # noqa: S603 - a tmp_path script under sys.executable


def test_sigterm_releases_a_held_lease(tmp_path: Path) -> None:
    proc = _holder(tmp_path, install=True)
    _wait_for(tmp_path / "ready")
    proc.send_signal(signal.SIGTERM)
    assert proc.wait(timeout=60) == 128 + signal.SIGTERM
    assert (tmp_path / "released").exists()


def test_without_the_handler_sigterm_leaks_the_lease(tmp_path: Path) -> None:
    """The falsifier: the same holder without install_signal_exits leaks, so the test above can fail."""
    proc = _holder(tmp_path, install=False)
    _wait_for(tmp_path / "ready")
    proc.send_signal(signal.SIGTERM)
    assert proc.wait(timeout=60) == -signal.SIGTERM
    assert not (tmp_path / "released").exists()


def _gap_holder(tmp_path: Path, kind: str, sig: str, point: str) -> subprocess.Popen[bytes]:
    """A real Lease or SeatLease over a store that is interrupted mid-take.

    The store writes our lease row and is then interrupted before __enter__ can
    return: ``point`` "signal" sends the process a signal right after the write
    (a runner's cancel landing while D1 answers), "error" makes the read-back
    after the write raise (a dropped connection). Either way the row is ours and
    must be gone when the process ends; left behind, it blocks every release to
    that seat for the lease's 2 h TTL. The leases left in the store are written
    out from a finally, which the handler's unwinding exit runs.
    """
    script = tmp_path / "gap.py"
    script.write_text(
        textwrap.dedent(
            f"""
            import json, os, signal
            from pathlib import Path
            from bin.lib.fleet import cli
            from bin.lib.fleet.waves import Lease, SeatLease
            from bin.tests.fleet_fakes import FakeStore

            class Interrupted(FakeStore):
                def acquire_lease(self, holder, rid, name="rollout"):
                    super().acquire_lease(holder, rid, name)
                    if {point!r} == "error":
                        raise ConnectionError("the read-back after the write failed")
                    os.kill(os.getpid(), signal.{sig})
                    return dict(self.leases[name])

            cli.install_signal_exits()
            store = Interrupted()
            if {kind!r} == "seat":
                lease = SeatLease(store, "h-1", "seat-a", "rel-1")
            else:
                lease = Lease(store, "h-1", "rel-1")
            try:
                with lease:
                    Path({str(tmp_path / "body")!r}).write_text("1")
            finally:
                Path({str(tmp_path / "left")!r}).write_text(json.dumps(store.leases))
            """
        )
    )
    env = {**os.environ, "PYTHONPATH": str(OPERATOR)}
    return subprocess.Popen([sys.executable, str(script)], cwd=OPERATOR, env=env, stderr=subprocess.DEVNULL)  # noqa: S603 - a tmp_path script under sys.executable


@pytest.mark.parametrize(
    ("kind", "sig", "point", "code"),
    [
        ("seat", "SIGTERM", "signal", 128 + signal.SIGTERM),
        ("fleet", "SIGTERM", "signal", 128 + signal.SIGTERM),
        ("seat", "SIGHUP", "signal", 128 + signal.SIGHUP),
        ("seat", "SIGTERM", "error", 1),
        ("fleet", "SIGTERM", "error", 1),
    ],
)
def test_an_interruption_inside_the_take_frees_the_lease(
    tmp_path: Path, kind: str, sig: str, point: str, code: int
) -> None:
    """A lease is ours from the moment its row is written, not from when __enter__ returns."""
    proc = _gap_holder(tmp_path, kind, sig, point)
    assert proc.wait(timeout=60) == code
    assert not (tmp_path / "body").exists()  # interrupted inside the take, as intended
    assert json.loads((tmp_path / "left").read_text()) == {}


@pytest.mark.parametrize(
    ("first", "second"),
    [
        (signal.SIGTERM, signal.SIGTERM),  # run_fleet forwards the runner's INT and its TERM as two TERMs
        (signal.SIGINT, signal.SIGTERM),  # fleet signalled directly, as a person's Ctrl-C then a kill
        (signal.SIGTERM, signal.SIGINT),
    ],
)
def test_a_second_signal_does_not_interrupt_the_release(tmp_path: Path, first: int, second: int) -> None:
    """The runner sends INT then TERM and run_fleet forwards both: the second must not cut __exit__ short."""
    script = tmp_path / "twice.py"
    script.write_text(
        textwrap.dedent(
            f"""
            import time
            from pathlib import Path
            from bin.lib.fleet import cli

            class Lease:
                def __enter__(self):
                    return self
                def __exit__(self, *exc):
                    Path({str(tmp_path / "exiting")!r}).write_text("1")
                    deadline = time.monotonic() + 30
                    while not Path({str(tmp_path / "second-sent")!r}).exists() and time.monotonic() < deadline:
                        time.sleep(0.01)
                    time.sleep(0.2)  # the row's DELETE still in flight when the second signal lands
                    Path({str(tmp_path / "released")!r}).write_text("1")

            cli.install_signal_exits()
            with Lease():
                Path({str(tmp_path / "ready")!r}).write_text("1")
                time.sleep(30)
            """
        )
    )
    env = {**os.environ, "PYTHONPATH": str(OPERATOR)}
    proc = subprocess.Popen([sys.executable, str(script)], cwd=OPERATOR, env=env, stderr=subprocess.DEVNULL)  # noqa: S603 - a tmp_path script under sys.executable
    _wait_for(tmp_path / "ready")
    proc.send_signal(first)
    _wait_for(tmp_path / "exiting")
    proc.send_signal(second)
    (tmp_path / "second-sent").write_text("1")
    assert proc.wait(timeout=60) == 128 + first
    assert (tmp_path / "released").exists()


def _run_script(tmp_path: Path, name: str, body: str) -> subprocess.Popen[bytes]:
    script = tmp_path / name
    script.write_text(textwrap.dedent(body))
    env = {**os.environ, "PYTHONPATH": str(OPERATOR)}
    return subprocess.Popen([sys.executable, str(script)], cwd=OPERATOR, env=env, stderr=subprocess.DEVNULL)  # noqa: S603 - a tmp_path script under sys.executable


_WATCHED_STORE = """
import json, threading
from pathlib import Path
from bin.tests.fleet_fakes import FakeStore

OUT = Path({out!r})
LOCK = threading.Lock()

class Watched(FakeStore):
    def _dump(self):
        with LOCK:  # workers take their leases at the same moment
            tmp = OUT / "leases.tmp"
            tmp.write_text(json.dumps(self.leases))
            tmp.replace(OUT / "leases.json")
    def acquire_lease(self, *a, **k):
        row = super().acquire_lease(*a, **k)
        self._dump()
        return row
    def shorten_lease(self, *a, **k):
        super().shorten_lease(*a, **k)
        self._dump()
    def release_lease(self, *a, **k):
        super().release_lease(*a, **k)
        self._dump()
"""


def _leases(tmp_path: Path) -> dict[str, dict[str, str]]:
    return json.loads((tmp_path / "leases.json").read_text())


def _wait_until(what: str, cond: Callable[[], bool], timeout: float = 30.0) -> float:
    """Seconds until ``cond()`` held; fails after ``timeout``."""
    start = time.monotonic()
    while not cond():
        if time.monotonic() - start > timeout:
            raise AssertionError(f"{what}: not within {timeout:.0f}s")
        time.sleep(0.05)
    return time.monotonic() - start


@pytest.mark.parametrize(
    "during_submit",
    [
        False,  # the main thread is waiting on its workers when the cancel lands
        True,  # it is still submitting the ring's last seat: the workers already running are stopped all the same
    ],
)
def test_a_cancelled_parallel_ring_stops_its_workers_and_never_frees_a_seat_mid_deploy(
    tmp_path: Path, during_submit: bool
) -> None:
    """Signals reach only the main thread. The rule: a seat lease means "this seat may be changing".

    Three seats run at once: two in a busy-gate wait (``cli.Ctx.sleep``, the wait
    every fleet poller gets) and one inside ``Fly.deploy`` whose command ignores
    the cancel. A fourth is queued. After one SIGTERM the two waiting seats'
    leases are gone within the bound (well under the runner's ~10 s to its kill)
    and the queued seat never starts. The deploying seat's lease is NOT freed:
    it is shortened to the deploy's own bound and named cancelled-mid-deploy, so
    a second run by another holder finds the seat held and deploys nothing.
    """
    proc = _run_script(
        tmp_path,
        "ring.py",
        _WATCHED_STORE.format(out=str(tmp_path))
        + f"""
import time
from bin.lib.fleet import cli, signals
from bin.lib.fleet.fly import Fly
from bin.lib.fleet.rings import Ring
from bin.lib.fleet.rollout import SeatOutcome
from bin.lib.fleet.runner import Result
from bin.lib.fleet.waves import Waves

class DeafRunner:
    def run(self, argv, **kw):
        (OUT / "in-deploy").write_text("1")  # inside Fly.deploy's changing step from here
        time.sleep(120)  # a deploy command that hears no cancel
        return Result(0, "", "")

def do_seat(seat, ring):
    (OUT / f"started-{{seat}}").write_text("1")
    if seat == "seat-c":
        Fly(DeafRunner(), ".").deploy("hermes-seat-c", "registry.fly.io/hermes-fleet:v1", "fly.toml")
    else:
        cli.Ctx.sleep(600)
    return SeatOutcome(seat, "done", "")

if {during_submit!r}:
    from bin.lib.fleet import waves

    class HeldPool(waves.ThreadPoolExecutor):
        def submit(self, fn, *args, **kw):
            if args and args[0] == "seat-d":
                (OUT / "submitting-seat-d").write_text("1")
                while True:
                    time.sleep(0.01)  # the main thread is still submitting when the cancel lands
            return super().submit(fn, *args, **kw)

    waves.ThreadPoolExecutor = HeldPool

cli.install_signal_exits()
store = Watched()
try:
    Waves(store, lambda line: None).run(
        [Ring(1, ["seat-a", "seat-b", "seat-c", "seat-d"], 3)], do_seat, release={{"release_id": "rel-1"}},
        only=None, parallel=3, dry_run=False, lease=None, holder="h-1",
    )
except cli.Terminated:
    (OUT / "first-done").write_text("1")
# The next run (another process in life; here the cancel is cleared to stand for it).
signals.CANCELLED.clear()

def deploy_again(seat, ring):
    (OUT / "second-deployed").write_text("1")
    return SeatOutcome(seat, "done", "")

out = Waves(store, lambda line: None).run(
    [Ring(1, ["seat-c"], 1)], deploy_again, release={{"release_id": "rel-2"}},
    only=None, parallel=1, dry_run=False, lease=None, holder="h-2",
)
(OUT / "second.json.tmp").write_text(json.dumps([[o.seat, o.state, o.detail] for o in out.outcomes]))
(OUT / "second.json.tmp").rename(OUT / "second.json")
""",
    )
    try:
        for seat in ("seat-a", "seat-b", "seat-c"):
            _wait_for(tmp_path / f"started-{seat}")
        # The cancel must land while seat-c is inside the deploy, not before it: a
        # worker whose step fleet cannot name keeps its row for the TTL instead.
        _wait_for(tmp_path / "in-deploy")
        if during_submit:
            _wait_for(tmp_path / "submitting-seat-d")
        assert sorted(_leases(tmp_path)) == ["seat:seat-a", "seat:seat-b", "seat:seat-c"]
        proc.send_signal(signal.SIGTERM)
        freed_in = _wait_until("the waiting seats freed", lambda: sorted(_leases(tmp_path)) == ["seat:seat-c"])
        assert freed_in < 6.0, f"waiting seats' leases freed only after {freed_in:.1f}s"
        _wait_for(tmp_path / "second.json", parse=json.loads)
        row = _leases(tmp_path)["seat:seat-c"]
        assert row["holder"] == "h-1" and row["release_id"] == "rel-1:cancelled-mid-deploy"
        assert row["expires_at"].startswith("in ") and int(row["expires_at"][3:-1]) <= 1200 + 600
        [[seat, state, detail]] = json.loads((tmp_path / "second.json").read_text())
        assert (seat, state) == ("seat-c", "waiting_idle") and "cancelled-mid-deploy" in detail
        assert not (tmp_path / "second-deployed").exists()
        assert not (tmp_path / "started-seat-d").exists()
    finally:
        proc.kill()  # the deaf deploy keeps the process alive until the runner's kill; this is that kill
        proc.wait(timeout=30)


@pytest.mark.parametrize("width", [1, 2])  # 1: the seat runs in the main thread; 2: in a worker
@pytest.mark.parametrize(
    ("step", "kept_as"),
    [
        ("probe", None),  # a read whose child is dead: the seat is known not to be changing
        ("quiesce", "rel-1:cancelled-mid-exec"),  # a write: held its Fly --timeout (90 s) plus transit from its death
    ],
)
def test_a_cancelled_command_is_killed_and_only_a_read_frees_its_seat(
    tmp_path: Path, step: str, kept_as: str | None, width: int
) -> None:
    """CommandRunner kills the running child on a cancel; the lease follows what that child was doing."""
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    fake_fly = bin_dir / "fly"
    fake_fly.write_text(
        "#!/bin/sh\n"
        'case "$*" in\n'
        f'  *\'machines list\'*) echo \'[{{"id": "m1", "state": "started"}}]\' ;;\n'
        f"  *'machine exec'*) echo $$ > {tmp_path}/child.pid.tmp && mv {tmp_path}/child.pid.tmp {tmp_path}/child.pid;"
        " exec sleep 60 ;;\n"
        "esac\n"
    )
    fake_fly.chmod(0o755)
    proc = _run_script(
        tmp_path,
        "cut.py",
        _WATCHED_STORE.format(out=str(tmp_path))
        + f"""
import os
os.environ["PATH"] = {str(bin_dir)!r} + os.pathsep + os.environ["PATH"]
from bin.lib.fleet import cli
from bin.lib.fleet.busy import BusyGate
from bin.lib.fleet.fly import Fly
from bin.lib.fleet.rings import Ring
from bin.lib.fleet.rollout import SeatOutcome
from bin.lib.fleet.runner import CommandRunner
from bin.lib.fleet.waves import Waves

gate = BusyGate(Fly(CommandRunner(), "."), "h-1")

def do_seat(seat, ring):
    if {step!r} == "probe":
        gate.probe(seat)
    else:
        gate.quiesce(seat, "rollout")
    return SeatOutcome(seat, "done", "")

cli.install_signal_exits()
store = Watched()
try:
    Waves(store, lambda line: None).run(
        [Ring(1, ["seat-a"], {width})], do_seat, release={{"release_id": "rel-1"}},
        only=None, parallel={width}, dry_run=False, lease=None, holder="h-1",
    )
finally:
    (OUT / "unwound").write_text("1")
""",
    )
    try:
        child = _wait_for(tmp_path / "child.pid", parse=int)
        proc.send_signal(signal.SIGTERM)
        took = _wait_until("the seat's lease settled", lambda: (tmp_path / "unwound").exists())
        assert took < 6.0
        with pytest.raises(ProcessLookupError):
            os.kill(child, 0)  # killed and reaped before the cancel unwound
        left = _leases(tmp_path)
        if kept_as is None:
            assert left == {}
        else:
            assert left["seat:seat-a"]["release_id"] == kept_as
            assert (
                0 < int(left["seat:seat-a"]["expires_at"][3:-1]) <= 100
            )  # 90 + 10 s transit, never a flat 600 s for an exec
        assert proc.wait(timeout=60) == 128 + signal.SIGTERM
    finally:
        if proc.poll() is None:
            proc.kill()
            proc.wait(timeout=30)


def test_a_worker_starts_no_command_after_the_cancel(tmp_path: Path) -> None:
    """A late worker's cleanup (gate.clear in a finally) runs nothing once the run is cancelled.

    The seat-side clear already removes only this run's own marker
    (test_fleet_busy.py::test_quiesce_set_and_clear_only_its_own_marker); this
    keeps a cancelled worker from reaching the seat at all.
    """
    from bin.lib.fleet import signals
    from bin.lib.fleet.runner import CommandRunner

    marker = tmp_path / "ran"
    seen: list[BaseException] = []

    def worker() -> None:
        try:
            CommandRunner().run(["sh", "-c", f"echo 1 > {marker}"])
        except BaseException as exc:  # noqa: BLE001 - recorded for the assertion
            seen.append(exc)

    signals.CANCELLED.set()
    try:
        t = threading.Thread(target=worker)
        t.start()
        t.join(timeout=30)
    finally:
        signals.CANCELLED.clear()
    assert len(seen) == 1 and isinstance(seen[0], signals.Cancelled)
    assert not marker.exists()


def test_a_signal_right_after_the_tick_takes_the_fleet_lease_frees_it(tmp_path: Path) -> None:
    """Ticker took the fleet lease by hand outside its try, so a signal in that gap skipped the finally."""
    proc = _run_script(
        tmp_path,
        "tick.py",
        f"""
        import json, os, signal
        from pathlib import Path
        from bin.lib.fleet import cli, waves
        from bin.lib.fleet.tick import Ticker
        from bin.tests.fleet_fakes import FakeStore

        taken = waves.Lease.__enter__

        def enter_then_signal(self):
            out = taken(self)
            os.kill(os.getpid(), signal.SIGTERM)  # lands as __enter__ returns, before the caller's next line
            return out

        waves.Lease.__enter__ = enter_then_signal
        cli.install_signal_exits()
        store = FakeStore()
        try:
            Ticker(store, lambda line: None, lambda: 0.0).run([], {{"release_id": "rel-1"}}, lambda s, r: None, "h-1")
        finally:
            Path({str(tmp_path / "left")!r}).write_text(json.dumps(store.leases))
        """,
    )
    assert proc.wait(timeout=60) == 128 + signal.SIGTERM
    assert json.loads((tmp_path / "left").read_text()) == {}


def test_a_refused_take_leaves_the_other_holders_lease(tmp_path: Path) -> None:
    """The release on a failed take deletes only our own row: a seat held by another stays held."""
    from bin.lib.fleet.waves import SeatHeld, SeatLease
    from bin.tests.fleet_fakes import FakeStore

    store = FakeStore()
    store.acquire_lease("other", "rel-0", "seat:seat-a")
    with pytest.raises(SeatHeld):
        with SeatLease(store, "h-1", "seat-a", "rel-1"):
            pass
    assert store.leases["seat:seat-a"]["holder"] == "other"


def _run_fleet_function() -> str:
    text = WORKFLOW.read_text()
    m = re.search(r"^( +)run_fleet\(\) \{\n.*?^\1\}\n", text, re.S | re.M)
    if m is None:
        pytest.fail("release-tick.yml lost its run_fleet signal forwarder")
    return textwrap.dedent(m.group(0))


def _widened(fn: str) -> str:
    """run_fleet with time passing right after the fork, as on a loaded runner."""
    out, n = re.subn(r'^(\s*)(operator/bin/fleet "\$@" &)\n', r"\1\2\n\1sleep 1\n", fn, count=1, flags=re.M)
    if n != 1:
        pytest.fail('run_fleet no longer forks fleet as `operator/bin/fleet "$@" &`; update _widened')
    return out


@pytest.mark.parametrize(
    ("sig", "widen"),
    [
        (signal.SIGINT, False),  # what the runner sends first
        (signal.SIGTERM, False),  # what it sends next
        # The cancel lands between the fork and fleet's pid being known: armed only
        # after the fork, the forwarder lost it and fleet ran on to the runner's kill.
        (signal.SIGINT, True),
    ],
)
def test_the_workflow_shell_forwards_cancellation_to_fleet(tmp_path: Path, sig: int, widen: bool) -> None:
    """The runner signals the step's bash; run_fleet must hand fleet a SIGTERM and return its exit.

    Waits on conditions only: the fake fleet writes "ready" once it is running,
    which is after run_fleet's trap is armed, so the signal can never land
    before the forwarder exists, however slow the runner.
    """
    fake = tmp_path / "operator/bin/fleet"
    fake.parent.mkdir(parents=True)
    fake.write_text(
        "#!/usr/bin/env bash\n"
        f"trap 'echo 1 > {tmp_path}/got-term; exit 143' TERM\n"
        f"echo 1 > {tmp_path}/ready\n"
        "for _ in $(seq 600); do sleep 0.1; done\n"  # bounded: a failed run must not leave it looping for weeks
    )
    fake.chmod(0o755)
    step = tmp_path / "step.sh"
    fn = _run_fleet_function()
    if widen:
        fn = _widened(fn)
    step.write_text("set -euo pipefail\n" + fn + "set +e\nrun_fleet release latest --tick\nrc=$?\n"
                    f"echo \"$rc\" > {tmp_path}/rc\n")  # fmt: skip
    proc = subprocess.Popen(["bash", str(step)], cwd=tmp_path, start_new_session=True)  # noqa: S603 - the workflow function in a tmp_path script
    try:
        _wait_for(tmp_path / "ready")
        os.kill(proc.pid, sig)  # to the step's shell only, as the runner does
        proc.wait(timeout=60)
    finally:
        try:  # the step and the fake fleet share one session; leave nothing running if the test fails
            os.killpg(proc.pid, signal.SIGKILL)
        except ProcessLookupError:
            pass
    assert (tmp_path / "got-term").exists()
    assert (tmp_path / "rc").read_text().strip() == "143"


class _TimingOutRunner:
    """Answers a machine listing; any other fly command overruns, as CommandRunner reports it."""

    def run(self, argv: list[str], **_kw: object) -> object:
        from bin.lib.fleet.runner import CommandTimeout, Result

        if "machines" in argv and "list" in argv:
            return Result(0, '[{"id": "m1", "state": "started"}]', "")
        raise CommandTimeout(f"{argv[0]} gave no answer in 1200s ({' '.join(argv[:3])} ...)")


@pytest.mark.parametrize(
    ("step", "kept_as"),
    [
        ("deploy", "rel-1:timed-out-mid-deploy"),  # Fly may still be updating the Machine
        ("restart", "rel-1:timed-out-mid-restart"),
        # Its request may still land for 90 + 10 s from the kill: the lease waits that out, then frees.
        ("quiesce", None),
        ("probe", None),  # a read: its child is killed and gone, the seat is as it was
    ],
)
def test_a_timed_out_seat_change_keeps_the_seat_held_and_a_timed_out_read_frees_it(
    step: str, kept_as: str | None, settle_clock: Any
) -> None:
    """A seat-changing command that times out may still be changing the seat at Fly, as one a cancel cut short.

    The seat's own error path (here, as the rollout's: catch ToolingError, report
    tooling_error) runs as before; the lease follows what the command was doing:
    a deploy or restart keeps it for Fly's 600 s, a timed-out exec's 100 s are
    waited out and the lease is then freed, and a read frees at once.
    """
    from bin.lib.fleet.busy import BusyGate
    from bin.lib.fleet.fly import Fly
    from bin.lib.fleet.rings import Ring
    from bin.lib.fleet.rollout import SeatOutcome
    from bin.lib.fleet.runner import ToolingError
    from bin.lib.fleet.waves import Waves
    from bin.tests.fleet_fakes import FakeStore

    fly = Fly(_TimingOutRunner(), ".")  # type: ignore[arg-type]
    gate = BusyGate(fly, "h-1")
    calls = {
        "deploy": lambda seat: fly.deploy(f"hermes-{seat}", "registry.fly.io/hermes-fleet:v1", "fly.toml"),
        "restart": lambda seat: fly.restart(f"hermes-{seat}"),
        "quiesce": lambda seat: gate.quiesce(seat, "rollout"),
        "probe": lambda seat: gate.probe(seat),
    }

    def do_seat(seat: str, ring: int) -> SeatOutcome:
        try:
            calls[step](seat)
        except ToolingError as exc:
            return SeatOutcome(seat, "tooling_error", str(exc))
        return SeatOutcome(seat, "done", "")

    store = FakeStore()
    first = Waves(store, lambda line: None).run(  # type: ignore[arg-type]
        [Ring(1, ["seat-a"], 1)], do_seat, release={"release_id": "rel-1"},
        only=None, parallel=1, dry_run=False, lease=None, holder="h-1",
    )  # fmt: skip
    assert [o.state for o in first.outcomes] == ["tooling_error"]
    deployed: list[str] = []

    def deploy_again(seat: str, ring: int) -> SeatOutcome:
        deployed.append(seat)
        return SeatOutcome(seat, "done", "")

    second = Waves(store, lambda line: None).run(  # type: ignore[arg-type]
        [Ring(1, ["seat-a"], 1)], deploy_again, release={"release_id": "rel-2"},
        only=None, parallel=1, dry_run=False, lease=None, holder="h-2",
    )  # fmt: skip
    waited = sum(settle_clock.waits)
    if kept_as is None:
        assert deployed == ["seat-a"]
        assert (99 < waited <= 101) if step == "quiesce" else waited == 0
    else:
        row = store.leases["seat:seat-a"]
        assert (row["holder"], row["release_id"], row["expires_at"]) == ("h-1", kept_as, "in 600s")
        assert deployed == [] and second.outcomes[0].state == "waiting_idle"
        assert kept_as in second.outcomes[0].detail
        assert waited == 0  # far too long to block the ring on: the row's own expiry bounds it


def test_command_runner_kills_an_overrunning_child_and_reports_a_timeout(tmp_path: Path) -> None:
    from bin.lib.fleet.runner import CommandRunner, CommandTimeout

    pid_file = tmp_path / "pid"
    with pytest.raises(CommandTimeout):
        CommandRunner().run(["sh", "-c", f"echo $$ > {pid_file}; exec sleep 30"], timeout=0.5)
    with pytest.raises(ProcessLookupError):
        os.kill(int(pid_file.read_text()), 0)  # killed and reaped before the timeout was reported


# A cancel the main thread is not woken for (2026-12-16, CI run 49727100655). A signal handler runs only when the
# main thread next executes Python, so a signal that lands as it starts to wait waits with it. Landing one in that
# instant is luck; the same state is made every time by handing the signal to another thread while the main thread
# is already waiting: it is pending, and nothing wakes the main thread.
_UNWOKEN = """
import os, signal, threading, time
from bin.lib.fleet import cli, signals
from bin.lib.fleet.rings import Ring
from bin.lib.fleet.rollout import SeatOutcome
from bin.lib.fleet.waves import Waves
from bin.tests.fleet_fakes import FakeStore

cli.install_signal_exits()
sent = []

def cancel_unwoken():
    time.sleep(0.5)
    sent.append(time.monotonic())
    signal.pthread_kill(threading.get_ident(), signal.SIGTERM)

def do_seat(seat, ring):
    if seat == "seat-a":
        cancel_unwoken()
    until = time.monotonic() + 20
    while time.monotonic() < until and not signals.CANCELLED.is_set():
        time.sleep(0.02)
    signals.check()
    return SeatOutcome(seat, "done", "")

def in_a_ring():
    Waves(FakeStore(), lambda line: None).run(
        [Ring(1, ["seat-a", "seat-b"], 2)], do_seat, release={"release_id": "r"}, only=None, parallel=2,
        dry_run=False, lease=None, holder="h")

def in_a_pause():
    threading.Thread(target=cancel_unwoken, daemon=True).start()
    signals.pause(20)

def settling_a_cut_step():
    signals._note_cut("timed-out-mid-exec", time.monotonic() + 20)
    threading.Thread(target=cancel_unwoken, daemon=True).start()
    signals.wait_out_cut()

def holding_the_events_lock():
    # The signal lands inside Event.wait, between its taking the event's lock and its parking.
    real = signals.CANCELLED._cond.wait
    def wait(timeout=None):
        sent.append(time.monotonic())
        os.kill(os.getpid(), signal.SIGTERM)
        return real(timeout)
    signals.CANCELLED._cond.wait = wait
    threading.Timer(0.5, lambda: sent or (sent.append(time.monotonic()), os.kill(os.getpid(), signal.SIGTERM))).start()
    signals.pause(20)
"""


@pytest.mark.parametrize("where", ["in_a_ring", "in_a_pause", "settling_a_cut_step", "holding_the_events_lock"])
def test_a_cancel_the_main_thread_was_not_woken_for_is_acted_on_all_the_same(tmp_path: Path, where: str) -> None:
    proc = _run_script(
        tmp_path,
        "unwoken.py",
        _UNWOKEN
        + f"""
from pathlib import Path
try:
    {where}()
finally:
    Path({str(tmp_path / "took")!r}).write_text(str(time.monotonic() - sent[0]))
""",
    )
    try:
        assert proc.wait(timeout=90) == 128 + signal.SIGTERM
    finally:
        proc.kill()
    # The wait itself is 20 s: acted on well inside it, not at its end.
    assert float((tmp_path / "took").read_text()) < 10
