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
import time
from pathlib import Path

import pytest

OPERATOR = Path(__file__).resolve().parents[2]
REPO = OPERATOR.parent
WORKFLOW = REPO / ".github/workflows/release-tick.yml"


def _wait_for(path: Path, timeout: float = 60.0) -> None:  # a deadline, not a sleep: returns the moment path exists
    deadline = time.monotonic() + timeout
    while not path.exists():
        if time.monotonic() > deadline:
            raise AssertionError(f"{path.name} never appeared")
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


def test_a_second_signal_does_not_interrupt_the_release(tmp_path: Path) -> None:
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
    proc.send_signal(signal.SIGTERM)
    _wait_for(tmp_path / "exiting")
    proc.send_signal(signal.SIGTERM)
    (tmp_path / "second-sent").write_text("1")
    assert proc.wait(timeout=60) == 128 + signal.SIGTERM
    assert (tmp_path / "released").exists()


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
