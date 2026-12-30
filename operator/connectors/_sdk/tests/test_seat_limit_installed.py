"""The seat's limit is read where only the SDK and what it declares are installed, as every connector's venv is built.
CI runs these tests in such a venv. Every value is invented."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from operator_connector_sdk import seat_limit


@pytest.fixture
def settings(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    for name in ("HERMES_ACTIVE_PROFILE", "SMD_ACTIVE_PERSONA", "SMD_CUSTOMER_SLUG"):
        monkeypatch.delenv(name, raising=False)
    path = tmp_path / "customer.yaml"
    monkeypatch.setenv("SMD_CUSTOMER_YAML_PATH", str(path))
    monkeypatch.setenv(seat_limit.STORE_ENV, str(tmp_path / "no-change.db"))
    return path


@pytest.mark.parametrize(
    ("level", "word"),
    [
        ("handles_it", ""),
        ("prepares_it", ""),
        ("draft_for_review", ""),
        ("autonomous", ""),
        ("refused", seat_limit.NOT_PERMITTED),
    ],
)
def test_the_limit_is_read_with_what_the_sdk_declares(settings: Path, level: str, word: str) -> None:
    """FALSIFIER: leave PyYAML undeclared, and every seat's limit reads as ``seat_limit_unread``: no save, no reply."""
    persona = {"slug": "one", "status": "active", "entitlements": {"exposure": {"internal_write": level}}}
    settings.write_text(json.dumps({"customer_id": "example-seat", "personas": [persona]}))  # JSON is YAML
    assert seat_limit.refused("internal_write") == word


def test_settings_that_are_not_there_are_unread(settings: Path) -> None:
    assert seat_limit.refused("internal_write") == seat_limit.UNREAD
