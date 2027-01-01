"""A model call that came back an error is asked anew once help is cleared at its step, and only that call.

The model port keeps a refused request (an HTTP 400, say) as an ordinary reply, ``{"error": ...}``, at $0. Before
2026-12-29 a clearance left it its key's answer, so the step was refused again, free, whatever had been put right
since, and a round of help was used up. The real runner on made-up kinds, a model port that refuses the keys it is
told to, every value invented; no model is called.
"""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest

from document_deliverables.runs.core import intake, signals, spend, store
from document_deliverables.runs.core.registry import Registry
from document_deliverables.runs.core.runner import Runner
from document_deliverables.runs.core.runtime import Runtime
from document_deliverables.runs.ports.model import ModelReply
from document_deliverables.runs.standins.clock import SystemClock
from document_deliverables.runs.standins.kit import standin_ports

KIND = """\
kind = "asked"
version = 1
plugin = "plugin.py"
max_attempts = 2
retry_backoff_s = 0
[cost]
cap_micros = 1000000
[stops.work_failed]
text = "a call failed"
"""
STEP = """\
[[step]]
id = "{0}"
mode = "agent"
paid = true
check = true
timeout_s = 60
model = "standin-model"
"""
HEAD = """\
from document_deliverables.runs.api import CheckVerdict, Done, NeedHelp, Retry

def check_step(step_id, ctx, result):
    return CheckVerdict(ok=True)

def ask(ctx, key):
    return ctx.model(key, {"say": key.split(":again")[0]}).content

def run_step(step_id, ctx):
"""
#: Read as the chronology's read step does: each batch asked, a failed one once more under its own key.
READS = (
    HEAD
    + """\
    if step_id == "sort":
        return Done(ask(ctx, "sort:0"))
    for n in range(3):
        if "error" in ask(ctx, f"records:{n}") and "error" in ask(ctx, f"records:{n}:again"):
            return NeedHelp("work_failed", tried=f"read batch {n + 1}")
    return Done({"read": 3})
"""
)
#: Another step: its calls asked as one batch first, then read one by one.
BATCHED = (
    HEAD
    + """\
    keys = [f"facts:{n}" for n in range(3)]
    ctx.model_batch([(k, {"say": k}) for k in keys])
    if any("error" in ask(ctx, k) for k in keys):
        return NeedHelp("work_failed", tried="facts")
    return Done({"read": 3})
"""
)
#: A step that only tries again: it ends with its attempts used up, the runner's own stop.
RETRIES = (
    HEAD
    + """\
    return Retry() if "error" in ask(ctx, "label") else Done({"ok": True})
"""
)


class Port:
    """Refuses each key ``refuses`` names; every other call is answered, and paid."""

    def __init__(self, cost_of_error: int = 0) -> None:
        self.refuses: Callable[[str], bool] = lambda _key: False
        self.cost_of_error = cost_of_error
        self.asked: list[str] = []
        self.idem: list[str] = []

    def price(self, _request: dict[str, Any]) -> int:
        return 400

    def call(self, idem_key: str, request: dict[str, Any]) -> ModelReply:
        key = ":".join(idem_key.split(":")[3:-1])
        self.asked.append(key)
        self.idem.append(idem_key)
        if self.refuses(key):
            return ModelReply({"error": "APIStatusError"}, self.cost_of_error, {})
        return ModelReply({"said": request["say"]}, 300, {})

    def call_many(self, pairs: list[tuple[str, dict[str, Any]]]) -> list[ModelReply]:
        return [self.call(k, q) for k, q in pairs]


class Task:
    def __init__(self, tmp: Path, plugin: str, steps: tuple[str, ...], port: Port) -> None:
        folder = tmp / "kinds" / "asked"
        folder.mkdir(parents=True)
        (folder / "kind.toml").write_text(KIND + "".join(STEP.format(s) for s in steps))
        (folder / "plugin.py").write_text(plugin)
        self.port, self.st = port, store.Store(tmp / "state.db")
        ports = standin_ports(tmp / "standins.db", clock=SystemClock())
        ports.model = port
        self.rt = Runtime(self.st, Registry([tmp / "kinds"]), ports, tmp)
        intake.submit(self.st, self.rt.registry, kind="asked", inputs={}, routine_id="r", reply_to=None,
                      now=SystemClock().now())  # fmt: skip

    def run(self) -> tuple[str, list[str]]:
        """A sitting of its own runner: (the state it ended in, the calls that reached the model)."""
        before = len(self.port.asked)
        runner = Runner(self.rt, slots=1)
        runner.start()
        for _ in range(600):
            runner.tick()
            if str(store.task(self.st.conn, 1)["state"]) not in ("queued", "running"):
                break
            if runner.sessions:
                runner.wait_io(0.05)
        runner.close()
        return str(store.task(self.st.conn, 1)["state"]), self.port.asked[before:]

    def clear(self) -> None:
        (help_id, mode) = self.st.conn.execute(
            "SELECT id, mode FROM help_requests WHERE state = 'open' ORDER BY id DESC"
        ).fetchone()
        assert mode == "clear"
        payload = {"type": "help_clear", "clearance": "go on", "help": int(help_id)}
        signals.receive(self.st, task_id=1, idem_key=f"c-{help_id}", payload=payload, now=SystemClock().now())


def _refused_at_batch_two(tmp_path: Path) -> Task:
    task = Task(tmp_path, READS, ("sort", "read"), Port())
    task.port.refuses = lambda key: key.startswith("records:1")
    assert task.run() == ("waiting_help", ["sort:0", "records:0", "records:1", "records:1:again"])
    return task


def test_a_refused_call_is_asked_anew_after_a_clearance_and_nothing_else_is(tmp_path: Path) -> None:
    task = _refused_at_batch_two(tmp_path)
    task.port.refuses = lambda _key: False
    task.clear()
    assert task.run() == ("finished", ["records:1", "records:2"])
    assert spend.spend_of(task.st.conn, 1) == 4 * 300  # sort and three batches, each paid once


def test_a_call_refused_again_stops_the_task_again_and_the_next_clearance_asks_it_again(tmp_path: Path) -> None:
    """Two rounds: a task already resumed once carries on too."""
    task = _refused_at_batch_two(tmp_path)
    task.clear()
    assert task.run() == ("waiting_help", ["records:1", "records:1:again"])
    task.port.refuses = lambda _key: False
    task.clear()
    assert task.run() == ("finished", ["records:1", "records:2"])
    assert len(set(task.port.idem)) == len(task.port.idem)  # each try its own idem key


def test_a_task_stopped_twice_before_this_existed_carries_on(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    task = _refused_at_batch_two(tmp_path)
    with monkeypatch.context() as old:
        old.setattr(spend, "set_aside_failed_calls", lambda *_a: 0)  # the first resume, on the old code
        task.clear()
        assert task.run() == ("waiting_help", [])  # the refusal replayed, and a round used up
    task.port.refuses = lambda _key: False
    task.clear()
    assert task.run() == ("finished", ["records:1", "records:2"])


@pytest.mark.parametrize("cost", [0, 50])
def test_an_item_of_a_batch_is_asked_anew_alone_and_what_it_cost_stays_counted(tmp_path: Path, cost: int) -> None:
    task = Task(tmp_path, BATCHED, ("facts",), Port(cost))
    task.port.refuses = lambda key: key == "facts:1"
    assert task.run() == ("waiting_help", ["facts:0", "facts:1", "facts:2"])
    task.port.refuses = lambda _key: False
    task.clear()
    assert task.run() == ("finished", ["facts:1"])
    assert spend.spend_of(task.st.conn, 1) == 3 * 300 + cost
    assert len(set(task.port.idem)) == 4  # a new idem key: the batch it went in is not read for it again


def test_a_step_out_of_attempts_asks_its_refused_call_anew(tmp_path: Path) -> None:
    task = Task(tmp_path, RETRIES, ("labels",), Port())
    task.port.refuses = lambda _key: True
    assert task.run() == ("waiting_help", ["label"])
    task.port.refuses = lambda _key: False
    task.clear()
    assert task.run() == ("finished", ["label"])


#: A step over two items that needs an answer it can use for each, asked twice, as the chronology's page repair does.
NEEDS_USABLE = (
    HEAD
    + """\
    for item in ("a", "a.b", "b", "c"):
        for key in (f"repair:{item}", f"repair:{item}:again"):
            if ask(ctx, key).get("said") not in (None, "unusable"):
                break
        else:
            return NeedHelp("work_failed", tried=f"{item}: no usable answer, twice", stopped_on=f"repair:{item}")
    return Done({"read": 3})
"""
)


class Garbled(Port):
    """A model port whose answers to item b cannot be used until ``mended``."""

    mended = False

    def call(self, idem_key: str, request: dict[str, Any]) -> ModelReply:
        reply = super().call(idem_key, request)
        bad = self.asked[-1].startswith("repair:b") and not self.mended
        return ModelReply({"said": "unusable"}, 300, {}) if bad else reply


def test_an_answer_the_step_could_not_use_is_asked_anew_after_a_clearance_and_no_other_answer_is(
    tmp_path: Path,
) -> None:
    """FALSIFIER: both answers replay, so the step stops on them after every clearance, for good; or the newest answer
    is asked anew instead, here item a's good one, and item b never is."""
    port = Garbled()
    task = Task(tmp_path, NEEDS_USABLE, ("check",), port)
    port.refuses = lambda key: key == "repair:a"  # a's first asking is refused; its second is answered
    good = ["repair:a", "repair:a:again", "repair:a.b"]
    assert task.run() == ("waiting_help", [*good, "repair:b", "repair:b:again"])
    port.refuses = lambda _key: False
    task.clear()
    assert task.run() == ("waiting_help", ["repair:a", "repair:b", "repair:b:again"])
    port.mended = True
    task.clear()
    assert task.run() == ("finished", ["repair:b", "repair:c"])


def test_every_part_under_the_key_a_step_stopped_on_is_asked_anew(tmp_path: Path) -> None:
    parts = (
        HEAD
        + """\
    said = [ask(ctx, f"prose:{n}")["said"] for n in ("v1.1", "v1.2", "v10.1")]
    if said[0] == "unusable":
        return NeedHelp("work_failed", tried="no part holds an entry", stopped_on="prose:v1")
    return Done({"read": 3})
"""
    )

    class First(Garbled):
        def call(self, idem_key: str, request: dict[str, Any]) -> ModelReply:
            reply = super().call(idem_key, request)
            bad = self.asked[-1] == "prose:v1.1" and not self.mended
            return ModelReply({"said": "unusable"}, 300, {}) if bad else reply

    port = First()
    task = Task(tmp_path, parts, ("write",), port)
    assert task.run()[0] == "waiting_help"
    port.mended = True
    task.clear()
    assert task.run() == ("finished", ["prose:v1.1", "prose:v1.2"])
