"""Ctx.work: a kind with one work step finishes, and a kill after the work run settled never runs it again.

The runner runs in a child process on a made-up kind in tmp_path, with the
worker stand-in running a callable that leaves one file in the out folder and
counts its runs in a file, so a run in either process is seen.
"""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

from workrunner.core import crashpoint

OPERATOR = Path(__file__).resolve().parents[2]

KIND = """\
kind = "one_work"
version = 1
plugin = "plugin.py"
max_attempts = 2
retry_backoff_s = 0
[cost]
cap_micros = 1000000
[[step]]
id = "work"
mode = "agent"
paid = true
check = true
timeout_s = 60
"""

PLUGIN = """\
from workrunner.api import CheckVerdict, Done

def run_step(step_id, ctx):
    reply = ctx.work("whole", "do the task", reads=[], timeout_s=30)
    return Done({"ok": reply["ok"], "files": [f["name"] for f in reply["files"]], "spent": reply["usage_micros"]})

def check_step(step_id, ctx, result):
    return CheckVerdict(ok=True)
"""

RUN = """\
import json, sys, time
from pathlib import Path
from workrunner.core import intake, store
from workrunner.core.registry import Registry
from workrunner.core.runner import Runner
from workrunner.core.runtime import Runtime
from workrunner.ports.worker import WorkerReply
from workrunner.standins.clock import SystemClock
from workrunner.standins.kit import standin_ports
from workrunner.standins.worker import StandinWorker

tmp = Path(sys.argv[1])

def job(task):
    with (tmp / "runs.txt").open("a") as fh:
        fh.write("run\\n")
    (Path(task["out_dir"]) / "answer.txt").write_text("done")
    return WorkerReply(ok=True, usage_micros=250)

ports = standin_ports(tmp / "standins.db", clock=SystemClock())
ports.worker = StandinWorker(job)
st = store.Store(tmp / "state.db")
registry = Registry([tmp / "kinds"])
if not st.conn.execute("SELECT 1 FROM jobs").fetchone():
    intake.submit(st, registry, kind="one_work", inputs={}, routine_id="r", reply_to="x", now=SystemClock().now())
runner = Runner(Runtime(st, registry, ports, tmp), slots=1)
runner.start()
end = time.monotonic() + 60
while time.monotonic() < end and str(store.job(st.conn, 1)["state"]) in ("queued", "running"):
    runner.tick()
    if runner.sessions:
        runner.wait_io(0.05)
runner.close()
row = st.conn.execute("SELECT result_json FROM step_results WHERE job_id = 1").fetchone()
print(json.dumps({"state": str(store.job(st.conn, 1)["state"]), "result": json.loads(row[0]) if row else None}))
"""


def _run(tmp: Path, fault: str = "") -> subprocess.CompletedProcess[str]:
    env = {"PYTHONPATH": str(OPERATOR), crashpoint.ENV: fault}
    return subprocess.run(  # noqa: S603 - argv is the interpreter and a literal script; no shell
        [sys.executable, "-c", RUN, str(tmp)], cwd=OPERATOR, env=env, capture_output=True, text=True, check=False
    )


def _kind(tmp: Path) -> None:
    (tmp / "kinds" / "one_work").mkdir(parents=True)
    (tmp / "kinds" / "one_work" / "kind.toml").write_text(KIND)
    (tmp / "kinds" / "one_work" / "plugin.py").write_text(PLUGIN)


def test_a_kind_with_one_work_step_finishes_with_the_files_kept(tmp_path: Path) -> None:
    _kind(tmp_path)
    done = _run(tmp_path)
    out = json.loads(done.stdout.strip().splitlines()[-1])
    assert out == {"state": "finished", "result": {"ok": True, "files": ["answer.txt"], "spent": 250}}, done.stderr
    assert (tmp_path / "runs.txt").read_text().count("run") == 1


def test_a_kill_after_the_work_run_settled_does_not_run_it_again(tmp_path: Path) -> None:
    _kind(tmp_path)
    assert _run(tmp_path, "call_settled:1:1").returncode == crashpoint.KILL_CODE
    assert (tmp_path / "runs.txt").read_text().count("run") == 1
    done = _run(tmp_path)
    assert json.loads(done.stdout.strip().splitlines()[-1])["state"] == "finished", done.stderr
    assert (tmp_path / "runs.txt").read_text().count("run") == 1  # replayed from the settled call, not run again
