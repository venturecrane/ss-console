"""A stop that says the step could not run at all sets no settled run aside: after the clearance, nothing is
paid twice.

The case (the second money read of the brief guard, 2026-12-07): a task planned on brief version v3 settles a
run and waits between runs (here a usage limit); the release is taken back, and on v2 code the step stops at
help, brief_version_unknown, before any run. Help used to set the step's newest settled run aside, as for a
bad answer, so when v3 came back and help was cleared that run was paid for again. Here on the real runner, in
process, with a made-up kind whose step reads the running "version" from a file, a stand-in worker that counts
runs by key, and a clock the test moves past the usage limit's wait."""

from __future__ import annotations

import time
from pathlib import Path
from typing import Any

from document_deliverables.runs.core import intake, signals, store
from document_deliverables.runs.core.registry import Registry
from document_deliverables.runs.core.runner import Runner
from document_deliverables.runs.core.runtime import Runtime
from document_deliverables.runs.ports.worker import WorkerReply
from document_deliverables.runs.standins.clock import ManualClock
from document_deliverables.runs.standins.kit import standin_ports
from document_deliverables.runs.standins.worker import StandinWorker

KIND = """\
kind = "versioned"
version = 1
plugin = "plugin.py"
max_attempts = 3
retry_backoff_s = 0
[cost]
cap_micros = 10000000
[stops.work_failed]
text = "x"
[stops.brief_version_unknown]
text = "y"
[[step]]
id = "read"
mode = "agent"
paid = true
model = "standin-model"
check = true
timeout_s = 60
"""

PLUGIN = """\
from pathlib import Path
from document_deliverables.runs.api import CheckVerdict, Done, NeedHelp

def run_step(step_id, ctx):
    if Path({version!r}).read_text().strip() != "v3":
        return NeedHelp("brief_version_unknown", tried="planned on v3")
    first = ctx.work("read:0", "read 0", reads=[], timeout_s=30, max_cost_micros=1000)
    second = ctx.work("read:1", "read 1", reads=[], timeout_s=30, max_cost_micros=1000)
    if not second["ok"]:
        return NeedHelp("work_failed", tried="read 1")
    return Done({{"runs": 2, "first": first["ok"]}})

def check_step(step_id, ctx, result):
    return CheckVerdict(ok=True)
"""


class Sittings:
    def __init__(self, tmp: Path) -> None:
        self.tmp, self.version = tmp, tmp / "version"
        kinds = tmp / "kinds" / "versioned"
        kinds.mkdir(parents=True)
        (kinds / "kind.toml").write_text(KIND)
        (kinds / "plugin.py").write_text(PLUGIN.format(version=str(self.version)))
        self.runs: list[str] = []
        self.clock = ManualClock(tmp / "clock.db")
        self.st = store.Store(tmp / "state.db")
        self.ports = standin_ports(tmp / "standins.db", clock=self.clock)
        self.ports.worker = StandinWorker(self._task)
        self.reg = Registry([tmp / "kinds"])

    def _task(self, task: Any) -> WorkerReply:
        key = str(task["brief"]).replace("read ", "read:")
        self.runs.append(key)
        if key == "read:1" and self.runs.count("read:1") == 1:
            return WorkerReply(ok=False, usage_micros=200, error_code="usage_limit")  # the task waits, unhelped
        (Path(task["out_dir"]) / "read.json").write_text("{}")
        return WorkerReply(ok=True, usage_micros=500)

    def sit(self, version: str, *, clear: bool = False, submit: bool = False) -> str:
        self.version.write_text(version)
        self.clock.advance(3_600)  # past any wait the last sitting left
        if submit:
            intake.submit(
                self.st, self.reg, kind="versioned", inputs={}, routine_id="r", reply_to="x", now=self.clock.now()
            )
        if clear:
            hid = int(
                self.st.conn.execute("SELECT id FROM help_requests WHERE job_id = 1 ORDER BY id DESC").fetchone()[0]
            )
            payload = {"type": "help_clear", "clearance": "go", "help": hid}
            signals.receive(
                self.st, task_id=1, idem_key=f"clear-{hid}-{time.time()}", payload=payload, now=self.clock.now()
            )
        runner = Runner(Runtime(self.st, self.reg, self.ports, self.tmp), slots=1)
        runner.start()
        for _ in range(400):
            runner.tick()
            if str(store.task(self.st.conn, 1)["state"]) not in ("queued", "running"):
                break
            if runner.sessions:
                runner.wait_io(0.05)
        runner.close()
        return str(store.task(self.st.conn, 1)["state"])

    def last_help(self) -> str:
        row = self.st.conn.execute("SELECT stop_code FROM help_requests WHERE job_id = 1 ORDER BY id DESC").fetchone()
        return str(row[0])


def test_a_version_stop_sets_nothing_aside_so_nothing_is_paid_twice(tmp_path: Path) -> None:
    s = Sittings(tmp_path)
    assert s.sit("v3", submit=True) == "queued"  # read:0 settled; read:1 met the usage limit and waits
    assert s.sit("v2") == "waiting_help" and s.last_help() == "brief_version_unknown"  # taken back
    assert s.sit("v3", clear=True) == "finished"  # rolled forward, cleared
    assert s.runs.count("read:0") == 1, s.runs  # replayed, never paid again
    assert s.runs.count("read:1") == 2  # the run that never got to work runs, as before
