"""Outside calls and acts under store faults, re-staging and finishing (review findings 2, 4 and 6).

The rule they pin: a store fault changes nothing, so a call or act that already
happened outside is recorded on the retry, never made again.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

from document_deliverables.runs.core import effects, events, help, spend, steps, store
from document_deliverables.runs.core.runtime import Runtime
from document_deliverables.runs.standins.doorway import StandinDoorway
from document_deliverables.runs.standins.model import StandinModel
from document_deliverables.runs.tests._support import claim, make_runtime, submit


def _model(rt: Runtime) -> StandinModel:
    model = rt.ports.model
    assert isinstance(model, StandinModel)
    return model


def _doorway(rt: Runtime) -> StandinDoorway:
    doorway = rt.ports.doorway
    assert isinstance(doorway, StandinDoorway)
    return doorway


def test_a_fault_while_settling_a_call_never_makes_the_call_again(tmp_path: Path, monkeypatch: Any) -> None:
    rt = make_runtime(tmp_path)
    task_id = submit(rt, "scripted", {"label": "x"})
    run = steps.begin_attempt(rt, claim(rt, task_id, cursor="work"), "work")
    model = _model(rt)
    real = model.call

    def call_then_disk_full(key: str, request: dict[str, Any]) -> Any:
        reply = real(key, request)
        rt.store.inject_fault("disk_full")  # the settle's commit fails (risk 8)
        return reply

    monkeypatch.setattr(model, "call", call_then_disk_full)
    with pytest.raises(store.StoreFault):
        spend.ctx_model(rt, run, "work", {"q": 1})
    monkeypatch.setattr(model, "call", real)
    first = spend.ctx_model(rt, run, "work", {"q": 1})  # the runner's retry of the same pending Ctx call
    assert len(model.calls()) == 1
    runs = rt.store.conn.execute("SELECT spent, reserved, presumed FROM runs WHERE job_id = ?", (task_id,)).fetchone()
    assert tuple(runs) == (100_000, 0, 0)
    assert spend.ctx_model(rt, run, "work", {"q": 1}) == first  # settled now: a replay at no cost


def _stage_act(rt: Runtime, task_id: int, key: str, state: str, *, attempted: int = 0) -> int:
    now = rt.now()
    with rt.store.tx() as conn:
        cur = conn.execute(
            "INSERT INTO effects (job_id, generation, step, idem_key, act, verb, target, payload_json, state, "
            "attempted, staged_at, updated_at) VALUES (?, 1, 'send', ?, 'act', 'send_message', 'outbox', ?, ?, ?, ?, ?)",
            (task_id, key, json.dumps({"m": 1}), state, attempted, now, now),
        )
    return int(cur.lastrowid or 0)


def test_a_fault_after_a_send_with_no_lookup_records_the_send(tmp_path: Path, monkeypatch: Any) -> None:
    rt = make_runtime(tmp_path, receiver_lookup=False)
    task_id = submit(rt, "scripted", {"label": "x"})
    eid = _stage_act(rt, task_id, "k-1", "pending")
    doorway = _doorway(rt)
    real = doorway.perform

    def perform_then_busy(*args: Any) -> Any:
        receipt = real(*args)
        rt.store.inject_fault("busy")  # marking it sent fails
        return receipt

    monkeypatch.setattr(doorway, "perform", perform_then_busy)
    with pytest.raises(store.StoreFault):
        effects.send_outbox(rt, task_id)
    monkeypatch.setattr(doorway, "perform", real)
    effects.send_outbox(rt, task_id)
    state = rt.store.conn.execute("SELECT state FROM effects WHERE id = ?", (eid,)).fetchone()[0]
    assert (state, doorway.applied_count("k-1")) == ("confirmed", 1)


@pytest.mark.parametrize(
    ("states", "expected"),
    [
        (("confirmed",), "finished"),
        (("confirmed", "cancelled"), "finished"),
        (("pending",), "requeued"),
        (("sent",), "requeued"),
        (("unknown",), "help:effect_unknown"),
        (("failed",), "help:readback_mismatch"),
    ],
)
def test_finish_requeues_only_what_is_still_on_its_way(
    tmp_path: Path, monkeypatch: Any, states: tuple[str, ...], expected: str
) -> None:
    """The livelock: an unknown act used to requeue the task every tick, forever."""
    rt = make_runtime(tmp_path)
    task_id = submit(rt, "quick_answer", {"question": "q"})
    for i, state in enumerate(states):
        _stage_act(rt, task_id, f"k-{i}", state)
    opened: list[str] = []

    def fake_open_help(rt_: Runtime, conn: Any, task: int, *, stop_code: str, epoch: Any = None, **kw: Any) -> int:
        opened.append(stop_code)
        store.transition(conn, task, "waiting_help", "help_requested", now=rt_.now(), epoch=epoch)
        return 1

    monkeypatch.setattr(help, "open_help", fake_open_help)
    effects.finish(rt, claim(rt, task_id, cursor=""))
    got = events.types(rt.store.conn, task_id)[-1]
    outcome = f"help:{opened[0]}" if opened else got
    assert outcome == expected


@pytest.mark.parametrize(("start", "applied", "end"), [("unknown", True, "confirmed"), ("failed", False, "pending")])
def test_a_helpers_clearance_settles_an_uncertain_act(tmp_path: Path, start: str, applied: bool, end: str) -> None:
    rt = make_runtime(tmp_path)
    task_id = submit(rt, "scripted", {"label": "x"})
    eid = _stage_act(rt, task_id, "k-1", start, attempted=1)
    with rt.store.tx() as conn:
        effects.resolve_after_help(conn, eid, applied=applied, now=rt.now())
    row = rt.store.conn.execute("SELECT state, attempted FROM effects WHERE id = ?", (eid,)).fetchone()
    assert (row[0], row[1]) == (end, 1 if applied else 0)


def test_a_clearance_cannot_touch_a_settled_act(tmp_path: Path) -> None:
    rt = make_runtime(tmp_path)
    task_id = submit(rt, "scripted", {"label": "x"})
    eid = _stage_act(rt, task_id, "k-1", "confirmed")
    with pytest.raises(ValueError), rt.store.tx() as conn:
        effects.resolve_after_help(conn, eid, applied=False, now=rt.now())


def test_restaging_a_step_in_one_generation_cancels_the_unperformed_act(tmp_path: Path) -> None:
    """D11/D12: a re-run merged into the same generation commits the send step again with new inputs."""
    rt = make_runtime(tmp_path)
    task_id = submit(rt, "posting", {"entry": "e"})
    run = steps.begin_attempt(rt, claim(rt, task_id, cursor="post"), "post")
    run.effects.append({"key": "post_entry", "verb": "post_entry", "target": "board", "payload": {"entry": "a"}})
    for input_hash in ("hash-one", "hash-one", "hash-two"):
        run.input_hash = input_hash
        with rt.store.tx() as conn:
            effects.stage_step_effects(rt, conn, run, now=rt.now())
    rows = rt.store.conn.execute("SELECT state FROM effects WHERE act = 'act' ORDER BY id").fetchall()
    assert [r[0] for r in rows] == ["cancelled", "pending"]  # the identical re-stage added nothing
