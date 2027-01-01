"""Ctx.model_batch and the step's declared model: many model calls at once, each reserved, settled and replayed as
its own Ctx.model call; the port answers them together when it can; a batch whose price does not fit reserves none
of them; a request that names no model is given the step's ``model`` before it is hashed.

Each case runs the runner in a child process on a made-up kind in tmp_path. The model stand-in appends one JSON
line per call it is made to a file. Every value is invented; no model is called.
"""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path
from typing import Any

OPERATOR = Path(__file__).resolve().parents[3]

KIND = """\
kind = "asked"
version = 1
plugin = "plugin.py"
max_attempts = 2
retry_backoff_s = 0
[cost]
cap_micros = {cap}
[[step]]
id = "ask"
mode = "agent"
paid = true
check = true
timeout_s = 60
model = "model-of-the-step"
"""

PLUGIN = """\
from document_deliverables.runs.api import CheckVerdict, Done

def run_step(step_id, ctx):
    calls = [(f"q{n}", {"say": f"question {n}"}) for n in range(3)]
    got = [r.content.get("said", "window_elapsed") for r in ctx.model_batch(calls)]
    again = ctx.model("q1", {"say": "question 1"}).content["said"]
    named = ctx.model("q9", {"say": "own model", "model": "another-model"}).content["said"]
    return Done({"batch": got, "again": again, "named": named})

def check_step(step_id, ctx, result):
    return CheckVerdict(ok=True)
"""

RUN = """\
import json, sys, time
from pathlib import Path
from document_deliverables.runs.core import intake, spend, store
from document_deliverables.runs.core.registry import Registry
from document_deliverables.runs.core.runner import Runner
from document_deliverables.runs.core.runtime import Runtime
from document_deliverables.runs.ports.model import ModelReply, window_elapsed
from document_deliverables.runs.standins.clock import SystemClock
from document_deliverables.runs.standins.kit import standin_ports

tmp = Path(sys.argv[1])
plan = json.loads(sys.argv[2])
st = store.Store(tmp / "state.db")
log = tmp / "calls.jsonl"

def note(kind, pairs):
    with log.open("a") as fh:
        fh.write(json.dumps({"kind": kind, "requests": [q for _k, q in pairs]}) + "\\n")

def answer(request):
    return ModelReply({"said": request["say"] + " @ " + request["model"]}, 300, {})

class Port:
    def price(self, request):
        return 400
    def call(self, idem_key, request):
        note("one", [(idem_key, request)])
        return answer(request)

class ManyPort(Port):
    def call_many(self, pairs):
        note("many", pairs)
        out = plan.get("window_out") or []
        return [window_elapsed() if n in out else answer(q) for n, (_k, q) in enumerate(pairs)]

ports = standin_ports(tmp / "standins.db", clock=SystemClock())
ports.model = ManyPort() if plan.get("many") else Port()
registry = Registry([tmp / "kinds"])
intake.submit(st, registry, kind="asked", inputs={}, routine_id="r", reply_to="x", now=SystemClock().now())
runner = Runner(Runtime(st, registry, ports, tmp), slots=1)
runner.start()
end = time.monotonic() + 60
while time.monotonic() < end and str(store.task(st.conn, 1)["state"]) in ("queued", "running"):
    runner.tick()
    if runner.idle() and not runner.sessions and not runner.to_advance:
        break
    if runner.sessions:
        runner.wait_io(0.05)
runner.close()
row = st.conn.execute("SELECT result_json FROM step_results WHERE job_id = 1").fetchone()
print(json.dumps({
    "state": str(store.task(st.conn, 1)["state"]),
    "result": json.loads(row[0]) if row else None,
    "events": [r[0] for r in st.conn.execute("SELECT type FROM events WHERE job_id = 1 ORDER BY id")],
    "spent": spend.spend_of(st.conn, 1),
    "reserved": int(st.conn.execute("SELECT COALESCE(SUM(reserved), 0) FROM calls").fetchone()[0]),
}))
"""


def _run(tmp: Path, *, cap: int = 1_000_000, many: bool = True, window_out: list[int] | None = None) -> dict[str, Any]:
    (tmp / "kinds" / "asked").mkdir(parents=True)
    (tmp / "kinds" / "asked" / "kind.toml").write_text(KIND.format(cap=cap))
    (tmp / "kinds" / "asked" / "plugin.py").write_text(PLUGIN)
    done = subprocess.run(  # noqa: S603 - argv is the interpreter and a literal script; no shell
        [sys.executable, "-c", RUN, str(tmp), json.dumps({"many": many, "window_out": window_out or []})],
        cwd=OPERATOR,
        env={"PYTHONPATH": str(OPERATOR)},
        capture_output=True,
        text=True,
        check=False,
    )
    assert done.returncode == 0, done.stderr
    return dict(json.loads(done.stdout.strip().splitlines()[-1]))


def _calls(tmp: Path) -> list[dict[str, Any]]:
    log = tmp / "calls.jsonl"
    return [json.loads(line) for line in log.read_text().splitlines()] if log.exists() else []


def test_a_batch_is_answered_together_each_call_settled_and_replayed_as_its_own(tmp_path: Path) -> None:
    out = _run(tmp_path)
    assert out["state"] == "finished", out
    said = [f"question {n} @ model-of-the-step" for n in range(3)]
    assert out["result"] == {"batch": said, "again": said[1], "named": "own model @ another-model"}
    calls = _calls(tmp_path)
    assert [c["kind"] for c in calls] == ["many", "one"], "the batch once; its key asked again replays free"
    assert [q["model"] for q in calls[0]["requests"]] == ["model-of-the-step"] * 3, "the step's declared model"
    assert out["spent"] == 4 * 300 and out["reserved"] == 0, "each call settled at what it cost, none left reserved"


def test_a_port_with_no_batch_is_called_once_per_call(tmp_path: Path) -> None:
    out = _run(tmp_path, many=False)
    assert out["state"] == "finished", out
    assert [c["kind"] for c in _calls(tmp_path)] == ["one"] * 4


def test_a_batch_whose_price_does_not_fit_reserves_and_calls_none_of_it(tmp_path: Path) -> None:
    # Three calls at 400 each: 1,200 does not fit under a cap of 1,000, although one or two would.
    out = _run(tmp_path, cap=1_000)
    assert out["state"] != "finished", out
    assert "cost_limit_reached" in out["events"], out
    assert _calls(tmp_path) == [], "no call of the batch was made"
    assert out["reserved"] == 0 and out["spent"] == 0, out


def test_a_call_the_batch_did_not_answer_in_its_window_is_kept_nowhere_and_asked_directly_by_the_step(
    tmp_path: Path,
) -> None:
    """The port answers ``window_elapsed`` for q1 (a stand-in can, for a $0 rehearsal of the fallback): nothing is
    settled for it, its reservation is given back, and the step's own later call with that key is a direct call."""
    out = _run(tmp_path, window_out=[1])
    assert out["state"] == "finished", out
    said = [f"question {n} @ model-of-the-step" for n in range(3)]
    assert out["result"] == {"batch": [said[0], "window_elapsed", said[2]], "again": said[1],
                             "named": "own model @ another-model"}  # fmt: skip
    calls = _calls(tmp_path)
    assert [c["kind"] for c in calls] == ["many", "one", "one"], "q1 asked directly, not replayed"
    assert calls[1]["requests"][0]["say"] == "question 1"
    assert out["spent"] == 4 * 300 and out["reserved"] == 0, "the elapsed call cost nothing and holds nothing"
