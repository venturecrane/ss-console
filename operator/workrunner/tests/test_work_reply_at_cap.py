"""A work run asked with ``reply_at_cap`` is told when the job's cap refuses its reservation, and the step
answers; every other run ends the attempt at the firm's cost question as before.

The chronology runs a read batch once more when its first run left no result (packs/law_ca/chronology/job.py
``read_batch``). When the cap has no room for that one more run, the cause was our own empty run, so the job
goes to help, never to the firm. The case the review found: cap 1200, ceiling 1000, the first run settled at
300, so the one more run's 1000 does not fit in the 900 left. Run in process on the real runner, with a
made-up kind and a stand-in worker."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from workrunner.core import intake, store
from workrunner.core.registry import Registry
from workrunner.core.runner import Runner
from workrunner.core.runtime import Runtime
from workrunner.ports.worker import WorkerReply
from workrunner.standins.clock import SystemClock
from workrunner.standins.kit import standin_ports
from workrunner.standins.worker import StandinWorker

KIND = """\
kind = "again"
version = 1
plugin = "plugin.py"
max_attempts = 3
retry_backoff_s = 0
[cost]
cap_micros = {cap}
[stops.work_failed]
text = "x"
[stops.again_over_cap]
text = "y"
[[step]]
id = "read"
mode = "agent"
paid = true
check = true
timeout_s = 60
"""

PLUGIN = """\
from workrunner.api import CheckVerdict, Done, NeedHelp

def run_step(step_id, ctx):
    first = ctx.work("read:0", "read 0", reads=[], timeout_s=30, max_cost_micros=1000)
    if first["ok"]:
        return Done({{"runs": 1}})
    again = ctx.work("read:0:again", "read 0", reads=[], timeout_s=30, max_cost_micros=1000, reply_at_cap={flag})
    if again.get("error_code") == "over_cap":
        return NeedHelp("again_over_cap", tried="no room for one more run")
    return Done({{"runs": 2}}) if again["ok"] else NeedHelp("work_failed", tried=str(again.get("error_code")))

def check_step(step_id, ctx, result):
    return CheckVerdict(ok=True)
"""


def _run(tmp: Path, *, cap: int, flag: bool) -> dict[str, Any]:
    kinds = tmp / "kinds" / "again"
    kinds.mkdir(parents=True)
    (kinds / "kind.toml").write_text(KIND.format(cap=cap))
    (kinds / "plugin.py").write_text(PLUGIN.format(flag=flag))
    runs: list[str] = []

    def job(task: Any) -> WorkerReply:
        runs.append(str(task["brief"]))
        if len(runs) == 1:
            return WorkerReply(ok=False, usage_micros=300, error_code="no_output")  # left nothing
        (Path(task["out_dir"]) / "read.json").write_text("{}")
        return WorkerReply(ok=True, usage_micros=500)

    clock = SystemClock()
    st = store.Store(tmp / "state.db")
    ports = standin_ports(tmp / "standins.db", clock=clock)
    ports.worker = StandinWorker(job)
    reg = Registry([tmp / "kinds"])
    intake.submit(st, reg, kind="again", inputs={}, routine_id="r", reply_to="x", now=clock.now())
    runner = Runner(Runtime(st, reg, ports, tmp), slots=1)
    runner.start()
    for _ in range(400):
        runner.tick()
        if str(store.job(st.conn, 1)["state"]) not in ("queued", "running"):
            break
        if runner.sessions:
            runner.wait_io(0.05)
    runner.close()
    events = [str(r[0]) for r in st.conn.execute("SELECT type FROM events WHERE job_id = 1 ORDER BY id")]
    help_rows = st.conn.execute("SELECT stop_code FROM help_requests WHERE job_id = 1").fetchall()
    return {
        "state": str(store.job(st.conn, 1)["state"]),
        "events": events,
        "help": [str(r[0]) for r in help_rows],
        "runs": len(runs),
        "calls": [json.loads(json.dumps(tuple(r))) for r in st.conn.execute("SELECT call_key, settled FROM calls")],
    }


def test_the_one_more_run_refused_at_the_cap_goes_to_help_not_to_the_firm(tmp_path: Path) -> None:
    got = _run(tmp_path, cap=1200, flag=True)
    assert got["help"] == ["again_over_cap"], got
    assert "cost_limit_reached" not in got["events"], got  # the firm's cost question is not asked
    assert got["runs"] == 1  # nothing more was run or paid
    assert [c[0] for c in got["calls"]] == ["read:0"]  # the refused run reserved nothing


def test_a_run_asked_without_it_still_asks_the_firm(tmp_path: Path) -> None:
    got = _run(tmp_path, cap=1200, flag=False)
    assert "cost_limit_reached" in got["events"] and got["help"] == [], got


def test_with_room_the_one_more_run_runs_and_the_step_finishes(tmp_path: Path) -> None:
    got = _run(tmp_path, cap=5000, flag=True)
    assert got["state"] == "finished" and got["runs"] == 2, got
