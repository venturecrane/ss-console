"""The runner loop's own rules: run_after and retry backoff on the manual clock, slots, the tick order."""

from __future__ import annotations

import pytest

from document_deliverables.runs.core import intake, steps, store
from document_deliverables.runs.core.runner import Runner
from document_deliverables.runs.core.runtime import Runtime
from document_deliverables.runs.standins.clock import ManualClock


def _clock(rt: Runtime) -> ManualClock:
    clock = rt.ports.clock
    assert isinstance(clock, ManualClock)
    return clock


def _submit(rt: Runtime) -> int:
    return intake.submit(
        rt.store,
        rt.registry,
        kind="quick_answer",
        inputs={"question": "q"},
        routine_id="r",
        reply_to=None,
        now=_clock(rt).now(),
    )


def test_retry_delay_doubles_from_the_declared_backoff_and_caps_at_an_hour() -> None:
    assert [steps.retry_delay(30, n) for n in (1, 2, 3, 4)] == [30, 60, 120, 240]
    assert steps.retry_delay(30, 20) == steps.MAX_BACKOFF_S
    assert steps.retry_delay(0, 5) == 0  # the reference kinds: retried at once (D18)


@pytest.mark.parametrize("delayed", [True, False])
def test_a_task_waits_for_its_run_after(rt: Runtime, delayed: bool) -> None:
    clock = _clock(rt)
    task_id = _submit(rt)
    delay = steps.retry_delay(30, 2)
    with rt.store.tx() as conn:
        conn.execute("UPDATE jobs SET run_after = ? WHERE id = ?", (clock.now() + delay if delayed else None, task_id))
    runner = Runner(rt)
    runner.start()
    try:
        runner.tick()
        # Falsifier: with no run_after the same tick claims it.
        assert (store.task(rt.store.conn, task_id)["state"] == "queued") is delayed
        if delayed:
            assert runner.idle()
            clock.advance(delay)
            runner.tick()
            assert store.task(rt.store.conn, task_id)["state"] != "queued"
    finally:
        runner.close()


def test_claims_stop_at_the_slot_count(rt: Runtime) -> None:
    ids = [_submit(rt) for _ in range(3)]
    runner = Runner(rt, slots=2)
    runner.start()
    try:
        runner.tick()
        states_now = [store.task(rt.store.conn, i)["state"] for i in ids]
        assert states_now.count("running") == 2 and states_now[2] == "queued"
    finally:
        runner.close()


def test_a_quick_task_finishes_through_the_runner(rt: Runtime) -> None:
    task_id = intake.submit(
        rt.store,
        rt.registry,
        kind="quick_answer",
        inputs={"question": "q"},
        routine_id="r",
        reply_to="someone",
        now=_clock(rt).now(),
    )
    runner = Runner(rt)
    runner.start()
    try:
        for _ in range(500):
            runner.tick()
            if store.task(rt.store.conn, task_id)["state"] == "finished":
                break
            runner.wait_io(0.02)
        assert store.task(rt.store.conn, task_id)["state"] == "finished"
        assert runner.idle()
    finally:
        runner.close()
