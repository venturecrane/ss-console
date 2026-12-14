"""A cancel stops NEW work only: bookkeeping and our own cleanup still run (2026-12-13).

D1 goes through the same CommandRunner as Fly, so when "no command after a
cancel" covered every command, a cancelled worker's lease DELETE or UPDATE was
refused before wrangler ran and every seat of a parallel ring stayed held for
the 2 h TTL; the finally-clear of the quiesce marker was refused too, recorded
as a cut, and left the seat claiming no client job for 30 minutes. These run
the real FleetStore, D1, Fly, BusyGate and CommandRunner; only process
creation is replaced, by a recorder that answers as wrangler and flyctl would.
"""

from __future__ import annotations

import base64
import json
import re
import subprocess
import threading
import time
import zlib
from types import SimpleNamespace
from typing import Any, Iterator

import pytest

from bin.lib.fleet import ids, runner, signals
from bin.lib.fleet.busy import BusyGate, Verdict
from bin.lib.fleet.d1 import D1, FleetStore
from bin.lib.fleet.fly import Fly
from bin.lib.fleet.rings import Ring
from bin.lib.fleet.rollout import SeatOutcome
from bin.lib.fleet.runner import CommandRunner, CommandTimeout, Result, ToolingError
from bin.lib.fleet.waves import SeatLease, Waves

HOLDER = "h-1"
RID = "img-cancel01"


class Recorder:
    """Stands in for subprocess.Popen inside CommandRunner: records each command and answers it."""

    def __init__(self) -> None:
        self.sql: list[str] = []
        self.marker: list[str] = []  # "set" / "clear", from each quiesce exec
        self.deploying = threading.Event()
        self.lock = threading.Lock()

    def popen(self, argv: list[str], **_kw: Any) -> "FakeProc":
        return FakeProc(self, list(argv))


class FakeProc:
    def __init__(self, rec: Recorder, argv: list[str]) -> None:
        self.rec, self.argv, self.returncode, self.killed = rec, argv, 0, False

    def communicate(self, input: str | None = None, timeout: float | None = None) -> tuple[str, str]:
        argv = self.argv
        if self.killed:
            return "", ""  # reaped after the kill
        if "wrangler" in argv:
            with self.rec.lock:
                self.rec.sql.append(argv[-1])
            rows = [{"lease_name": "x", "holder": HOLDER}] if argv[-1].startswith("SELECT * FROM fleet_lease") else []
            return json.dumps([{"results": rows, "success": True}]), ""
        if "deploy" in argv:
            self.rec.deploying.set()
            time.sleep(timeout or 0)  # a deploy that runs on until the runner gives up on it
            raise subprocess.TimeoutExpired(argv, timeout or 0)
        if "machines" in argv and "list" in argv:
            return '[{"id": "m1", "state": "started"}]', ""
        if "exec" in argv:
            action = _exec_action(argv)
            with self.rec.lock:
                self.rec.marker.append(action)
            return ("SMD_QUIESCE set {}" if action == "set" else "SMD_QUIESCE cleared"), ""
        return "", ""

    def kill(self) -> None:
        self.killed = True
        self.returncode = -9


@pytest.fixture
def rec(monkeypatch: pytest.MonkeyPatch) -> Iterator[Recorder]:
    recorder = Recorder()
    monkeypatch.setattr(runner.subprocess, "Popen", recorder.popen)
    try:
        yield recorder
    finally:
        signals.CANCELLED.clear()


def _deleted(rec: Recorder, seat: str) -> bool:
    name = ids.sql_str(f"seat:{seat}")
    return any(s.startswith("DELETE FROM fleet_lease") and name in s for s in rec.sql)


def _shortened(rec: Recorder, seat: str, why: str, seconds: int) -> bool:
    name, label = ids.sql_str(f"seat:{seat}"), ids.sql_str(why)
    return any(
        s.startswith("UPDATE fleet_lease") and name in s and label in s and f"+{seconds} seconds" in s for s in rec.sql
    )


def test_after_a_cancel_a_worker_still_frees_its_lease_and_a_cut_deploy_holds_600s(rec: Recorder) -> None:
    """In a worker: a seat it is done with is DELETEd; a seat whose deploy the cancel cut short is kept 600 s."""
    store = FleetStore(D1(CommandRunner(), "."))
    fly = Fly(CommandRunner(), ".")
    seen: dict[str, BaseException] = {}

    def worker() -> None:
        done = SeatLease(store, HOLDER, "seat-a", RID)
        done.__enter__()
        deploying = SeatLease(store, HOLDER, "seat-b", RID)
        try:
            with deploying:
                fly.deploy("hermes-seat-b", "registry.fly.io/hermes-fleet:v1", "fly.toml")
        except BaseException as exc:  # noqa: BLE001 - recorded for the assertion
            seen["deploy"] = exc
        done.__exit__(None, None, None)  # after the cancel: bookkeeping still runs

    t = threading.Thread(target=worker)
    t.start()
    assert rec.deploying.wait(timeout=30)
    signals.CANCELLED.set()
    t.join(timeout=30)
    assert isinstance(seen["deploy"], signals.Cancelled)
    assert _shortened(rec, "seat-b", f"{RID}:cancelled-mid-deploy", 600)
    assert not _deleted(rec, "seat-b")
    assert _deleted(rec, "seat-a")


def test_a_worker_cancelled_in_wait_idle_frees_its_lease_at_once_and_clears_its_marker(rec: Recorder) -> None:
    """Waiting changes nothing: a cancel during the busy wait deletes the row and clears the marker it wrote."""
    store = FleetStore(D1(CommandRunner(), "."))

    class Busy(BusyGate):
        def probe(self, seat: str, judge: Any = None) -> Verdict:
            return Verdict(True, ["a client job is running"])

    gate = Busy(Fly(CommandRunner(), "."), HOLDER)
    waiting = threading.Event()

    def do_seat(seat: str, ring: int) -> SeatOutcome:
        waiting.set()
        gate.wait_idle(seat, 600, lambda line: None)
        return SeatOutcome(seat, "done", "")

    raised: list[BaseException] = []

    def run() -> None:  # stands for the main thread, which a real cancel reaches first
        try:
            Waves(store, lambda line: None).run(
                [Ring(1, ["seat-a"], 2)], do_seat, release={"release_id": RID},
                only=None, parallel=2, dry_run=False, lease=None, holder=HOLDER,
            )  # fmt: skip
        except BaseException as exc:  # noqa: BLE001 - recorded for the assertion
            raised.append(exc)

    t = threading.Thread(target=run)
    t.start()
    assert waiting.wait(timeout=30)
    deadline = time.monotonic() + 30
    while rec.marker[:1] != ["set"] and time.monotonic() < deadline:
        time.sleep(0.01)
    signals.CANCELLED.set()
    cancelled_at = time.monotonic()
    t.join(timeout=30)
    took = time.monotonic() - cancelled_at
    assert raised and isinstance(raised[0], signals.Cancelled)
    assert rec.marker[0] == "set" and rec.marker[-1] == "clear"
    assert _deleted(rec, "seat-a")
    assert not any(s.startswith("UPDATE fleet_lease") for s in rec.sql)  # nothing was changing: no hold
    assert took < 2.0, f"freed only after {took:.1f}s"


def test_a_refused_start_is_not_a_cut() -> None:
    """A worker's seat-changing call refused after the cancel ran nothing, so it holds nothing."""
    out: dict[str, object] = {}

    def worker() -> None:
        try:
            with signals.changing("exec", 90):
                signals.refuse_new_work()
        except signals.Cancelled:
            out["cut"] = signals.take_cut()

    signals.CANCELLED.set()
    try:
        t = threading.Thread(target=worker)
        t.start()
        t.join(timeout=30)
    finally:
        signals.CANCELLED.clear()
    assert out == {"cut": None}


def test_cleanup_after_a_cancel_is_capped_at_the_unwind_bound(rec: Recorder) -> None:
    """Bookkeeping runs after the cancel, but each command is cut to UNWIND_TIMEOUT_S, inside the runner's kill."""
    timeouts: list[float | None] = []

    class Slow(FakeProc):
        def communicate(self, input: str | None = None, timeout: float | None = None) -> tuple[str, str]:
            timeouts.append(timeout)
            return json.dumps([{"results": [], "success": True}]), ""

    def worker() -> None:
        runner.subprocess.Popen = lambda argv, **kw: Slow(rec, list(argv))  # type: ignore[assignment]
        FleetStore(D1(CommandRunner(), ".")).release_lease(HOLDER, "seat:seat-a")

    signals.CANCELLED.set()
    t = threading.Thread(target=worker)
    t.start()
    t.join(timeout=30)
    assert timeouts and all(x is not None and x <= signals.UNWIND_TIMEOUT_S for x in timeouts)


# -- each step's own settle bound (2026-12-13) --------------------------------------------
# An unfinished step holds the seat only while the seat may still be changing:
# a deploy or restart for FLY_SIDE_S after flyctl dies (Fly carries on), an exec
# only until the --timeout Fly itself ends it at. A timed-out exec is past that.


def _exec_action(argv: list[str]) -> str:
    encoded = re.search(r"b64decode\('([^']+)'\)", " ".join(argv))
    source = zlib.decompress(base64.b64decode(encoded.group(1))).decode() if encoded else ""
    line = re.search(r"^ARGS = json\.loads\((.*)\)$", source, re.M)
    return json.loads(json.loads(line.group(1))).get("action", "?") if line else "?"


class ScriptedFlyRunner:
    """Fly's runner: answers like flyctl, and times out the commands it is told to, as CommandRunner would."""

    def __init__(self, *, time_out_sets_after: int | None = None, time_out_deploy: bool = False) -> None:
        self.marker: list[str] = []
        self.time_out_sets_after, self.time_out_deploy = time_out_sets_after, time_out_deploy

    def run(self, argv: list[str], **_kw: Any) -> Result:
        if "machines" in argv and "list" in argv:
            return Result(0, '[{"id": "m1", "state": "started"}]', "")
        if "deploy" in argv:
            if self.time_out_deploy:
                raise CommandTimeout("fly gave no answer in 1200s (fly deploy -a ...)")
            return Result(0, "", "")
        if "exec" in argv:
            action = _exec_action(argv)
            sets = self.marker.count("set")
            self.marker.append(action)
            if action == "set" and self.time_out_sets_after is not None and sets >= self.time_out_sets_after:
                raise CommandTimeout("fly gave no answer in 120s (fly machine exec ...)")
            return Result(0, "SMD_QUIESCE set {}" if action == "set" else "SMD_QUIESCE cleared", "")
        return Result(0, "", "")


class _Idle(BusyGate):
    def probe(self, seat: str, judge: Any = None) -> Verdict:
        return Verdict(False)


def _one_seat(rec: Recorder, do_seat: Any) -> list[SeatOutcome]:
    store = FleetStore(D1(CommandRunner(), "."))
    result = Waves(store, lambda line: None).run(
        [Ring(1, ["seat-a"], 1)], do_seat, release={"release_id": RID},
        only=None, parallel=1, dry_run=False, lease=None, holder=HOLDER,
    )  # fmt: skip
    return result.outcomes


def test_a_renew_that_times_out_mid_release_still_frees_the_lease_and_clears_the_marker(rec: Recorder) -> None:
    """Uncancelled release: the marker renewal times out, the release succeeds, and the end of it clears."""
    fly = ScriptedFlyRunner(time_out_sets_after=1)  # the first set (the wait) answers; the renewal times out
    gate = _Idle(Fly(fly, "."), HOLDER)  # type: ignore[arg-type]

    def do_seat(seat: str, ring: int) -> SeatOutcome:
        gate.wait_idle(seat, 600, lambda line: None)
        try:
            gate.renew(seat, lambda line: None)  # swallows the timeout, as in a real release
            return SeatOutcome(seat, "done", "")
        finally:
            gate.clear(seat)  # the release's end (rollout.py, bundles.py)

    assert [o.state for o in _one_seat(rec, do_seat)] == ["done"]
    assert fly.marker == ["set", "set", "clear"]
    assert _deleted(rec, "seat-a") and not any(s.startswith("UPDATE fleet_lease") for s in rec.sql)


def test_a_quiesce_that_times_out_in_the_busy_wait_clears_and_frees(rec: Recorder) -> None:
    """Nothing deployed: the wait's own marker write timing out leaves no hold and no 30-minute pause."""
    fly = ScriptedFlyRunner(time_out_sets_after=0)
    gate = _Idle(Fly(fly, "."), HOLDER)  # type: ignore[arg-type]

    def do_seat(seat: str, ring: int) -> SeatOutcome:
        try:
            gate.wait_idle(seat, 600, lambda line: None)
            return SeatOutcome(seat, "done", "")
        except ToolingError as exc:
            return SeatOutcome(seat, "tooling_error", str(exc))
        finally:
            gate.clear(seat)

    assert [o.state for o in _one_seat(rec, do_seat)] == ["tooling_error"]
    assert fly.marker == ["set", "clear"]
    assert _deleted(rec, "seat-a") and not any(s.startswith("UPDATE fleet_lease") for s in rec.sql)


def test_a_deploy_cut_short_holds_600s_and_keeps_the_marker(rec: Recorder) -> None:
    """Fly may still be updating the Machine: the lease is kept for FLY_SIDE_S and no job may start."""
    fly = ScriptedFlyRunner(time_out_deploy=True)
    flyc = Fly(fly, ".")  # type: ignore[arg-type]
    gate = _Idle(flyc, HOLDER)

    def do_seat(seat: str, ring: int) -> SeatOutcome:
        gate.wait_idle(seat, 600, lambda line: None)
        try:
            flyc.deploy(f"hermes-{seat}", "registry.fly.io/hermes-fleet:v1", "fly.toml")
            return SeatOutcome(seat, "done", "")
        except ToolingError as exc:
            return SeatOutcome(seat, "tooling_error", str(exc))
        finally:
            gate.clear(seat)

    assert [o.state for o in _one_seat(rec, do_seat)] == ["tooling_error"]
    assert fly.marker == ["set"]  # the marker stands: the seat may still restart under Fly
    assert _shortened(rec, "seat-a", f"{RID}:timed-out-mid-deploy", 600)
    assert not _deleted(rec, "seat-a")


def test_a_cancelled_exec_holds_no_longer_than_the_rest_of_its_fly_timeout(monkeypatch: pytest.MonkeyPatch) -> None:
    """Cut short just after it began, a 90 s exec holds at most 90 s; once its Fly timeout has passed, nothing."""
    out: dict[str, Any] = {}

    def worker() -> None:
        try:
            with signals.changing("exec", 120, 90, fly_ends_it=True):
                raise signals.Cancelled("cut")
        except signals.Cancelled:
            out["now"] = signals.peek_cut()
            later = time.monotonic() + 91
            monkeypatch.setattr(signals, "time", SimpleNamespace(monotonic=lambda: later))
            out["past"] = signals.take_cut()

    t = threading.Thread(target=worker)
    t.start()
    t.join(timeout=30)
    reason, left = out["now"]
    assert reason == "cancelled-mid-exec" and 0 < left <= 90
    assert out["past"] is None
