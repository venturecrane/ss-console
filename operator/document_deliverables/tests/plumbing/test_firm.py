"""What a firm's settings let one request cost, and whose settings they are."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from document_deliverables.plumbing import firm


@pytest.mark.parametrize("field", ["envelope.work_kind", "envelope.lane"])
def test_the_limit_is_the_firms_and_a_runs_own_only_for_the_requests_it_names(field: str) -> None:
    """The settings say the kind of work by either name, and the same request is given the same amount."""
    run = {"name": "r", "limit_usd": 300, "limit_for": {field: ["a"], "document_class": ["k"]}}
    plain, named = {"envelope": {"work_kind": "b"}}, {"envelope": {"work_kind": "a"}}
    assert firm.request_limit({}, plain) == 200
    assert firm.request_limit({"limit_usd": 50}, plain) == 50
    assert firm.request_limit({"ready_made": [run]}, named) == 300
    assert firm.request_limit({"ready_made": [run]}, plain) == firm.request_limit({"ready_made": [run]}, {}) == 200
    assert firm.request_limit({"limit_usd": 400, "ready_made": [run]}, named) == 400
    run["limit_not_for"] = {field: ["c"]}
    for work_kind, kind, usd in (("c", "k", 200), ("b", "k", 300), ("a", "", 300), ("b", "", 200)):
        assert (
            firm.request_limit({"ready_made": [run]}, {"envelope": {"work_kind": work_kind}, "document_class": kind})
            == usd
        )
    for elsewhere in ({"work_kind": "a"}, {"envelope": {"document_class": "k"}}):  # the same words in another place
        assert firm.request_limit({"ready_made": [run]}, elsewhere) == 200
    for bad in (0, -1, "9", True, float("inf"), float("nan")):
        with pytest.raises(ValueError, match="not an amount"):
            firm.request_limit({"limit_usd": bad}, plain)


def test_the_settings_are_the_firms_own(tmp_path: Path) -> None:
    at = tmp_path / "operator" / "ops-machine"
    at.mkdir(parents=True)
    spaces = {"one": {"seat_app": "hermes-one", "eight": {"limit_usd": 7}}, "two": {"seat_app": "hermes-two"}}
    (at / "workspaces.json").write_text(json.dumps({"workspaces": spaces}))
    assert firm.settings(tmp_path, "hermes-one")["limit_usd"] == 7
    assert firm.settings(tmp_path, "hermes-two") == {"repo": str(tmp_path), "seat_app": "hermes-two"}
