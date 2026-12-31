"""After help is cleared, which settled work runs of the step run anew, by the step's shape.

A step of single runs (no ceiling: a document checked, revised and checked again) runs again every run
made after its save point, so the revision and its recheck go together and the check before the save
replays. A step of batches (each run under a ceiling) runs again only the batch that went to help; the
scenario row f_batches_bad_result_cleared pins that side.
"""

from __future__ import annotations

import time
from pathlib import Path

from document_deliverables.runs.core import intake, signals, store
from document_deliverables.runs.core.registry import Registry
from document_deliverables.runs.core.runner import Runner
from document_deliverables.runs.core.runtime import Runtime
from document_deliverables.runs.ports.worker import WorkerReply, WorkTask
from document_deliverables.runs.standins.clock import SystemClock
from document_deliverables.runs.standins.kit import standin_ports
from document_deliverables.runs.standins.worker import StandinWorker

KIND = """\
kind = "revised"
version = 1
plugin = "plugin.py"
max_attempts = 2
retry_backoff_s = 0
[cost]
cap_micros = 1000000
[stops.held]
text = "code's own check held the revision"
[[step]]
id = "check"
mode = "agent"
paid = true
model = "standin-model"
check = true
timeout_s = 60
"""

# The document job's shape (packs/law_ca/documents/job.py, _check): check, save, redraft, recheck, and
# hold on code's own finding about the revision.
PLUGIN = """\
from document_deliverables.runs.api import CheckVerdict, Done, NeedHelp

def run_step(step_id, ctx):
    found = ctx.work("check", "check the draft", reads=[], timeout_s=30)
    ctx.save({"findings": found["result"]["findings"]})
    redraft = ctx.work("redraft", "revise the draft", reads=[], timeout_s=30)
    draft = redraft["result"]["draft"]
    again = ctx.work("recheck", f"check {draft}", reads=[], timeout_s=30)
    if not again["result"]["clean"]:
        return NeedHelp("held", tried=draft)
    return Done({"draft": draft})

def check_step(step_id, ctx, result):
    return CheckVerdict(ok=True)
"""


def test_a_clearance_reruns_the_revision_and_its_recheck_not_the_check_before_them(tmp_path: Path) -> None:
    (tmp_path / "kinds" / "revised").mkdir(parents=True)
    (tmp_path / "kinds" / "revised" / "kind.toml").write_text(KIND)
    (tmp_path / "kinds" / "revised" / "plugin.py").write_text(PLUGIN)
    runs: list[str] = []

    def job(task: WorkTask) -> WorkerReply:
        brief = task["brief"]
        runs.append(brief)
        if brief == "check the draft":
            return WorkerReply(ok=True, result={"findings": 2}, usage_micros=10)
        if brief == "revise the draft":
            return WorkerReply(ok=True, result={"draft": f"v{runs.count(brief)}"}, usage_micros=10)
        return WorkerReply(ok=True, result={"clean": brief != "check v1"}, usage_micros=10)  # v1 is bad

    ports = standin_ports(tmp_path / "standins.db", clock=SystemClock())
    ports.worker = StandinWorker(job)
    st = store.Store(tmp_path / "state.db")
    registry = Registry([tmp_path / "kinds"])
    job_id = intake.submit(
        st, registry, kind="revised", inputs={}, routine_id="r", reply_to=None, now=SystemClock().now()
    )
    runner = Runner(Runtime(st, registry, ports, tmp_path), slots=1)
    runner.start()

    def drive() -> str:
        end = time.monotonic() + 30
        runner.tick()
        while time.monotonic() < end and str(store.job(st.conn, job_id)["state"]) in ("queued", "running"):
            runner.tick()
            if runner.sessions:
                runner.wait_io(0.05)
        return str(store.job(st.conn, job_id)["state"])

    try:
        assert drive() == "waiting_help"
        assert runs == ["check the draft", "revise the draft", "check v1"]
        help_id = int(st.conn.execute("SELECT id FROM help_requests WHERE job_id = ?", (job_id,)).fetchone()[0])
        payload = {"type": "help_clear", "clearance": "revise it again", "help": help_id}
        signals.receive(st, job_id=job_id, idem_key="clear-1", payload=payload, now=SystemClock().now())
        # Before the fix only the recheck ran again, on the same bad draft, and was held again.
        assert drive() == "finished"
    finally:
        runner.close()
    assert runs == ["check the draft", "revise the draft", "check v1", "revise the draft", "check v2"]
