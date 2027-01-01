"""One test per fix from the review of the combined change (A1 to A4); each fails without its fix."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

from document_deliverables.runs.core import effects, spend, steps, store
from document_deliverables.runs.core.runner import Runner
from document_deliverables.runs.core.runtime import Runtime, StepRun
from document_deliverables.runs.ports.errors import ReceiverError
from document_deliverables.runs.standins.doorway import StandinDoorway
from document_deliverables.runs.tests._support import claim, make_runtime, submit

_C = 100_000


def test_an_act_that_always_raises_is_performed_twice_then_goes_to_help(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A1: a receiver with a lookup that raises every time is not retried forever."""
    performs: list[str] = []

    def always_raise(self: StandinDoorway, idem_key: str, verb: str, target: str, payload: dict[str, Any]) -> None:
        performs.append(idem_key)
        raise ReceiverError("down")

    monkeypatch.setattr(StandinDoorway, "perform", always_raise)
    rt = make_runtime(tmp_path)
    task_id = submit(rt, "posting", {"entry": "A"}, reply_to="requester-1")
    runner = Runner(rt)
    runner.start()
    try:
        for _ in range(80):
            runner.tick()
            runner.wait_io(0.01)
    finally:
        runner.close()
    assert len(performs) == 2
    assert store.task(rt.store.conn, task_id)["state"] == "waiting_help"
    codes = [r[0] for r in rt.store.conn.execute("SELECT stop_code FROM obstacles WHERE job_id = ?", (task_id,))]
    assert codes == ["effect_unknown"]


def test_absorbing_presumed_spend_gives_back_the_room_and_keeps_the_total(rt: Runtime) -> None:
    """A2: after help clears presumed_spend_at_cap, the next cap is the client's question, not help again."""
    task_id = submit(rt, "paper", {"topic": "t", "length": "full"}, cost_cap_micros=250_000)
    with rt.store.tx() as conn:
        conn.execute("UPDATE runs SET spent = ?, presumed = ? WHERE job_id = ?", (_C, _C, task_id))
    before = spend.spend_of(rt.store.conn, task_id)
    assert spend._limit_hit(rt.store.conn, task_id, 1, _C) == "cap"
    with rt.store.tx() as conn:
        assert spend.absorb_presumed(conn, task_id, 1) == _C
        assert spend.absorb_presumed(conn, task_id, 1) == 0
    row = rt.store.conn.execute("SELECT presumed FROM runs WHERE job_id = ?", (task_id,)).fetchone()
    assert int(row[0]) == 0
    assert spend.spend_of(rt.store.conn, task_id) == before
    assert spend._limit_hit(rt.store.conn, task_id, 1, _C) is None


@pytest.mark.parametrize(("source", "reused"), [("step", True), ("step_in", False)])
def test_a_handed_back_result_is_not_reused_in_a_later_generation(rt: Runtime, source: str, reused: bool) -> None:
    """A3: a step-in result records nothing it read, so it holds only in its own generation."""
    task_id = submit(rt, "scripted", {"label": "n"})
    first = claim(rt, task_id)
    run = StepRun(first, first.decl.step("prepare"), 0, steps._pre_hash(rt, first, "prepare"), 0)
    with rt.store.tx() as conn:
        steps.commit_result(conn, run, {"label": "n"}, source=source, now=rt.now())
        store.transition(conn, task_id, "queued", "requeued", now=rt.now())
        conn.execute("UPDATE jobs SET generation = 2 WHERE id = ?", (task_id,))
        conn.execute("INSERT INTO runs (job_id, generation, cost_cap, started_at) VALUES (?, 2, 0, ?)", (task_id, 0))
    second = claim(rt, task_id)
    assert steps.next_step(rt, second) == ("work" if reused else "prepare")


def test_acts_staged_from_an_explicit_site_follow_the_step_rules(rt: Runtime) -> None:
    """A4: the one staging path takes (task, generation, step, input hash) without a step attempt:
    a second staging under the same inputs writes nothing, and an undeclared verb is refused."""
    task_id = submit(rt, "posting", {"entry": "A"})
    site = effects.ActSite(task_id, 1, "post", "f" * 64, ("post_entry",))
    acts = [{"key": "post_entry", "target": "board", "payload": {"entry": "A"}}]
    with rt.store.tx() as conn:
        first = effects.stage_acts(rt, conn, site, acts, now=rt.now())
        again = effects.stage_acts(rt, conn, site, acts, now=rt.now())
    assert len(first.new) == 1 and not first.held
    assert again.ids == first.ids and again.new == ()
    with pytest.raises(effects.CtxRefused), rt.store.tx() as conn:
        effects.stage_acts(rt, conn, site, [{"key": "other", "target": "x", "payload": {}}], now=rt.now())
