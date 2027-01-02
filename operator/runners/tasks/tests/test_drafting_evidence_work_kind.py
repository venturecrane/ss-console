"""The ledger path's settings and cost estimate (``evidence_config``): the schema
refuses a class the ledger path may not draft, digest is the default, and the
estimator reads every rate card. No network, no spend; every name is invented.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from drafting_testkit import (
    make_inputs,
)
from tasks.drafting import evidence_config, firm as firm_mod

CHECKER = Path(__file__).resolve().parents[3] / "templates" / "drafting" / "drafting_gate_check.py"


@pytest.fixture(autouse=True)
def _checker(monkeypatch):
    monkeypatch.setenv("SMD_DRAFTING_GATE_CHECK", str(CHECKER))


@pytest.mark.parametrize(
    "body, problem",
    [
        ({"mode": "ledger", "classes": ["discovery_set"]}, "cannot draft on the ledger path"),
        ({"mode": "ledger", "classes": ["memo"]}, "cannot draft on the ledger path"),
        ({"mode": "fast"}, "evidence.mode: expected one of"),
        ({"mode": "ledger", "page_window": 0}, "evidence.page_window"),
        ({"mode": "ledger", "extra": 1}, "evidence.extra: unknown key"),
        ({"mode": "ledger", "prompts": {"extract": "evidence/nope.md"}}, "is not pinned in inputs"),
    ],
)
def test_the_schema_refuses_what_the_ledger_path_may_not_draft(tmp_path, body, problem):
    inputs = make_inputs(tmp_path / "in", evidence=body)
    with pytest.raises(firm_mod.DraftingConfigError) as e:
        firm_mod.load(inputs)
    assert problem in str(e.value)


def test_an_evidence_section_naming_a_known_class_validates():
    assert evidence_config.validate({"mode": "digest", "classes": ["discovery_set"]}, firm_mod.CLASSES) == []


OPERATOR = Path(__file__).resolve().parents[3]


def test_the_runners_pricing_loader_refuses_the_two_other_card_shapes():
    from tasks import budget

    for card in (
        OPERATOR / "templates" / "drafting" / "rate-card.json",
        OPERATOR / "hermes-smd-overlay" / "shared" / "anthropic_pricing.json",
    ):
        with pytest.raises(budget.BudgetError):
            budget.Pricing.load(card)
