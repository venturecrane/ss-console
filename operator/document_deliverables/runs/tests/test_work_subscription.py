"""A work run on no metered key (a worker that says ``metered = False``: the walled agent on SMD's Claude
subscription) reserves nothing, settles at 0 metered micros and keeps what it reported as information only,
so the task's cost cap neither counts it nor stops it. A metered worker is held to the cap as before.

Each case runs the real runner on a made-up kind in tmp_path, in a child process (as test_work_batches does).
"""

from __future__ import annotations

import json
import sqlite3
import subprocess
import sys
from pathlib import Path
from typing import Any

from document_deliverables.runs.ports.worker import NOTIONAL

OPERATOR = Path(__file__).resolve().parents[3]

KIND = """\
kind = "drafted"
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
model = "standin-model"
check = true
timeout_s = 60
"""

PLUGIN = """\
from document_deliverables.runs.api import CheckVerdict, Done, Retry

def run_step(step_id, ctx):
    reply = ctx.work("draft", "write the draft", reads=[], timeout_s=30)
    if not reply["ok"]:
        return Retry()
    return Done({"made": [f["name"] for f in reply["files"]], "usage_micros": reply["usage_micros"]})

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
from document_deliverables.runs.ports.worker import WorkerReply
from document_deliverables.runs.standins.clock import SystemClock
from document_deliverables.runs.standins.kit import standin_ports

tmp = Path(sys.argv[1])
plan = json.loads(sys.argv[2])
st = store.Store(tmp / "state.db")


class Worker:
    metered = plan["metered"]

    def run(self, idem_key, task):
        with (tmp / "runs.jsonl").open("a") as fh:
            limits = task["limits"]
            fh.write(json.dumps({"budget": limits["max_cost_micros"], "bound": limits.get("budget_micros")}) + "\\n")
        (Path(task["out_dir"]) / "draft.docx").write_bytes(b"PK")
        return WorkerReply(ok=True, usage_micros=plan["reported"])


ports = standin_ports(tmp / "standins.db", clock=SystemClock())
ports.worker = Worker()
registry = Registry([tmp / "kinds"])
spend.set_allowance(st, plan.get("allowance"))
intake.submit(st, registry, kind="drafted", inputs={}, routine_id="r", reply_to="x", now=SystemClock().now())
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
allowance = st.conn.execute("SELECT spent, reserved FROM allowance WHERE id = 1").fetchone()
print(json.dumps({
    "state": str(store.task(st.conn, 1)["state"]),
    "result": json.loads(row[0]) if row else None,
    "events": [r[0] for r in st.conn.execute("SELECT type FROM events WHERE job_id = 1 ORDER BY id")],
    "spent": spend.spend_of(st.conn, 1),
    "allowance": [int(allowance[0]), int(allowance[1])],
}))
"""


def _run(tmp: Path, plan: dict[str, Any], plugin: str = PLUGIN) -> dict[str, Any]:
    (tmp / "kinds" / "drafted").mkdir(parents=True)
    (tmp / "kinds" / "drafted" / "kind.toml").write_text(KIND)
    (tmp / "kinds" / "drafted" / "plugin.py").write_text(plugin)
    done = subprocess.run(  # noqa: S603 - argv is the interpreter and a literal script; no shell
        [sys.executable, "-c", RUN, str(tmp), json.dumps(plan)],
        cwd=OPERATOR,
        env={"PYTHONPATH": str(OPERATOR)},
        capture_output=True,
        text=True,
        check=False,
    )
    assert done.returncode == 0, done.stderr
    return dict(json.loads(done.stdout.strip().splitlines()[-1]))


def _settled(tmp: Path) -> dict[str, Any]:
    with sqlite3.connect(tmp / "state.db") as db:
        settled, reply = db.execute("SELECT settled, reply_json FROM calls WHERE call_key = 'draft'").fetchone()
    return {"settled": settled, **json.loads(reply)}


def test_a_subscription_run_over_the_tasks_whole_cap_finishes_and_costs_nothing_metered(tmp_path: Path) -> None:
    # A $1 cap and a run that reports $5: on the subscription the task finishes, nothing is reserved or spent
    # against the cap or the month allowance, and the $5 is kept beside the run as information.
    out = _run(tmp_path, {"metered": False, "reported": 5_000_000, "allowance": 2_000_000})
    assert out["state"] == "finished", out
    assert out["spent"] == 0 and out["allowance"] == [0, 0]
    assert [json.loads(line)["budget"] for line in (tmp_path / "runs.jsonl").read_text().splitlines()] == [0]
    call = _settled(tmp_path)
    assert call["settled"] == 0 and call["cost_micros"] == 0
    assert call["usage"]["usage_micros"] == 0 and call["usage"][NOTIONAL] == 5_000_000
    assert call["content"]["usage_micros"] == 0 and call["content"][NOTIONAL] == 5_000_000
    assert out["result"]["usage_micros"] == 0  # what a kind sums as spend is the metered figure


def test_a_metered_run_is_still_settled_at_what_it_reported_and_held_to_the_cap(tmp_path: Path) -> None:
    # The same task on a metered worker: the run reserves the task's whole room and settles what it reported,
    # which is over the cap: the cost is counted as before, and nothing is kept as notional.
    out = _run(tmp_path, {"metered": True, "reported": 5_000_000})
    assert out["spent"] == 5_000_000, out
    call = _settled(tmp_path)
    assert call["settled"] == 5_000_000 and NOTIONAL not in call["usage"]
    assert [json.loads(line)["budget"] for line in (tmp_path / "runs.jsonl").read_text().splitlines()] == [1_000_000]


#: The same step with a run ceiling of its own, as the chronology's runs have (GROUP_CEILING_MICROS and the like).
CEILED = PLUGIN.replace("timeout_s=30)", "timeout_s=30, max_cost_micros=300000)")


def _runs(tmp: Path) -> list[dict[str, Any]]:
    return [json.loads(line) for line in (tmp / "runs.jsonl").read_text().splitlines()]


def test_an_unmetered_run_reserves_nothing_but_its_program_is_bounded_by_the_steps_ceiling(tmp_path: Path) -> None:
    # 2026-12-10: the program's budget flag was derived from the reservation, 0 for an unmetered worker, and
    # every subscription run ended bad_exit. The ledger settles it at 0; the program keeps the step's ceiling.
    out = _run(tmp_path, {"metered": False, "reported": 200_000}, CEILED)
    assert out["state"] == "finished" and out["spent"] == 0, out
    assert _runs(tmp_path) == [{"budget": 0, "bound": 300_000}]
    assert _settled(tmp_path)["cost_micros"] == 0


def test_a_metered_runs_bound_is_its_reservation_as_before(tmp_path: Path) -> None:
    out = _run(tmp_path, {"metered": True, "reported": 200_000}, CEILED)
    assert out["spent"] == 200_000, out
    assert _runs(tmp_path) == [{"budget": 300_000, "bound": 300_000}]


def test_an_unmetered_run_with_no_ceiling_is_bounded_by_the_tasks_room(tmp_path: Path) -> None:
    _run(tmp_path, {"metered": False, "reported": 5_000_000})
    assert _runs(tmp_path) == [{"budget": 0, "bound": 1_000_000}]
