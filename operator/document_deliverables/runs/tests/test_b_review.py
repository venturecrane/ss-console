"""One test per fix from the bug review of waits, signals and help (B1 to B7, B9, B10).

Each drives the real runner on its own tmp_path and fails without its fix.
"""

from __future__ import annotations

import sqlite3
from pathlib import Path
from typing import Any

from document_deliverables.runs.core import events, help, signals, steps, store
from document_deliverables.runs.core.runner import Runner
from document_deliverables.runs.core.runtime import Next, Runtime, StepRun
from document_deliverables.runs.ports.errors import ReceiverError
from document_deliverables.runs.standins.clock import ManualClock
from document_deliverables.runs.standins.doorway import StandinDoorway
from document_deliverables.runs.standins.level import FixedLevel
from document_deliverables.runs.standins.library import StandinLibrary
from document_deliverables.runs.tests._support import claim, make_runtime, submit


def _runner(rt: Runtime) -> Runner:
    runner = Runner(rt)
    runner.start()
    return runner


def _until(runner: Runner, rt: Runtime, task_id: int, *states: str, ticks: int = 300) -> str:
    for _ in range(ticks):
        runner.tick()
        state = str(store.task(rt.store.conn, task_id)["state"])
        if state in states:
            return state
        runner.wait_io(0.02)
    return str(store.task(rt.store.conn, task_id)["state"])


def _settle(runner: Runner, ticks: int = 20) -> None:
    for _ in range(ticks):
        runner.tick()
        runner.wait_io(0.02)


def _signal(rt: Runtime, task_id: int, key: str, payload: dict[str, Any]) -> None:
    signals.receive(rt.store, task_id=task_id, idem_key=key, payload=payload, now=rt.now())


def _open_help(rt: Runtime, task_id: int) -> sqlite3.Row:
    row = help.newest_open(rt.store.conn, task_id)
    assert row is not None
    return row


def _clock(rt: Runtime) -> ManualClock:
    clock = rt.ports.clock
    assert isinstance(clock, ManualClock)
    return clock


def _doorway(rt: Runtime) -> StandinDoorway:
    doorway = rt.ports.doorway
    assert isinstance(doorway, StandinDoorway)
    return doorway


def test_b1_a_redelivered_clearance_for_round_one_does_not_clear_round_two(tmp_path: Path) -> None:
    rt = make_runtime(tmp_path)
    task_id = submit(rt, "scripted", {"label": "n", "block_times": 2}, reply_to="r")
    runner = _runner(rt)
    try:
        assert _until(runner, rt, task_id, "waiting_help") == "waiting_help"
        first = int(_open_help(rt, task_id)["id"])
        _signal(rt, task_id, "msg-1", {"type": "help_clear", "clearance": "fixed", "help": first})
        runner.tick()
        assert _until(runner, rt, task_id, "waiting_help") == "waiting_help"
        second = int(_open_help(rt, task_id)["id"])
        assert second != first
        _signal(rt, task_id, "msg-1-again", {"type": "help_clear", "clearance": "fixed", "help": first})
        _settle(runner)
        assert int(_open_help(rt, task_id)["id"]) == second  # round two is still open
        assert events.types(rt.store.conn, task_id)[-1] == "signal_ignored"
    finally:
        runner.close()


def test_b2_help_with_no_step_stays_clearable_past_the_time_limit(tmp_path: Path) -> None:
    rt = make_runtime(tmp_path)
    toml = rt.state_dir / "kinds" / "quick_answer" / "kind.toml"
    saved = toml.read_text()
    task_id = submit(rt, "quick_answer", {"question": "q"}, reply_to="r")
    toml.unlink()
    rt.registry.scan()
    runner = _runner(rt)
    try:
        assert _until(runner, rt, task_id, "waiting_help") == "waiting_help"
        _clock(rt).advance(86_401)
        _settle(runner, 3)
        row = _open_help(rt, task_id)
        assert (row["step"], row["mode"]) == (None, "clear")
        toml.write_text(saved)
        rt.registry.scan()
        _signal(rt, task_id, "c1", {"type": "help_clear", "clearance": "kind restored", "help": int(row["id"])})
        assert _until(runner, rt, task_id, "finished", "could_not") == "finished"
    finally:
        runner.close()


def test_a_step_in_can_be_cleared_and_the_task_carries_on(tmp_path: Path) -> None:
    rt = make_runtime(tmp_path)
    task_id = submit(rt, "scripted", {"label": "n", "block_times": 3}, reply_to="r")
    runner = _runner(rt)
    try:
        for n in range(3):
            assert _until(runner, rt, task_id, "waiting_help") == "waiting_help"
            row = _open_help(rt, task_id)
            assert row["mode"] == ("step_in" if n == 2 else "clear")
            _signal(rt, task_id, f"c{n}", {"type": "help_clear", "clearance": "fixed", "help": int(row["id"])})
            runner.tick()
        assert _until(runner, rt, task_id, "finished", "could_not") == "finished"
    finally:
        runner.close()


def test_b3_a_step_in_over_an_unknown_act_must_say_whether_it_happened(tmp_path: Path) -> None:
    rt = make_runtime(tmp_path, receiver_lookup=False, receiver_fault="applied_then_raised")
    task_id = submit(rt, "scripted", {"label": "n"}, reply_to="r")
    runner = _runner(rt)
    try:
        assert _until(runner, rt, task_id, "waiting_help") == "waiting_help"
        _clock(rt).advance(86_401)
        _settle(runner, 3)
        row = _open_help(rt, task_id)
        assert (row["stop_code"], row["mode"]) == ("effect_unknown", "step_in")
        _signal(rt, task_id, "s1", {"type": "help_step_in", "result": {}, "help": int(row["id"])})
        _settle(runner, 5)
        assert store.task(rt.store.conn, task_id)["state"] == "waiting_help"  # no word on the act: refused
        _signal(rt, task_id, "s2", {"type": "help_step_in", "result": {}, "help": int(row["id"]), "applied": False})
        assert _until(runner, rt, task_id, "finished") == "finished"
        sent = rt.store.conn.execute("SELECT idem_key FROM effects WHERE verb = 'send_message'").fetchone()[0]
        assert _doorway(rt).applied_count(sent) == 2  # performed again, under the same idem key
    finally:
        runner.close()


def test_b4_a_step_in_hands_back_the_acts_its_step_declares(tmp_path: Path) -> None:
    rt = make_runtime(tmp_path)
    task_id = submit(rt, "posting", {"entry": "notice"}, reply_to="r")
    runner = _runner(rt)
    try:
        held = claim(rt, task_id, cursor="post")
        with rt.store.tx() as conn:
            help.open_help(
                rt, conn, task_id, step="post", stop_code="kind_defect", tried="", now=rt.now(), epoch=held.epoch
            )
        _clock(rt).advance(86_401)
        _settle(runner, 3)
        help_id = int(_open_help(rt, task_id)["id"])
        _signal(rt, task_id, "s1", {"type": "help_step_in", "result": {"posted": True}, "help": help_id})
        _settle(runner, 3)
        assert store.task(rt.store.conn, task_id)["state"] == "waiting_help"  # the declared act is missing
        acts = {"post_entry": {"target": "board", "payload": {"entry": "notice"}}}
        _signal(
            rt, task_id, "s2", {"type": "help_step_in", "result": {"posted": True}, "help": help_id, "effects": acts}
        )
        assert _until(runner, rt, task_id, "finished") == "finished"
        assert [a["verb"] for a in _doorway(rt).applied()] == ["post_entry"]
    finally:
        runner.close()


def test_b5_an_attempted_act_is_settled_at_a_stop_and_never_sent_again(tmp_path: Path, monkeypatch: Any) -> None:
    rt = make_runtime(tmp_path)
    task_id = submit(rt, "posting", {"entry": "notice"}, reply_to="r")
    performed: list[str] = []

    def perform(self: StandinDoorway, idem_key: str, verb: str, target: str, payload: dict[str, Any]) -> dict[str, Any]:
        performed.append(idem_key)
        if len(performed) == 1:
            _signal(rt, task_id, "stop-1", {"type": "stop"})
        raise ReceiverError("down, nothing applied")

    monkeypatch.setattr(StandinDoorway, "perform", perform)
    runner = _runner(rt)
    try:
        assert _until(runner, rt, task_id, "stopped") == "stopped"
        _settle(runner)
        state = rt.store.conn.execute("SELECT state FROM effects WHERE verb = 'post_entry'").fetchone()[0]
        assert (len(performed), state) == (1, "cancelled")
    finally:
        runner.close()


def test_b6_a_stop_during_help_drops_a_held_rerun(tmp_path: Path) -> None:
    rt = make_runtime(tmp_path)
    task_id = submit(rt, "scripted", {"label": "n", "block_times": 1}, reply_to="r")
    runner = _runner(rt)
    try:
        assert _until(runner, rt, task_id, "waiting_help") == "waiting_help"
        _signal(rt, task_id, "r1", {"type": "rerun", "inputs": {"note": "again"}})
        _signal(rt, task_id, "x1", {"type": "stop"})
        _settle(runner)
        row = store.task(rt.store.conn, task_id)
        assert (row["state"], row["generation"], row["pending_rerun_json"]) == ("stopped", 1, None)
    finally:
        runner.close()


def test_b7_an_approval_after_the_level_was_lowered_to_surfaces_is_a_refusal(tmp_path: Path) -> None:
    rt = make_runtime(tmp_path, level="prepares")
    task_id = submit(rt, "posting", {"entry": "notice"}, reply_to="r")
    runner = _runner(rt)
    try:
        assert _until(runner, rt, task_id, "waiting_approval") == "waiting_approval"
        wait = rt.store.conn.execute("SELECT id FROM waits WHERE wait_kind = 'approval'").fetchone()[0]
        rt.ports.level = FixedLevel("surfaces")
        _signal(rt, task_id, "a1", {"type": "approval", "approved": True, "wait": int(wait)})
        _settle(runner)
        row = store.task(rt.store.conn, task_id)
        assert (row["state"], row["reason_code"]) == ("could_not", "not_approved")
        assert _doorway(rt).applied() == []
    finally:
        runner.close()


def test_b9_a_runner_defect_asks_a_person_and_the_task_runs_again_once_cleared(
    tmp_path: Path, monkeypatch: Any
) -> None:
    rt = make_runtime(tmp_path)
    task_id = submit(rt, "quick_answer", {"question": "q"}, reply_to="r")
    real = steps.on_done
    failures: list[int] = []

    def on_done(rt_: Runtime, run: StepRun, *args: Any) -> Next:
        if not failures:
            failures.append(run.task_id)
            raise sqlite3.IntegrityError("a constraint the runner broke")
        return real(rt_, run, *args)

    monkeypatch.setattr(steps, "on_done", on_done)
    runner = _runner(rt)
    try:
        assert _until(runner, rt, task_id, "waiting_help") == "waiting_help"
        row = _open_help(rt, task_id)
        assert row["stop_code"] == "runner_defect" and task_id not in rt.set_aside
        _signal(rt, task_id, "c1", {"type": "help_clear", "clearance": "fixed", "help": int(row["id"])})
        assert _until(runner, rt, task_id, "finished") == "finished"
    finally:
        runner.close()


def test_b10_clearing_presumed_spend_at_the_cap_writes_it_off(tmp_path: Path) -> None:
    rt = make_runtime(tmp_path)
    library = rt.ports.library
    assert isinstance(library, StandinLibrary)
    library.seed("report", ("example-1",))
    task_id = submit(rt, "paper", {"topic": "q", "length": "full"}, reply_to="r", cost_cap_micros=250_000)
    with rt.store.tx() as conn:  # what store.recover writes after a kill during a paid call
        conn.execute("UPDATE runs SET presumed = 100000 WHERE job_id = ?", (task_id,))
    runner = _runner(rt)
    try:
        assert _until(runner, rt, task_id, "waiting_help") == "waiting_help"
        row = _open_help(rt, task_id)
        assert row["stop_code"] == "presumed_spend_at_cap"
        _signal(rt, task_id, "c1", {"type": "help_clear", "clearance": "ours", "help": int(row["id"])})
        assert _until(runner, rt, task_id, "finished", "waiting_help", "waiting_client") == "finished"
        assert rt.store.conn.execute("SELECT COUNT(*) FROM help_requests").fetchone()[0] == 1
    finally:
        runner.close()
