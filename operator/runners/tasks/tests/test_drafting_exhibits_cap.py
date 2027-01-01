"""The exhibit task cap (Captain, 2026-12-02): a task that builds exhibits runs
under the firm's ``response_scope.exhibits.job_cap_usd`` in place of
``budget.per_job_cap_usd``; the responses' spend counts inside it, so the
rule is "this task's cap is the exhibit cap", never an amount on top. Every
other task keeps the ordinary cap. Checked with the real ``limits.Limits``;
every figure is invented."""

from __future__ import annotations

import copy
import json
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

import exhibits_build_kit as K
from tasks.drafting import exhibit_plan as xp, exhibit_reads as R, exhibit_stage as S, firm, response_cost
from tasks.limits import LimitHold, Limits

ORDINARY = 10.0


@pytest.fixture(autouse=True)
def _proven(monkeypatch):
    monkeypatch.setattr(S, "proven", lambda run_dir=None: True)


def _firm(cap: Any = None, build: bool = True) -> dict[str, Any]:
    body = K.firm(build=build)
    if cap is not None:
        body["response_scope"]["exhibits"][xp.TASK_CAP] = cap
    return body


def _run(m: K.Matter, tmp_path: Path, body: dict[str, Any], cap_cents: int | None = None) -> Any:
    task_dir = tmp_path / "job"
    task_dir.mkdir(exist_ok=True)
    logs: list[str] = []
    limits = Limits(cap_usd=ORDINARY, monthly_budget_usd=750.0, usd_per_scanned_page=0.012, usd_per_audit_claim=0.0)
    return SimpleNamespace(
        data=m.data, firm=SimpleNamespace(data=body, model=lambda _s: "claude-sonnet-5-5"), log=logs.append,
        logs=logs, task=SimpleNamespace(matter_id="m-1", task_dir=task_dir, cap_cents=cap_cents),
        _json=lambda _name: K.FACTS, budget=SimpleNamespace(refresh=lambda: 0.0, cap_usd=ORDINARY),
        pricing=None, limits=limits, doorway=None,
    )  # fmt: skip


def _priced(monkeypatch, usd: float) -> None:
    """The exhibits' price, fixed: the cap is what is under test, not the count."""
    monkeypatch.setattr(R, "price", lambda *a, **k: {"pages": {"reads": 1, "looks": 0},
                                                      "parts": {"reads": usd, "looks": 0.0}, "usd": usd})  # fmt: skip


def _price(tmp_path, monkeypatch, *, responses: float, exhibits: float, cap: Any = None, build: bool = True,
           cap_cents: int | None = None):  # fmt: skip
    _priced(monkeypatch, exhibits)
    m = K.make(tmp_path, K.main_files())
    est = {"usd": responses, "parts": {}, "per_job_cap_usd": ORDINARY}
    (m.data / response_cost.FILE).write_text(json.dumps(est))
    run = _run(m, tmp_path, _firm(cap, build), cap_cents)
    return m, run, S.price(run, est, K.PLAN)


def test_a_12_usd_exhibit_task_runs_under_a_25_cap(tmp_path, monkeypatch):
    """FALSIFIER: without the exhibit cap the task's 12 USD is over its 10 (next test)."""
    m, run, priced = _price(tmp_path, monkeypatch, responses=2.0, exhibits=10.0, cap=25)
    assert priced is not None and priced[S.CAP_FIELD] == 25.0 and S.held(m.data) is None, run.logs
    assert run.limits.cap_usd == 25.0 and run.budget.cap_usd == 25.0
    est = json.loads((m.data / response_cost.FILE).read_text())
    assert est["usd"] == 12.0 and est["per_job_cap_usd"] == 25.0 and est["over_cap"] is False
    # The estimate's check, then every paid call's, read the same cap.
    run.limits.check_before_paid(projected_usd=12.0, spent_usd=0.0, stage="the first paid stage")
    run.limits.check_each_call(24.9, "the exhibits")
    with pytest.raises(LimitHold) as h:
        run.limits.check_each_call(25.0, "the responses")
    assert h.value.setting == "per_job_cap_usd"
    # A later process of the task (a restart, a release pause) reads it back.
    again = _run(m, tmp_path, _firm(25))
    S.resume_cap(again)
    assert again.limits.cap_usd == 25.0 and again.budget.cap_usd == 25.0


def test_exhibits_held_after_the_cap_was_raised_keep_the_exhibit_cap(tmp_path, monkeypatch):
    """What the readings spent is inside the exhibit cap: falling back to the
    ordinary cap could stop the responses over the exhibits' spend, and the firm
    would get nothing (lead, 2026-12-02). A restart agrees."""
    m, run, priced = _price(tmp_path, monkeypatch, responses=2.0, exhibits=10.0, cap=25)
    assert priced is not None and run.limits.cap_usd == 25.0

    def stopped(*_a, **_k):
        raise S.Held("over the cap before the looks (14.00 USD for the exhibits; per_job_cap_usd)")

    monkeypatch.setattr(S, "_readings", stopped)
    assert S.stage(run, K.PLAN) is None and S.held(m.data)
    assert run.limits.cap_usd == 25.0 and json.loads((m.data / S.PRICE).read_text())["task_cap_usd"] == 25.0
    again = _run(m, tmp_path, _firm(25))
    S.resume_cap(again)
    assert again.limits.cap_usd == 25.0


def test_a_12_usd_exhibit_task_holds_its_exhibits_under_no_exhibit_cap(tmp_path, monkeypatch):
    m, run, priced = _price(tmp_path, monkeypatch, responses=2.0, exhibits=10.0)
    assert (
        priced is None
        and S.held(m.data) == "exhibit_hold: over the cap before spend (10.00 USD for the exhibits; per_job_cap_usd)"
    )
    assert run.limits.cap_usd == ORDINARY and S.CAP_FIELD not in json.loads((m.data / S.PRICE).read_text())


def test_a_task_with_no_exhibits_to_build_at_12_usd_still_holds_at_10(tmp_path, monkeypatch):
    """The firm authored the exhibit cap, but this task builds none (the switch off)."""
    m, run, priced = _price(tmp_path, monkeypatch, responses=12.0, exhibits=1.0, cap=25, build=False)
    assert priced is None and run.limits.cap_usd == ORDINARY and not (m.data / S.PRICE).exists()
    S.resume_cap(run)
    assert run.limits.cap_usd == ORDINARY
    with pytest.raises(LimitHold, match="^per_job_cap_usd: "):
        run.limits.check_before_paid(projected_usd=12.0, spent_usd=0.0, stage="the first paid stage")


def test_a_26_usd_exhibit_task_holds_before_spend_under_a_25_cap(tmp_path, monkeypatch):
    m, run, priced = _price(tmp_path, monkeypatch, responses=2.0, exhibits=24.0, cap=25)
    assert priced is None and S.held(m.data).startswith("exhibit_hold: over the cap before spend (24.00 USD")
    assert run.limits.cap_usd == ORDINARY and S.CAP_FIELD not in json.loads((m.data / S.PRICE).read_text())
    S.resume_cap(_run(m, tmp_path, _firm(25)))  # nothing to read back: the ordinary cap stays


def test_a_cap_smd_set_for_the_task_is_never_raised_by_the_exhibit_cap(tmp_path, monkeypatch):
    """SMD's per-task cap (root's ``cap_cents``) governs; the exhibits fit under it or hold."""
    m, run, priced = _price(tmp_path, monkeypatch, responses=2.0, exhibits=10.0, cap=25, cap_cents=800)
    assert priced is None and run.limits.cap_usd == ORDINARY and S.held(m.data)


@pytest.mark.parametrize("bad", [0, -1, True, "25", None, [25]])
def test_the_exhibit_cap_is_a_number_above_zero(bad):
    body = {**K.TABLE, xp.TASK_CAP: bad}
    assert any(xp.TASK_CAP in e for e in xp.validate(body, ("medical_records",))), bad
    assert xp.task_cap({"response_scope": {"exhibits": body}}) is None


def test_absent_the_exhibit_cap_is_the_ordinary_cap_and_it_validates_when_authored():
    assert xp.task_cap(_firm()) is None and xp.task_cap(_firm(25)) == 25.0
    assert not [e for e in xp.validate({**K.TABLE, xp.TASK_CAP: 25}, ("medical_records",)) if xp.TASK_CAP in e]


def test_the_exhibit_cap_is_never_above_the_monthly_budget():
    over, under = ({**copy.deepcopy(_firm(cap)), "inputs": {}} for cap in (800, 25))
    msg = "response_scope.exhibits.job_cap_usd: must be <= budget.monthly_budget_usd"
    assert msg in firm.validate(over) and msg not in firm.validate(under)


def test_the_exhibit_cap_never_lowers_the_ordinary_cap():
    """The kit's ordinary cap is 100: an exhibit cap below it is refused (release review 2026-12-02)."""
    low, ok = ({**copy.deepcopy(_firm(cap)), "inputs": {}} for cap in (50, 100))
    msg = "response_scope.exhibits.job_cap_usd: must be >= budget.per_job_cap_usd"
    assert msg in firm.validate(low) and msg not in firm.validate(ok)
