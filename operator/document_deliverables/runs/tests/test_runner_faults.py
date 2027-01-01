"""The runner under misbehaving plug-ins and faults (review findings 5, 6, 7 and 10b)."""

from __future__ import annotations

import sqlite3
import time
from pathlib import Path
from typing import Any

import pytest

from document_deliverables.runs.core import signals, spend, steps, store, versions
from document_deliverables.runs.core.executor import Child
from document_deliverables.runs.core.runner import Runner, Session
from document_deliverables.runs.core.runtime import Next, Runtime, StepRun
from document_deliverables.runs.standins.responder import FileResponder
from document_deliverables.runs.tests._support import make_runtime, submit, write_kind

_SWALLOW_TOML = 'kind = "{name}"\nversion = 1\n[cost]\ncap_micros = 1\n[[step]]\nid = "s"\nmode = "code"\n'
_SWALLOW_STOP = """
from document_deliverables.runs.api import CheckVerdict, Done
def run_step(step_id, ctx):
    try:
        ctx.should_pause()
    except BaseException:
        pass
    return Done({"ok": 1})
def check_step(step_id, ctx, result):
    return CheckVerdict(ok=True)
"""
_SWALLOW_LIMIT = """
from document_deliverables.runs.api import CheckVerdict, Done
def run_step(step_id, ctx):
    try:
        ctx.model("k", {"q": 1})
    except BaseException:
        pass
    return Done({"ok": 1})
def check_step(step_id, ctx, result):
    return CheckVerdict(ok=True)
"""


def _drive(runner: Runner, rt: Runtime, task_id: int, until: tuple[str, ...], ticks: int = 300) -> str:
    for _ in range(ticks):
        runner.tick()
        state = store.task(rt.store.conn, task_id)["state"]
        if state in until:
            return state
        runner.wait_io(0.02)
    return str(store.task(rt.store.conn, task_id)["state"])


def _tick_until(runner: Runner, rt: Runtime, task_id: int, state: str, *, deadline_s: float) -> int:
    """Tick, waiting on the step children between ticks, until the task is in ``state``; the loops it took.

    Bounded by time, not a tick count: how many ticks a child needs depends on the machine's load.
    """
    deadline = time.monotonic() + deadline_s
    loops = 0
    while True:
        runner.tick()
        loops += 1
        now = str(store.task(rt.store.conn, task_id)["state"])
        if now == state:
            return loops
        if time.monotonic() > deadline:
            pytest.fail(f"job {task_id} still {now!r} after {deadline_s}s ({loops} ticks), never {state!r}")
        runner.wait_io(0.05)


def _here_it_is_sent(rt: Runtime) -> bool:
    responder = rt.ports.responder
    assert isinstance(responder, FileResponder)
    return any(s["which"] == "here_it_is" for s in responder.sent())


def _swallowing_runtime(tmp_path: Path, plugin: str) -> Runtime:
    rt = make_runtime(tmp_path)
    write_kind(rt.state_dir / "kinds", "swallow", _SWALLOW_TOML.format(name="swallow"), plugin)
    rt.registry.scan()
    return rt


def test_a_stop_served_to_the_step_wins_over_a_swallowed_raise(tmp_path: Path, monkeypatch: Any) -> None:
    rt = _swallowing_runtime(tmp_path, _SWALLOW_STOP)
    task_id = submit(rt, "swallow", {}, reply_to="someone")
    with rt.store.tx() as conn:
        conn.execute("UPDATE jobs SET stop_requested = 1 WHERE id = ?", (task_id,))
    seen: list[int] = []

    def on_stopped(rt_: Runtime, run: StepRun) -> Next:
        seen.append(run.task_id)
        with rt_.store.tx() as conn:
            store.transition(conn, run.task_id, "stopped", "stopped", now=rt_.now(), reason="stop_requested")
        return "release"

    monkeypatch.setattr(signals, "on_stopped", on_stopped)
    runner = Runner(rt)
    runner.start()
    try:
        assert _drive(runner, rt, task_id, ("finished", "stopped")) == "stopped"
    finally:
        runner.close()
    assert seen == [task_id] and not _here_it_is_sent(rt)


def test_a_cost_limit_served_to_the_step_wins_over_a_swallowed_raise(tmp_path: Path, monkeypatch: Any) -> None:
    rt = _swallowing_runtime(tmp_path, _SWALLOW_LIMIT)
    task_id = submit(rt, "swallow", {}, reply_to="someone")
    seen: list[str | None] = []

    def on_limit(rt_: Runtime, run: StepRun) -> Next:
        seen.append(run.limit_hit)
        with rt_.store.tx() as conn:
            store.transition(conn, run.task_id, "waiting_client", "question_asked", now=rt_.now())
        return "release"

    monkeypatch.setattr(spend, "on_limit", on_limit)
    runner = Runner(rt)
    runner.start()
    try:
        assert _drive(runner, rt, task_id, ("finished", "waiting_client")) == "waiting_client"
    finally:
        runner.close()
    assert seen == ["cap"] and not _here_it_is_sent(rt)


def test_a_fault_right_after_the_claim_does_not_strand_the_task(tmp_path: Path, monkeypatch: Any) -> None:
    rt = make_runtime(tmp_path)
    task_id = submit(rt, "quick_answer", {"question": "q"})
    real = versions.check_at_claim
    calls: list[int] = []

    def faulting_once(rt_: Runtime, claim_: Any) -> bool:
        calls.append(claim_.task_id)
        if len(calls) == 1:
            raise store.StoreFault("database is locked")
        return real(rt_, claim_)

    monkeypatch.setattr(versions, "check_at_claim", faulting_once)
    runner = Runner(rt)
    runner.start()
    try:
        assert _drive(runner, rt, task_id, ("finished",)) == "finished"
    finally:
        runner.close()
    assert len(calls) == 2


def test_an_sqlite_error_on_one_task_neither_crashes_the_runner_nor_stops_the_others(
    tmp_path: Path, monkeypatch: Any
) -> None:
    rt = make_runtime(tmp_path)
    broken = submit(rt, "quick_answer", {"question": "broken"})
    fine = submit(rt, "quick_answer", {"question": "fine"})
    real = steps.on_done

    def on_done(rt_: Runtime, run: StepRun, *args: Any) -> Next:
        if run.task_id == broken:
            raise sqlite3.IntegrityError("UNIQUE constraint failed: effects.idem_key")
        return real(rt_, run, *args)

    monkeypatch.setattr(steps, "on_done", on_done)
    runner = Runner(rt)
    runner.start()
    try:
        assert _drive(runner, rt, fine, ("finished",)) == "finished"
        # The broken task's child runs in its own process and may return after the fine task ends (it
        # did, under load), so tick until its outcome is handled: nothing escapes a tick meanwhile.
        loops = _tick_until(runner, rt, broken, "waiting_help", deadline_s=60.0)
        assert loops >= 1
    finally:
        runner.close()
    # The runner's own failure is an obstacle like any other: the task waits on help.
    assert broken not in rt.set_aside
    assert store.task(rt.store.conn, broken)["state"] == "waiting_help"
    assert (rt.state_dir / "defects.log").read_text().count(f"task {broken}") == 1


_QUICK_PLUGIN = """
from document_deliverables.runs.api import CheckVerdict, Done
def run_step(step_id, ctx):
    return Done(None)
def check_step(step_id, ctx, result):
    return CheckVerdict(ok=True)
"""


def test_an_outcome_written_before_the_deadline_is_not_a_timeout(tmp_path: Path, rt: Runtime) -> None:
    plugin = tmp_path / "plugin.py"
    plugin.write_text(_QUICK_PLUGIN)
    start = {"plugin": str(plugin), "module": "_workrunner_kind_quick", "step": "s", "check": False}
    child = Child.spawn(start=start, timeout_s=1.0, monotonic_now=time.monotonic())
    deadline = time.monotonic() + 10
    while child.proc.poll() is None and time.monotonic() < deadline:
        time.sleep(0.02)  # the child has written its outcome and exited
    time.sleep(1.1)  # and now its deadline has passed too
    session = Session(run=None, child=child)  # type: ignore[arg-type]  # _read touches only the child
    Runner(rt)._read(session)
    assert session.outcome == {"type": "done", "result": None}
    child.kill()
