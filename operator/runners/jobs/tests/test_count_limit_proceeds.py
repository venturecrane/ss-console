"""A seat set to ``limits: mode: proceed`` never stops a job on a per-cycle document count or on SMD's
job cap, and the job still carries the count it went past (Captain, 2026-12-08: "we are lifting all of
the limits for now. track them so we can price/charge for them").

The case (2026-12-09, 12:14 PM MST; names invented here): a propounded-set drafting job on a seat set to
proceed failed ``limit: drafting_allowance_per_cycle: this cycle's drafting jobs are used``. The broker had
queued it past the count, as the setting says, and written the count on its row; the runner's own check
before the first paid stage read the cycle's drafts left and held it without asking the setting. Demand
had the same check. A seat without the setting still holds on both, exactly as before. Each test fails if
the line it defends is removed."""

from __future__ import annotations

import json
import sqlite3
from pathlib import Path
from typing import Any

import pytest

import demand_testkit
import drafting_testkit
from jobs import job_measures as runner_measures, limits as limits_mod
from jobs.demand.run import DemandRun
from jobs.drafting.run import CAP_OVER_FIRM, DraftingRun
from jobs_testkit import PRICING
from workspace_broker import job_measures as jm
from workspace_broker.drafting_ledger import DraftingLedger
from workspace_broker.tests import test_drafting_ledger as dr

CHECKER = Path(__file__).resolve().parents[3] / "templates" / "drafting" / "drafting_gate_check.py"
DRAFT_HELD = "limit: drafting_allowance_per_cycle: this cycle's drafting jobs are used"
DEMAND_HELD = "demand_allowance_per_cycle: this cycle's demands are used"


@pytest.fixture(autouse=True)
def _checker(monkeypatch):
    monkeypatch.setenv("SMD_DRAFTING_GATE_CHECK", str(CHECKER))


@pytest.fixture
def pricing(tmp_path):
    p = tmp_path / "pricing.json"
    p.write_text(json.dumps(PRICING), encoding="utf-8")
    return p


def _proceed(monkeypatch, job_dir: Path, on: bool) -> None:
    """The child as the daemon starts it (``jobs.job_measures.child_env``): its limits kept, and lifted
    only when the queue file carried the seat's ``limits: proceed``."""
    monkeypatch.setenv(limits_mod.FILE_ENV, str(job_dir / runner_measures.KEPT))
    if on:
        monkeypatch.setenv(limits_mod.LIFT_ENV, limits_mod.LIFT)
    else:
        monkeypatch.delenv(limits_mod.LIFT_ENV, raising=False)


def _drafting(tmp_path: Path, pricing: Path, monkeypatch, *, on: bool, **doc) -> tuple[DraftingRun, Any, Any]:
    inputs = tmp_path / "inputs"
    drafting_testkit.make_inputs(inputs)
    jd = drafting_testkit.make_job(tmp_path / "job")
    _proceed(monkeypatch, jd, on=on)  # before the run is made: its limits read the child's variables
    job = json.loads((jd / "job.json").read_text())
    (jd / "job.json").write_text(json.dumps({**job, **doc}))
    client, seat = drafting_testkit.ScriptedClient(), drafting_testkit.seat_with(drafting_testkit.standard_docs())
    run = DraftingRun(jd, inputs_dir=str(inputs), pricing=str(pricing), seat_factory=lambda: seat, client=client,
                      log=lambda _m: None, readback_pause=0.0)  # fmt: skip
    return run, client, seat


def _queued_past_the_count(tmp_path: Path, monkeypatch) -> tuple[str, str]:
    """The broker's half: under the setting the second draft of a one-draft cycle is queued, with the
    count as it stood on its row (``drafting_ledger.submit``)."""
    monkeypatch.setattr(jm, "lifted", lambda path=None: True)
    db = str(tmp_path / "audit.db")
    ledger = DraftingLedger(db, tmp_path / "queue")
    ledger.submit(dr._env(), allowance=1)
    other = {"id": dr.LIBRARY, "number": "900202"}
    return db, ledger.submit(dr._env(matter=other, request_ref="<CB9x8y7z@mail.firm.example>"), allowance=1)


def _row(db: str, job_id: str) -> dict:
    conn = sqlite3.connect(db)
    conn.row_factory = sqlite3.Row
    try:
        return dict(conn.execute("SELECT * FROM drafting_jobs WHERE id = ?", (job_id,)).fetchone())
    finally:
        conn.close()


def test_a_draft_past_the_cycles_count_runs_on_a_seat_set_to_proceed_and_its_row_keeps_the_crossing(
    tmp_path, pricing, monkeypatch
):
    db, job_id = _queued_past_the_count(tmp_path, monkeypatch)
    run, client, _seat = _drafting(tmp_path, pricing, monkeypatch, on=True, allowance_remaining=0)
    v = run.run()
    assert not (v.reason or "").startswith(DRAFT_HELD), v.reason
    assert v.outcome == "delivered", v.reason
    assert client.calls  # it went on to the paid stages
    # The daemon's record at the turn's end (``jobs.job_measures.send``) merged onto the queued row: the
    # count the job went past is still there, and the seat's read derives it.
    _measures, kept = runner_measures.measured(run.job.job_dir)
    conn = sqlite3.connect(db)
    with conn:
        assert jm.write(conn, "drafting", job_id, None, kept)
    conn.close()
    limits = json.loads(_row(db, job_id)["limits_json"])
    assert limits["count_allowance"] == 1 and limits["count_used"] == 1
    assert jm.over({"limits": limits, "cents": 0, "pages": None})["count_over"] == 1


def test_without_the_setting_a_draft_past_the_count_still_holds_before_anything_is_paid(tmp_path, pricing, monkeypatch):
    run, client, seat = _drafting(tmp_path, pricing, monkeypatch, on=False, allowance_remaining=0)
    v = run.run()
    assert v.outcome == "failed" and v.stage == "drafting_allowance_per_cycle"
    assert v.reason.startswith(DRAFT_HELD) and client.calls == [] and seat.sent == [] and v.dollars == 0


def test_a_demand_past_the_cycles_count_runs_on_a_seat_set_to_proceed(tmp_path, pricing, monkeypatch):
    v, client = _demand(tmp_path, pricing, monkeypatch, on=True)
    assert not (v.reason or "").startswith(DEMAND_HELD), v.reason
    assert v.outcome == "delivered", v.reason
    assert client.calls


def test_without_the_setting_a_demand_past_the_count_still_holds(tmp_path, pricing, monkeypatch):
    v, client = _demand(tmp_path, pricing, monkeypatch, on=False)
    assert v.outcome == "failed" and v.stage == "demand_allowance_per_cycle"
    assert v.reason.startswith(DEMAND_HELD) and client.calls == []


def _demand(tmp_path: Path, pricing: Path, monkeypatch, *, on: bool):
    jd = tmp_path / "job"
    jd.mkdir()
    (jd / "job.json").write_text(json.dumps({**demand_testkit.job_doc(), "allowance_remaining": 0}))
    demand_testkit.make_inputs(tmp_path / "inputs")
    _proceed(monkeypatch, jd, on=on)
    client, seat = demand_testkit.ScriptedClient(), demand_testkit.seat_with(demand_testkit.standard_docs())
    run = DemandRun(jd, inputs_dir=str(tmp_path / "inputs"), pricing=str(pricing), seat_factory=lambda: seat,
                    client=client, log=lambda _m: None, readback_pause=0.0, vendor_factory=lambda: None)  # fmt: skip
    return run.run(), client


def test_smds_job_cap_above_the_firms_never_refuses_a_job_on_a_seat_set_to_proceed(tmp_path, pricing, monkeypatch):
    """SMD's cap only lowers the firm's, so one above it is refused (``CAP_OVER_FIRM``). Under the setting
    no cap binds, so refusing the job for one is the cap stopping it: it runs, and keeps the firm's cap
    as the cap it stood under."""
    run, _client, _seat = _drafting(tmp_path, pricing, monkeypatch, on=True, cap_cents=10_001)
    v = run.run()
    assert (v.reason or "") != f"limit: {CAP_OVER_FIRM}"
    assert v.outcome == "delivered", v.reason
    assert runner_measures.measured(run.job.job_dir)[1]["cap_cents"] == 10_000


def test_without_the_setting_smds_cap_above_the_firms_is_still_refused(tmp_path, pricing, monkeypatch):
    run, client, _seat = _drafting(tmp_path, pricing, monkeypatch, on=False, cap_cents=10_001)
    v = run.run()
    assert v.outcome == "failed" and v.reason == f"limit: {CAP_OVER_FIRM}" and client.calls == []
