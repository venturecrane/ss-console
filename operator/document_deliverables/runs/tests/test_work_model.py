"""Every paid step runs on a named model: a work run that names none runs on its step's (kind.toml ``model``), a
run that names its own keeps it, and a kind whose paid step names no model is refused when it is loaded.

Until 2026-12-13 a work run that named no model went to the agent program's own default, whatever its step
declared: the step's ``model`` reached direct calls only (spend.with_model). The runner runs in a child process
on a made-up kind in tmp_path; the worker stand-in records the model each run was handed. Every value is
invented; no model is called.
"""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

import pytest

from document_deliverables.runs.core import declaration

OPERATOR = Path(__file__).resolve().parents[3]

KIND = """\
kind = "named_work"
version = 1
plugin = "plugin.py"
max_attempts = 1
retry_backoff_s = 0
[cost]
cap_micros = 1000000
[[step]]
id = "work"
mode = "agent"
paid = true
model = "model-of-the-step"
check = true
timeout_s = 60
"""

PLUGIN = """\
from document_deliverables.runs.api import CheckVerdict, Done

def run_step(step_id, ctx):
    ctx.work("plain", "do the task", reads=[], timeout_s=30)
    ctx.work("own", "do the task on another model", reads=[], timeout_s=30, model="a-model-of-its-own")
    return Done({})

def check_step(step_id, ctx, result):
    return CheckVerdict(ok=True)
"""

RUN = """\
import json, sys, time
from pathlib import Path
from document_deliverables.runs.core import intake, store
from document_deliverables.runs.core.registry import Registry
from document_deliverables.runs.core.runner import Runner
from document_deliverables.runs.core.runtime import Runtime
from document_deliverables.runs.ports.worker import WorkerReply
from document_deliverables.runs.standins.clock import SystemClock
from document_deliverables.runs.standins.kit import standin_ports
from document_deliverables.runs.standins.worker import StandinWorker

tmp = Path(sys.argv[1])

def job(task):
    with (tmp / "models.txt").open("a") as fh:
        fh.write(json.dumps(task.get("model")) + "\\n")
    (Path(task["out_dir"]) / "answer.txt").write_text("done")
    return WorkerReply(ok=True, usage_micros=250)

ports = standin_ports(tmp / "standins.db", clock=SystemClock())
ports.worker = StandinWorker(job)
st = store.Store(tmp / "state.db")
registry = Registry([tmp / "kinds"])
intake.submit(st, registry, kind="named_work", inputs={}, routine_id="r", reply_to="x", now=SystemClock().now())
runner = Runner(Runtime(st, registry, ports, tmp), slots=1)
runner.start()
end = time.monotonic() + 60
while time.monotonic() < end and str(store.task(st.conn, 1)["state"]) in ("queued", "running"):
    runner.tick()
    if runner.sessions:
        runner.wait_io(0.05)
runner.close()
print(json.dumps({"state": str(store.task(st.conn, 1)["state"])}))
"""


def test_a_work_run_that_names_no_model_runs_on_its_steps_and_a_named_one_keeps_its_own(tmp_path: Path) -> None:
    (tmp_path / "kinds" / "named_work").mkdir(parents=True)
    (tmp_path / "kinds" / "named_work" / "kind.toml").write_text(KIND)
    (tmp_path / "kinds" / "named_work" / "plugin.py").write_text(PLUGIN)
    done = subprocess.run(  # noqa: S603 - argv is the interpreter and a literal script; no shell
        [sys.executable, "-c", RUN, str(tmp_path)],
        cwd=OPERATOR,
        env={"PYTHONPATH": str(OPERATOR)},
        capture_output=True,
        text=True,
        check=False,
    )
    out = json.loads(done.stdout.strip().splitlines()[-1])
    assert out == {"state": "finished"}, done.stderr
    models = [json.loads(line) for line in (tmp_path / "models.txt").read_text().splitlines()]
    assert models == ["model-of-the-step", "a-model-of-its-own"]


def _raw(**step: object) -> dict[str, object]:
    return {
        "kind": "k",
        "version": 1,
        "cost": {"cap_micros": 1},
        "step": [{"id": "s", "mode": "agent", "check": True, **step}],
    }


@pytest.mark.parametrize("model", [None, "", "   "])
def test_a_paid_step_that_names_no_model_is_refused(model: str | None) -> None:
    step: dict[str, object] = {"paid": True} if model is None else {"paid": True, "model": model}
    with pytest.raises(declaration.DeclarationError) as refused:
        declaration.parse(_raw(**step))
    assert refused.value.code == "paid_step_without_model"


def test_an_unpaid_step_needs_no_model_and_a_named_paid_step_loads() -> None:
    assert declaration.parse(_raw()).step("s").model is None
    assert declaration.parse(_raw(paid=True, model="some-model")).step("s").model == "some-model"
