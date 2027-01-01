"""A step of many work runs (batches): each run reserves its own ceiling, a run that never got to work is
run again, and a kill or a pause between runs loses no settled run and counts no attempt.

Each case runs the runner in a child process on a made-up kind in tmp_path. The worker stand-in appends
one JSON line per run to a file, so a run in either process is seen, and leaves one file per batch.
"""

from __future__ import annotations

import json
import sqlite3
import subprocess
import sys
from pathlib import Path
from typing import Any

from document_deliverables.runs.core import crashpoint

OPERATOR = Path(__file__).resolve().parents[3]

KIND = """\
kind = "batched"
version = 1
plugin = "plugin.py"
max_attempts = {attempts}
retry_backoff_s = 0
[cost]
cap_micros = {cap}
[[step]]
id = "work"
mode = "agent"
paid = true
model = "standin-model"
check = true
timeout_s = 60
"""

# Three batches; between them the step asks whether to pause. A batch that came back without doing its
# work fails the attempt (Retry), so the next attempt asks the same key again.
PLUGIN = """\
from document_deliverables.runs.api import CheckVerdict, Done, Retry

CEILING = {ceiling}

def run_step(step_id, ctx):
    made = []
    for n in range(3):
        if n and ctx.should_pause():
            return Retry()
        kw = {{"max_cost_micros": CEILING}} if CEILING else {{}}
        reply = ctx.work(f"batch-{{n}}", f"do batch {{n}}", reads=[], timeout_s=30, **kw)
        if not reply["ok"]:
            return Retry()
        made += [f["name"] for f in reply["files"]]
    return Done({{"made": made}})

def check_step(step_id, ctx, result):
    return CheckVerdict(ok=True)
"""

RUN = """\
import json, sys, time
from pathlib import Path
from document_deliverables.runs.core import drain, intake, spend, store, work
from document_deliverables.runs.core.registry import Registry
from document_deliverables.runs.core.runner import Runner
from document_deliverables.runs.core.runtime import Runtime
from document_deliverables.runs.ports.worker import WorkerReply
from document_deliverables.runs.standins.clock import SystemClock
from document_deliverables.runs.standins.kit import standin_ports
from document_deliverables.runs.standins.worker import StandinWorker

tmp = Path(sys.argv[1])
plan = json.loads(sys.argv[2])
st = store.Store(tmp / "state.db")

def job(task):
    log = tmp / "runs.jsonl"
    n = len(log.read_text().splitlines()) if log.exists() else 0
    batch = task["brief"].split()[-1]
    with log.open("a") as fh:
        fh.write(json.dumps({"batch": batch, "budget": task["limits"]["max_cost_micros"]}) + "\\n")
    if str(n) in plan.get("drain_at", {}):
        drain.request(store.Store(tmp / "state.db"), now=SystemClock().now())
    code = plan.get("fail", {}).get(str(n))
    if code:
        return WorkerReply(ok=False, usage_micros=plan.get("fail_cost", 0), error_code=code)
    (Path(task["out_dir"]) / f"b{batch}.txt").write_text(batch)
    return WorkerReply(ok=True, usage_micros=250)

ports = standin_ports(tmp / "standins.db", clock=SystemClock())
ports.worker = StandinWorker(job)
registry = Registry([tmp / "kinds"])
if not st.conn.execute("SELECT 1 FROM jobs").fetchone():
    if plan.get("allowance") is not None:
        spend.set_allowance(st, plan["allowance"])
    if plan.get("proceed"):
        spend.set_proceed(st, True)
    intake.submit(st, registry, kind="batched", inputs={}, routine_id="r", reply_to="x", now=SystemClock().now())
runner = Runner(Runtime(st, registry, ports, tmp), slots=1)
runner.start()
end = time.monotonic() + 60
while time.monotonic() < end and str(store.task(st.conn, 1)["state"]) in ("queued", "running"):
    runner.tick()
    if (drain.is_draining(st) or runner.idle()) and not runner.sessions and not runner.to_advance:
        break
    if runner.sessions:
        runner.wait_io(0.05)
runner.close()
row = st.conn.execute("SELECT result_json FROM step_results WHERE job_id = 1").fetchone()
reasons = [r[0] for r in st.conn.execute("SELECT type FROM events WHERE job_id = 1 ORDER BY id")]
print(json.dumps({
    "state": str(store.task(st.conn, 1)["state"]),
    "attempt": int(store.task(st.conn, 1)["attempt"]),
    "result": json.loads(row[0]) if row else None,
    "events": reasons,
    "spent": spend.spend_of(st.conn, 1),
    "deferral": work.deferral(st.conn, 1),
}))
"""


def _kind(tmp: Path, *, ceiling: int, cap: int = 1_000_000, attempts: int = 3) -> None:
    (tmp / "kinds" / "batched").mkdir(parents=True)
    (tmp / "kinds" / "batched" / "kind.toml").write_text(KIND.format(attempts=attempts, cap=cap))
    (tmp / "kinds" / "batched" / "plugin.py").write_text(PLUGIN.format(ceiling=ceiling))


def _run(tmp: Path, plan: dict[str, Any] | None = None, fault: str = "") -> dict[str, Any]:
    env = {"PYTHONPATH": str(OPERATOR), crashpoint.ENV: fault}
    done = subprocess.run(  # noqa: S603 - argv is the interpreter and a literal script; no shell
        [sys.executable, "-c", RUN, str(tmp), json.dumps(plan or {})],
        cwd=OPERATOR,
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )
    if fault:
        assert done.returncode == crashpoint.KILL_CODE, done.stderr
        return {}
    assert done.returncode == 0, done.stderr
    return dict(json.loads(done.stdout.strip().splitlines()[-1]))


def _runs(tmp: Path) -> list[dict[str, Any]]:
    return [json.loads(line) for line in (tmp / "runs.jsonl").read_text().splitlines()]


def test_each_batch_reserves_its_own_ceiling_and_its_agent_is_given_that_budget(tmp_path: Path) -> None:
    # The allowance holds less than the task's cap: a run reserving the task's whole room would stop at it.
    _kind(tmp_path, ceiling=100_000)
    out = _run(tmp_path, {"allowance": 500_000})
    assert out["state"] == "finished", out
    assert out["result"] == {"made": ["b0.txt", "b1.txt", "b2.txt"]}
    assert [r["budget"] for r in _runs(tmp_path)] == [100_000, 100_000, 100_000]
    assert out["spent"] == 750


def test_without_a_ceiling_a_run_reserves_the_tasks_whole_room_as_before(tmp_path: Path) -> None:
    _kind(tmp_path, ceiling=0)
    out = _run(tmp_path)
    assert out["state"] == "finished", out
    assert [r["budget"] for r in _runs(tmp_path)] == [1_000_000, 1_000_000 - 250, 1_000_000 - 500]


def test_a_ceiling_over_the_tasks_room_stops_at_the_cap_and_runs_nothing(tmp_path: Path) -> None:
    _kind(tmp_path, ceiling=2_000_000)
    out = _run(tmp_path)
    assert "cost_limit_reached" in out["events"], out
    assert not (tmp_path / "runs.jsonl").exists()


def test_a_run_at_its_usage_limit_is_paid_for_waits_and_then_runs_again(tmp_path: Path) -> None:
    # The second run (batch 1) finds every account at its limit: the task goes back to the queue, not as an
    # attempt, and waits. When the wait is over batch 0 replays free and batch 1 runs again, instead of the
    # failed reply replaying as the batch's answer until help moves.
    _kind(tmp_path, ceiling=0, attempts=1)
    held = _run(tmp_path, {"fail": {"1": "usage_limit"}, "fail_cost": 40})
    assert held["state"] == "queued" and held["attempt"] == 0, held
    assert held["events"][-1] == "step_deferred"
    with sqlite3.connect(tmp_path / "state.db") as db:
        wait = db.execute("SELECT run_after - (SELECT MAX(settled_at) FROM calls) FROM jobs WHERE id = 1").fetchone()[0]
        assert wait == 1800
        db.execute("UPDATE jobs SET run_after = NULL WHERE id = 1")  # the wait is over
        db.execute("UPDATE calls SET settled_at = settled_at - 1800")
    out = _run(tmp_path)
    assert out["state"] == "finished", out
    assert [r["batch"] for r in _runs(tmp_path)] == ["0", "1", "1", "2"]
    assert out["spent"] == 750 + 40  # the failed run's cost is kept


def test_no_time_left_ends_the_sitting_and_the_next_sitting_runs_it_on_the_same_row(tmp_path: Path) -> None:
    # The third run finds no time left. This runner never claims the task again (a driver near its wall
    # would otherwise reclaim, replay and defer in a loop until the wall); the deferral is readable for
    # the driver to end its sitting on. The next sitting, a new process, runs batch 2 on the same calls
    # row: a refused run that cost nothing adds no row, so nothing grows with each sitting that found
    # no time.
    _kind(tmp_path, ceiling=0, attempts=1)
    held = _run(tmp_path, {"fail": {"2": "no_time_left"}})
    assert held["state"] == "queued" and held["attempt"] == 0, held
    assert held["events"].count("claimed") == 1 and held["events"][-1] == "step_deferred"
    assert held["deferral"] == {"code": "no_time_left", "step": "work", "run_after": None}
    out = _run(tmp_path)
    assert out["state"] == "finished", out
    assert [r["batch"] for r in _runs(tmp_path)] == ["0", "1", "2", "2"]
    with sqlite3.connect(tmp_path / "state.db") as db:
        assert db.execute("SELECT COUNT(*) FROM calls WHERE call_key = 'batch-2'").fetchone()[0] == 1


def test_an_ordinary_failed_run_is_still_its_keys_answer(tmp_path: Path) -> None:
    # A run that failed at its task replays as settled: every attempt sees the same failure, no new run.
    _kind(tmp_path, ceiling=0)
    out = _run(tmp_path, {"fail": {"1": "bad_exit"}})
    assert out["state"] != "finished", out
    assert [r["batch"] for r in _runs(tmp_path)] == ["0", "1"]


def test_a_kill_during_a_batch_replays_the_settled_ones_and_runs_that_batch_again(tmp_path: Path) -> None:
    # Killed after the third run returned and before it settled: its reply is lost. Batches 0 and 1 replay
    # free; batch 2 runs again. Its ceiling, not the task's whole room, is what the kill leaves presumed,
    # so the next run still fits under the cap and no person is asked.
    _kind(tmp_path, ceiling=100_000)
    _run(tmp_path, fault="call_returned:1:3")
    assert [r["batch"] for r in _runs(tmp_path)] == ["0", "1", "2"]
    out = _run(tmp_path)
    assert out["state"] == "finished", out
    assert [r["batch"] for r in _runs(tmp_path)] == ["0", "1", "2", "2"]
    assert out["result"] == {"made": ["b0.txt", "b1.txt", "b2.txt"]}


def test_a_pause_between_batches_counts_no_attempt_and_loses_no_settled_batch(tmp_path: Path) -> None:
    # One attempt allowed: a pause that counted would fail the task. The drain arrives during batch 1.
    _kind(tmp_path, ceiling=0, attempts=1)
    paused = _run(tmp_path, {"drain_at": {"1": True}})
    assert paused["state"] == "queued" and paused["attempt"] == 0, paused
    assert "paused_for_release" in paused["events"]
    assert [r["batch"] for r in _runs(tmp_path)] == ["0", "1"]
    out = _run(tmp_path)  # the next release resumes it
    assert out["state"] == "finished", out
    assert [r["batch"] for r in _runs(tmp_path)] == ["0", "1", "2"]
