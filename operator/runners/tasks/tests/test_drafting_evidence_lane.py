"""The ledger path's settings and cost estimate (``evidence_config``): the schema
refuses a class the ledger path may not draft, digest is the default, and the
estimator reads every rate card. No network, no spend; every name is invented.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from drafting_testkit import (
    firm_data,
    make_inputs,
)
from tasks.drafting import evidence_config, firm as firm_mod

CHECKER = Path(__file__).resolve().parents[3] / "templates" / "drafting" / "drafting_gate_check.py"
#: The ledger path with no SMD pre-filing read (review_first 0 behaves as before it existed).
LEDGER = {"mode": "ledger", "review_first": 0}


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


def test_the_ledger_path_is_chosen_only_for_its_class_and_digest_is_the_default():
    assert not evidence_config.settings(firm_data(), "mediation_brief").ledger
    assert evidence_config.settings(firm_data(evidence=LEDGER), "mediation_brief").ledger
    assert not evidence_config.settings(firm_data(evidence=LEDGER), "discovery_set").ledger
    assert firm_mod.validate(firm_data(evidence={"mode": "digest", "classes": ["discovery_set"]})) == [
        "inputs: required section missing or not a map"
    ]


OPERATOR = Path(__file__).resolve().parents[3]


def test_the_estimator_reads_every_rate_card_the_tree_keeps():
    from tasks import budget
    from tasks.drafting import evidence_cost

    cards = [
        OPERATOR / "templates" / "drafting" / "rate-card.json",
        OPERATOR / "hermes-smd-overlay" / "shared" / "anthropic_pricing.json",
        OPERATOR / "adapter" / "cost_telemetry" / "anthropic_pricing.json",
    ]
    for card in cards[:2]:
        with pytest.raises(budget.BudgetError):
            budget.Pricing.load(card)  # the kind's own loader refuses these two shapes
    for card in cards:
        p = evidence_cost.load_pricing(card)
        assert p.rate_for("claude-opus-5-5").input_per_million_cents > 0, card
    # The walk-up from a checkout's own source file finds the tree's card; an installed runner (CI's
    # non-editable venv) has no adapter/ above it, which the next test covers.
    in_tree = OPERATOR / "runners" / "tasks" / "tasks" / "drafting" / "evidence_cost.py"
    assert evidence_cost.tree_pricing(in_tree) == cards[2]
    assert evidence_cost.pricing_path(str(cards[2])) == cards[2]


def test_an_installed_runner_with_no_card_asks_for_one(tmp_path, monkeypatch, capsys):
    """A venv install holds no adapter/: the default must not land inside it."""
    from tasks import budget
    from tasks.drafting import evidence_cost

    installed = tmp_path / "venv" / "lib" / "python3.13" / "site-packages" / "tasks" / "drafting" / "evidence_cost.py"
    assert evidence_cost.tree_pricing(installed) is None
    monkeypatch.setattr(budget, "PRICING_DEFAULT", str(tmp_path / "absent.json"))
    monkeypatch.delenv(budget.PRICING_ENV, raising=False)
    monkeypatch.setattr(evidence_cost, "tree_pricing", lambda start=None: None)
    with pytest.raises(evidence_cost.PricingNotFound) as e:
        evidence_cost.pricing_path(None)
    assert "--pricing" in str(e.value)
    with pytest.raises(evidence_cost.PricingNotFound):
        evidence_cost.pricing_path(str(tmp_path / "nope.json"))


def test_the_estimate_is_a_range_with_notes_and_flags_the_cap():
    from tasks.drafting import evidence_cost

    rows = [{"pages": 3600, "chars": 9_000_000, "transcribe": [], "text_path": "x"}]
    card = evidence_cost.load_pricing(OPERATOR / "adapter" / "cost_telemetry" / "anthropic_pricing.json")
    data = firm_data(evidence=LEDGER)
    est = evidence_cost.project(rows, data, card, "mediation_brief")
    assert est["chars_per_token"] == 2.0 and "notes" in est["parts"] and "audit" not in est["parts"]
    assert 0 < est["low_usd"] < est["high_usd"] == est["usd"]
    assert est["over_cap"] is (est["high_usd"] > 100.0)
    tight = {**data, "budget": {**data["budget"], "per_job_cap_usd": 1.0}}
    assert evidence_cost.project(rows, tight, card, "mediation_brief")["over_cap"] is True
    measured = evidence_cost.project(rows, data, card, "mediation_brief", chars_per_token=4.0)
    assert measured["parts"]["extract"] < est["parts"]["extract"]
