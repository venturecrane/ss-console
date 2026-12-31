"""Words that stay as they are spelled, whatever the rename tools do: each is kept on a task's file, on its row or in
a digest by one release and read by the next, or compared for equality by a second program.

A saved document is answered after a restart by what the release before it left (2026-12-31), so one of these said
another way would leave a filed document unanswered, or refuse the workspace's own confirm of it."""

from __future__ import annotations

import importlib
from pathlib import Path
from types import ModuleType

import pytest

REPO = Path(__file__).resolve().parents[3]
RUNNER, BROKER = "operator/runners/tasks/tasks/", "operator/workspace_broker/"
CHRONOLOGY = RUNNER + "medchron/deliver_by_smd.py"
KEPT = {
    RUNNER + "workspace_take.py": [
        '": the firm\'s workspace could not finish it"', '"closed"', '"ended_too_long_ago_to_answer"', '"workrunner"',
        '"workrunner: taken by the firm\'s workspace ({key})"', '"kind-hold.json"', '"lane-hold.json"', '"debit_now"',
        'f"wake_lost:{LATE}"',
    ],
    RUNNER + "task_state.py": ['"daemon.json"', '"unreadable"', '"wake_lost"'],
    RUNNER + "workspace_write.py": ['WRITING, WRITTEN = "writing", "written"'],
    RUNNER + "negotiation/enter_apply.py": ['"gave_way"', '"workrunner_delivery"', '"workrunner: entering the offers"', "; a later slot waits for it"],
    BROKER + "negotiation_ledger.py": ["workrunner: entering the offers", "; a later slot waits for it"],
    CHRONOLOGY: ['"delivery_to_finish"', '"proof": p["proof"], "state": p["state"]', '        "job": ', 'digest({"job": '],
}  # fmt: skip


@pytest.fixture
def tool(monkeypatch: pytest.MonkeyPatch) -> ModuleType:
    monkeypatch.syspath_prepend(str(REPO / "scripts/rename"))
    return importlib.import_module("settled_text")


@pytest.mark.parametrize("name", sorted(KEPT))
def test_a_kept_word_is_there_and_the_rename_leaves_it(tool: ModuleType, name: str) -> None:
    text = (REPO / name).read_text(encoding="utf-8")
    assert [word for word in KEPT[name] if word not in text] == []
    assert tool.follow(text, name) == text
