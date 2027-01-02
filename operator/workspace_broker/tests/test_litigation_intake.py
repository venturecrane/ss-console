"""The litigation kind's config readers (litigation_intake.py)."""

from __future__ import annotations

import sys
from pathlib import Path


sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from workspace_broker import litigation_intake as li

REPO = Path(__file__).resolve().parents[3]


def test_recipients_are_a_scalar_list() -> None:
    assert li.scheduled_recipients({"scheduled_recipients": " A@x.example , b@x.example"}) == [
        "a@x.example",
        "b@x.example",
    ]
    assert li.scheduled_recipients({"scheduled_recipients": ["A@x.example"]}) == ["a@x.example"]
    assert li.scheduled_recipients({}) == []


def test_attorney_resolution() -> None:
    roster = {"Avery Stone": "a", "Blake Stone": "b", "Casey Ng": "c"}
    assert li.named_attorneys(["casey ng", "Avery"], roster) == ([("Avery Stone", "a"), ("Casey Ng", "c")], None)
    assert li.named_attorneys(["Stone"], roster)[1]
    assert li.named_attorneys(["Dana"], roster)[1]
    assert li.named_attorneys([], roster)[1]
    assert "is not an attorney" in li.named_attorneys(["Dana"], roster)[1]


def test_paralegal_resolution_and_roster() -> None:
    firm = {"paralegals": {" Irma Campos ": "AAA", "Payton Dildine": "b", "bad": 3}, "attorneys": {"Chris": "c"}}
    roster = li.paralegal_roster(firm)
    assert roster == {"Irma Campos": "aaa", "Payton Dildine": "b"}
    assert li.named_paralegals(["Irma's"], roster) == ([("Irma Campos", "aaa")], None)
    both = li.named_paralegals(["irma campos", "Payton"], roster)
    assert both == ([("Irma Campos", "aaa"), ("Payton Dildine", "b")], None)
    why = li.named_paralegals(["Chris"], roster)[1]
    assert why.startswith('"Chris" is not a paralegal on the firm\'s list') and why.endswith("nothing was queued")
    assert li.paralegal_roster({}) == {}


def test_budget_must_be_positive() -> None:
    assert li.monthly_budget_cents({"monthly_budget_usd": 750}) == 75000
    for bad in (0, -1, True, "750", None):
        assert li.monthly_budget_cents({"monthly_budget_usd": bad}) is None


def test_the_shipped_seat_authors_the_skill_and_leaves_the_cron_commented() -> None:
    seat = REPO / "operator/customers/ashton-price/customer.yaml"
    entry = li.skill_entry(seat)
    assert entry is not None
    assert li.initiation_allows(entry, "request") and li.initiation_allows(entry, "scheduled")
    settings = li.settings_of(entry)
    assert settings["folder_name"] == "Litigation Status"
    assert li.scheduled_recipients(settings)
    # The weekday row ships commented out: the firm's enable act is the uncomment.
    assert li.cron_row_live(seat) is False
