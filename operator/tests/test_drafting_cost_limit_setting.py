"""The drafting cost limit's setting has one meaning in three places: the console's validator, the seat's, and the
broker that reads it. The parity contract holds the two validators to its cases; this holds the reader to the same
cases, so a block that passed review is never one the seat cannot read. The one difference is an unknown key, which
the validators refuse and the reader passes over."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from workspace_broker import drafting_usage, medchron_ledger
from workspace_broker.cycle_window import AnchorInvalid

_CASES = [
    case
    for case in json.loads(
        (
            Path(__file__).resolve().parents[2]
            / "src/lib/operator/customer-yaml/__contract__/validator_parity_fixtures.json"
        ).read_text(encoding="utf-8")
    )["fixtures"]
    if case["name"].startswith("drafting_cost_limit_")
]
_UNKNOWN_KEY = "drafting_cost_limit_unknown_key_rejected"


def test_the_contract_has_cases_of_both_kinds() -> None:
    assert {case["expect"] for case in _CASES} == {"accept", "reject"}
    assert _UNKNOWN_KEY in {case["name"] for case in _CASES}


@pytest.mark.parametrize("case", _CASES, ids=[case["name"] for case in _CASES])
def test_the_reader_agrees_with_the_validators(case: dict[str, str], tmp_path: Path) -> None:
    path = tmp_path / "customer.yaml"
    path.write_text(case["yaml"], encoding="utf-8")
    assert _is_read(path) is (case["expect"] == "accept" or case["name"] == _UNKNOWN_KEY)


def _is_read(path: Path) -> bool:
    """Whether the broker reads both halves of the limit: the block, and the day the firm's cycle starts."""
    try:
        settings = drafting_usage.settings_from_customer_yaml(path)
        day, _from = medchron_ledger.cycle_from_customer_yaml(path)
    except (drafting_usage.LimitUnread, AnchorInvalid):
        return False
    return settings is not None and day is not None
