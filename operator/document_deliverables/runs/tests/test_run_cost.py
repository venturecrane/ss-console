"""A work run's cost is decided in one place (core/work.py RunCost) for the step's own runs and the second agent's
consult alike:

- on no metered key (a subscription) nothing is reserved and the run settles at 0, the consult included (it
  once reserved its ceiling and booked what it reported as real spend, 2026-12-13);
- on a metered key the run settles what it reported;
- a metered run that came back with no cost report (killed at its time, crashed before printing, its output
  withheld) settles at its budget as presumed spend, never at $0: the next try's reservation and the cap see it.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any

import pytest

from document_deliverables.runs.core import second, spend, steps, work
from document_deliverables.runs.core.runtime import Runtime, StepRun
from document_deliverables.runs.ports.worker import NOTIONAL, WorkerReply, WorkTask
from document_deliverables.runs.tests._support import claim, submit
from document_deliverables.support.worker_cli import CliWorker

CONSULT_CEILING = 100_000  # the advised kind's second_cost_micros
CAP = 1_000_000  # the advised kind's cap


class Fake:
    def __init__(self, *, metered: bool, usage: int | None) -> None:
        self.metered, self.usage = metered, usage
        self.limits: list[dict[str, Any]] = []

    def run(self, idem_key: str, task: WorkTask) -> WorkerReply:
        self.limits.append(dict(task["limits"]))
        (Path(task["out_dir"]) / "second.json").write_text(json.dumps({"decision": "cannot"}))
        return WorkerReply(ok=True, usage_micros=self.usage)


def _step(rt: Runtime) -> StepRun:
    task = submit(rt, "advised", {"fails": 0, "code": "bad_exit", "answers": [], "second_codes": []})
    return steps.begin_attempt(rt, claim(rt, task), "draft")


def _books(rt: Runtime) -> dict[str, int]:
    row = rt.store.conn.execute("SELECT spent, reserved, presumed FROM runs WHERE job_id = 1").fetchone()
    allowance = rt.store.conn.execute("SELECT spent, reserved FROM allowance WHERE id = 1").fetchone()
    return {
        "spent": int(row["spent"]),
        "reserved": int(row["reserved"]),
        "presumed": int(row["presumed"]),
        "allowance": int(allowance["spent"]),
    }


def _reply(rt: Runtime, key: str) -> dict[str, Any]:
    row = rt.store.conn.execute("SELECT settled, reply_json FROM calls WHERE call_key = ?", (key,)).fetchone()
    return {"settled": int(row["settled"]), **json.loads(row["reply_json"])}


def test_a_consult_on_a_subscription_reserves_nothing_and_settles_at_zero(rt: Runtime) -> None:
    rt.ports.worker = worker = Fake(metered=False, usage=400_000)
    run = _step(rt)
    consulted = second._consult(rt, run, "work_failed", "bad_exit", 1)
    assert isinstance(consulted, tuple)
    assert _books(rt) == {"spent": 0, "reserved": 0, "presumed": 0, "allowance": 0}
    got = _reply(rt, f"{work.SECOND_KEY}1")
    assert got["settled"] == 0 and got["usage"][NOTIONAL] == 400_000  # information only
    # Nothing reserved, still bounded: the consult's own ceiling is its program's budget.
    assert worker.limits == [{"max_cost_micros": 0, "timeout_s": 60, "budget_micros": CONSULT_CEILING}]
    assert second.need(rt, rt.store.conn, run) == 0  # a consult on a subscription needs no room of the task


def test_a_consult_on_a_metered_key_settles_what_it_reported(rt: Runtime) -> None:
    rt.ports.worker = worker = Fake(metered=True, usage=40_000)
    run = _step(rt)
    second._consult(rt, run, "work_failed", "bad_exit", 1)
    assert _books(rt) == {"spent": 40_000, "reserved": 0, "presumed": 0, "allowance": 40_000}
    assert worker.limits[0]["max_cost_micros"] == CONSULT_CEILING == worker.limits[0]["budget_micros"]


def test_a_metered_consult_with_no_cost_report_is_presumed_at_its_ceiling(rt: Runtime) -> None:
    rt.ports.worker = Fake(metered=True, usage=None)
    run = _step(rt)
    second._consult(rt, run, "work_failed", "bad_exit", 1)
    assert _books(rt) == {"spent": 0, "reserved": 0, "presumed": CONSULT_CEILING, "allowance": CONSULT_CEILING}
    assert _reply(rt, f"{work.SECOND_KEY}1")["usage"][spend.PRESUMED] is True


def _program(tmp: Path, body: str) -> CliWorker:
    (tmp / "program.py").write_text(body)
    return CliWorker(f"{sys.executable} {tmp / 'program.py'}")


TIMED_OUT = "import time\ntime.sleep(30)\nprint('{\"total_cost_usd\": 7.5}')\n"
CRASHED = "import sys\nprint('Traceback: something broke')\nsys.exit(3)\n"
REPORTED = (
    "import json, sys\n"
    "print(json.dumps({'type': 'result', 'subtype': 'success', 'is_error': True, 'total_cost_usd': 0.125}))\n"
    "sys.exit(1)\n"
)


@pytest.mark.parametrize(
    ("body", "code"),
    [(TIMED_OUT, "timeout"), (CRASHED, "bad_exit")],
    ids=["timed_out_silent", "crashed_without_json"],
)
@pytest.mark.parametrize("ceiling", [None, 250_000], ids=["job_room", "batch_ceiling"])
def test_a_metered_run_that_lost_its_cost_report_settles_at_its_budget_as_presumed(
    rt: Runtime, tmp_path: Path, body: str, code: str, ceiling: int | None
) -> None:
    rt.ports.worker = _program(tmp_path, body)
    run = _step(rt)
    reply = work.ctx_work(rt, run, "draft", "write the draft", [], 1, max_cost_micros=ceiling)["content"]
    budget = CAP if ceiling is None else ceiling
    assert reply["error_code"] == code
    assert reply["usage_micros"] == budget  # the most it could have spent, never $0
    assert _books(rt) == {"spent": 0, "reserved": 0, "presumed": budget, "allowance": budget}
    # The next try's reservation sees it: the room left under the cap is less by the budget.
    assert spend.room(rt, run) == CAP - budget


def test_a_metered_run_that_reported_a_cost_settles_that_even_when_it_failed(rt: Runtime, tmp_path: Path) -> None:
    rt.ports.worker = _program(tmp_path, REPORTED)
    run = _step(rt)
    reply = work.ctx_work(rt, run, "draft", "write the draft", [], 30)["content"]
    assert reply["error_code"] == "bad_exit" and reply["usage_micros"] == 125_000
    assert _books(rt) == {"spent": 125_000, "reserved": 0, "presumed": 0, "allowance": 125_000}


def test_a_subscription_run_with_no_cost_report_still_settles_at_zero(rt: Runtime) -> None:
    rt.ports.worker = Fake(metered=False, usage=None)
    run = _step(rt)
    reply = work.ctx_work(rt, run, "draft", "write the draft", [], 30)["content"]
    assert reply["usage_micros"] == 0 and reply[NOTIONAL] == 0
    assert _books(rt) == {"spent": 0, "reserved": 0, "presumed": 0, "allowance": 0}
