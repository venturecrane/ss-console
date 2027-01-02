"""A waiting task's question answered through the runner's own signal, a workspace's switches as read, and the
declared answer of a question. Invented ids only."""

from __future__ import annotations

import json
import sqlite3
from pathlib import Path

import pytest

from document_deliverables.runs.core import intake, store
from document_deliverables.runs.core.declaration import DeclarationError, parse
from document_deliverables.runs.core.registry import Registry
from document_deliverables.runs.standins.clock import SystemClock
from document_deliverables.support import firm_answer
from document_deliverables.coordinator import seat_task

APP = "hermes-example"


def _workspaces(repo: Path, entry: object) -> Path:
    path = repo / "operator" / "ops-machine" / "workspaces.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps({"workspaces": {"x": {"seat_app": APP, "workrunner": entry}}}))
    return path


def test_a_switch_is_on_only_for_its_own_seat_and_only_when_its_entry_says_true(tmp_path: Path) -> None:
    """FALSIFIER: read any truthy value as on and "yes" switches it."""
    path = _workspaces(tmp_path, {"a_switch": True, "said_yes": "yes", "off": False})
    assert firm_answer.workrunner_switch(tmp_path, APP, "a_switch")
    assert not firm_answer.workrunner_switch(tmp_path, "hermes-other", "a_switch")
    assert not any(firm_answer.workrunner_switch(tmp_path, APP, n) for n in ("said_yes", "off", "absent"))
    for broken in ("{", "[]", json.dumps({"workspaces": {"x": {"seat_app": APP, "workrunner": ["a_switch"]}}})):
        path.write_text(broken)
        assert firm_answer.workrunner_settings(tmp_path, APP) == {}
    path.unlink()
    assert firm_answer.workrunner_settings(tmp_path, APP) == {}


def test_a_signals_key_is_the_wait_it_answers(tmp_path: Path) -> None:
    """Signalled again, it carries the same key, so the runner's next tick applies the first and no other
    (document_deliverables/runs/core/signals.py); a later question's answer has its own."""
    (tmp_path / "state").mkdir()
    st = store.Store(tmp_path / "state" / "state.db")
    intake.submit(st, Registry([seat_task.PACK_KINDS]), kind=seat_task.NEGOTIATION, inputs={"job": "01JX"},
                  routine_id="r", reply_to=None, now=SystemClock().now(), cost_cap_micros=1)  # fmt: skip
    st.conn.close()
    for value in ("the first", "the first", "said again"):
        firm_answer.signal(tmp_path, "01JX", (1, 7, "example_needed", 9e12), value, source="library")
    firm_answer.signal(tmp_path, "01JX", (1, 8, "example_needed", 9e12), "a later wait", source="library")
    db = sqlite3.connect(tmp_path / "state" / "state.db")
    try:
        rows = db.execute("SELECT payload_json, idem_key FROM signals ORDER BY id").fetchall()
    finally:
        db.close()
    assert [(json.loads(p)["wait"], json.loads(p)["value"]) for p, _k in rows][-1] == (8, "a later wait")
    keys = [k for _p, k in rows]
    assert keys == ["seat:01JX:library:7"] * (len(rows) - 1) + ["seat:01JX:library:8"]


def test_a_declared_answer_is_checked() -> None:
    base = {"kind": "k", "version": 1, "cost": {"cap_micros": 1}, "step": [{"id": "s", "mode": "code", "asks": ["q"]}]}
    with pytest.raises(DeclarationError):
        parse({**base, "questions": {"q": {"text": "t", "answer": "anything"}}})
    with pytest.raises(DeclarationError):
        parse({**base, "questions": {"q": {"text": "t", "answer": "text", "choices": ["a"]}}})
    with pytest.raises(DeclarationError):
        parse({**base, "questions": {"q": {"text": "t", "answer": "choice"}}})
