"""Each test's listing turns are its own. The task runner and the connector are on the path from operator/pytest.ini."""

from __future__ import annotations

import pytest


@pytest.fixture(autouse=True)
def _own_case_turns(tmp_path_factory: pytest.TempPathFactory, monkeypatch: pytest.MonkeyPatch) -> None:
    """Each test's listing turns are its own (seat/wire/case_turn.py), never this account's real ones."""
    monkeypatch.setenv("SMD_CASE_TURNS_DIR", str(tmp_path_factory.mktemp("turns")))
