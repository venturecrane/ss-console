"""Every ``drafting_cost_limit`` block the two validators accept is one the broker reads, with the day the firm's
cycle starts and somebody at the firm to ask. The parity contract holds the validators to the same cases."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from workspace_broker import drafting_usage, drafting_usage_seat, medchron_ledger

_CASES = [
    case
    for case in json.loads(
        (
            Path(__file__).resolve().parents[2]
            / "src/lib/operator/customer-yaml/__contract__/validator_parity_fixtures.json"
        ).read_text(encoding="utf-8")
    )["fixtures"]
    if case["name"].startswith("drafting_cost_limit_") and case["expect"] == "accept"
]


def test_the_contract_has_accepted_cases() -> None:
    assert _CASES


@pytest.mark.parametrize("case", _CASES, ids=[case["name"] for case in _CASES])
def test_the_broker_reads_every_accepted_block(case: dict[str, str], tmp_path: Path) -> None:
    path = tmp_path / "customer.yaml"
    path.write_text(case["yaml"], encoding="utf-8")
    assert drafting_usage.settings_from_customer_yaml(path) is not None
    assert medchron_ledger.cycle_from_customer_yaml(path)[0] is not None
    assert drafting_usage_seat.administrators(path)
