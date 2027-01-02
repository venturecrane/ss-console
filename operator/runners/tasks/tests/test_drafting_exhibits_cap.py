"""The exhibit task cap (Captain, 2026-12-02): a task that builds exhibits runs
under the firm's ``response_scope.exhibits.job_cap_usd`` in place of
``budget.per_job_cap_usd``; the responses' spend counts inside it, so the
rule is "this task's cap is the exhibit cap", never an amount on top. Every
other task keeps the ordinary cap. Checked with the real ``limits.Limits``;
every figure is invented."""

from __future__ import annotations

import copy
from typing import Any

import pytest

import exhibits_build_kit as K
from tasks.drafting import exhibit_plan as xp, firm


def _firm(cap: Any = None, build: bool = True) -> dict[str, Any]:
    body = K.firm(build=build)
    if cap is not None:
        body["response_scope"]["exhibits"][xp.TASK_CAP] = cap
    return body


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
