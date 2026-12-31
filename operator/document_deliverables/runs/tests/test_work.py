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

from document_deliverables.runs.core import crashpoint

OPERATOR = Path(__file__).resolve().parents[3]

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
model = "standin-model"
check = true
timeout_s = 60
"""

PLUGIN = """\
from document_deliverables.runs.api import CheckVerdict, Done

def run_step(step_id, ctx):
    reply = ctx.work("whole", "do the task", reads=[], timeout_s=30)
    out = {"ok": reply["ok"], "files": [f["name"] for f in reply["files"]], "spent": reply["usage_micros"]}
    if reply["files_refused"]:
        out["refused"] = [f["name"] for f in reply["files_refused"]]
    return Done(out)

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
big, ceiling = int(sys.argv[2]), int(sys.argv[3])
if ceiling:
    from document_deliverables.runs.core import kept
    kept.MAX_WORK_FILE_BYTES = ceiling

def run(task):
    with (tmp / "runs.txt").open("a") as fh:
        fh.write("run\\n")
    (Path(task["out_dir"]) / "answer.txt").write_text("done")
    if big:
        (Path(task["out_dir"]) / "exhibit.pdf").write_bytes(b"x" * big)
    return WorkerReply(ok=True, usage_micros=250)

ports = standin_ports(tmp / "standins.db", clock=SystemClock())
ports.worker = StandinWorker(run)
st = store.Store(tmp / "state.db")
registry = Registry([tmp / "kinds"])
if not st.conn.execute("SELECT 1 FROM jobs").fetchone():
    intake.submit(st, registry, kind="one_work", inputs={}, routine_id="r", reply_to="x", now=SystemClock().now())
runner = Runner(Runtime(st, registry, ports, tmp), slots=1)
runner.start()
end = time.monotonic() + 60
while time.monotonic() < end and str(store.task(st.conn, 1)["state"]) in ("queued", "running"):
    runner.tick()
    if runner.sessions:
        runner.wait_io(0.05)
runner.close()
row = st.conn.execute("SELECT result_json FROM step_results WHERE job_id = 1").fetchone()
print(json.dumps({"state": str(store.task(st.conn, 1)["state"]), "result": json.loads(row[0]) if row else None}))
"""


def _run(tmp: Path, fault: str = "", big: int = 0, ceiling: int = 0) -> subprocess.CompletedProcess[str]:
    env = {"PYTHONPATH": str(OPERATOR), crashpoint.ENV: fault}
    return subprocess.run(  # noqa: S603 - argv is the interpreter and a literal script; no shell
        [sys.executable, "-c", RUN, str(tmp), str(big), str(ceiling)],
        cwd=OPERATOR,
        env=env,
        capture_output=True,
        text=True,
        check=False,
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


def test_a_work_file_larger_than_a_step_may_keep_is_kept(tmp_path: Path) -> None:
    # Three real matters each left an exhibit of 20 to 21.5 MB (2026-12-06); a step's own keep stops at 16 MiB.
    _kind(tmp_path)
    done = _run(tmp_path, big=17 * 1024 * 1024)
    out = json.loads(done.stdout.strip().splitlines()[-1])
    assert out["state"] == "finished" and out["result"]["files"] == ["answer.txt", "exhibit.pdf"], done.stderr
    stored = [p.stat().st_size for p in (tmp_path / "kept" / "1").iterdir()]
    assert sorted(stored) == [4, 17 * 1024 * 1024]


def test_a_work_file_that_cannot_be_kept_is_named_and_the_run_is_still_settled(tmp_path: Path) -> None:
    _kind(tmp_path)
    done = _run(tmp_path, big=2000, ceiling=1000)
    out = json.loads(done.stdout.strip().splitlines()[-1])
    assert out["state"] == "finished", done.stderr
    assert out["result"] == {"ok": True, "files": ["answer.txt"], "spent": 250, "refused": ["exhibit.pdf"]}
    assert (tmp_path / "runs.txt").read_text().count("run") == 1  # paid once, never run again as a cost stop


def test_a_kill_after_the_work_run_settled_does_not_run_it_again(tmp_path: Path) -> None:
    _kind(tmp_path)
    assert _run(tmp_path, "call_settled:1:1").returncode == crashpoint.KILL_CODE
    assert (tmp_path / "runs.txt").read_text().count("run") == 1
    done = _run(tmp_path)
    assert json.loads(done.stdout.strip().splitlines()[-1])["state"] == "finished", done.stderr
    assert (tmp_path / "runs.txt").read_text().count("run") == 1  # replayed from the settled call, not run again


CLEARED_KIND = """\
kind = "cleared_work"
version = 1
plugin = "plugin.py"
max_attempts = 2
retry_backoff_s = 0
[cost]
cap_micros = 1000000
[stops.again]
text = "the run did not do it"
[[step]]
id = "work"
mode = "agent"
paid = true
model = "standin-model"
check = true
timeout_s = 60
"""

CLEARED_PLUGIN = """\
from document_deliverables.runs.api import CheckVerdict, Done, NeedHelp

def run_step(step_id, ctx):
    reply = ctx.work("whole", "do the task", reads=[], timeout_s=30)
    if not reply["result"].get("done"):
        return NeedHelp("again", tried="not done")
    return Done({"runs": reply["result"]["run"]})

def check_step(step_id, ctx, result):
    return CheckVerdict(ok=True)
"""


def test_a_step_a_helper_cleared_asks_a_new_work_run_not_the_settled_one(tmp_path: Path) -> None:
    import time

    from document_deliverables.runs.core import intake, signals, store
    from document_deliverables.runs.core.registry import Registry
    from document_deliverables.runs.core.runner import Runner
    from document_deliverables.runs.core.runtime import Runtime
    from document_deliverables.runs.ports.worker import WorkerReply, WorkTask
    from document_deliverables.runs.standins.clock import SystemClock
    from document_deliverables.runs.standins.kit import standin_ports
    from document_deliverables.runs.standins.worker import StandinWorker

    (tmp_path / "kinds" / "cleared_work").mkdir(parents=True)
    (tmp_path / "kinds" / "cleared_work" / "kind.toml").write_text(CLEARED_KIND)
    (tmp_path / "kinds" / "cleared_work" / "plugin.py").write_text(CLEARED_PLUGIN)
    runs: list[int] = []

    def run(task: WorkTask) -> WorkerReply:  # the first run leaves the step undone; a second, new run does it
        runs.append(1)
        return WorkerReply(ok=True, result={"done": len(runs) > 1, "run": len(runs)}, usage_micros=10)

    ports = standin_ports(tmp_path / "standins.db", clock=SystemClock())
    ports.worker = StandinWorker(run)
    st = store.Store(tmp_path / "state.db")
    registry = Registry([tmp_path / "kinds"])
    now = SystemClock().now()
    task_id = intake.submit(st, registry, kind="cleared_work", inputs={}, routine_id="r", reply_to=None, now=now)
    runner = Runner(Runtime(st, registry, ports, tmp_path), slots=1)
    runner.start()

    def drive() -> str:
        end = time.monotonic() + 30
        runner.tick()  # applies a signal received since the last drive
        while time.monotonic() < end and str(store.task(st.conn, task_id)["state"]) in ("queued", "running"):
            runner.tick()
            if runner.sessions:
                runner.wait_io(0.05)
        return str(store.task(st.conn, task_id)["state"])

    try:
        assert drive() == "waiting_help" and len(runs) == 1
        help_id = int(st.conn.execute("SELECT id FROM help_requests WHERE job_id = ?", (task_id,)).fetchone()[0])
        payload = {"type": "help_clear", "clearance": "try again", "help": help_id}
        signals.receive(st, task_id=task_id, idem_key="clear-1", payload=payload, now=SystemClock().now())
        assert drive() == "finished"
    finally:
        runner.close()
    assert len(runs) == 2  # a new run after the clearance, not the settled one replayed
