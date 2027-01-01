"""A task request the broker passed straight to the firm's workspace at intake (workspace_broker/task_intake.py):
every kind's submit tool says nothing about it to the firm (``say: "none"``), and no kind's wording that a task was
queued reaches the reply. Every value is invented."""

from __future__ import annotations

import json

import pytest

from tests.conftest import load_plugin
from tests.test_demand_tools import MATTER, _clear, _Client, _email


@pytest.fixture
def demand(monkeypatch):
    mod = load_plugin("hermes-smd-tasks").demand
    client = _Client()
    monkeypatch.setattr(mod, "TasksBrokerClient", lambda: client)
    _clear()
    yield mod, client
    _clear()


HANDED = {
    "ok": True,
    "accepted": False,
    "code": "handed_to_workspace",
    "handed_to_workspace": True,
    "smd_told": False,
}


def test_the_demand_tool_says_nothing_about_a_request_passed_to_the_workspace(
    demand, monkeypatch
) -> None:
    """FALSIFIER: drop ``handed`` from demand_task_submit and the turn relays a refusal reason."""
    mod, client = demand
    monkeypatch.setattr(client, "demand_submit", lambda envelope: dict(HANDED))
    _email()
    out = json.loads(mod.demand_task_submit(dict(MATTER)))
    assert (
        out["say"] == "none" and out["reason"] == "handed_to_workspace" and out["accepted"] is False
    )
    assert "queued" not in json.dumps(out)


def test_any_other_answer_is_not_read_as_handed(demand) -> None:
    mod, _client = demand
    assert mod.handed({"ok": True, "accepted": False, "reason": "x"}) is None
    assert mod.handed({"ok": True, "accepted": True, "task_id": "J"}) is None
    assert mod.handed({"handed_to_workspace": "true"}) is None


def test_the_drafting_tool_says_none_on_the_handed_code() -> None:
    drafting = load_plugin("hermes-smd-tasks").drafting
    assert drafting.refusal_say("handed_to_workspace", "memo", "9999-INV") == drafting.SAY_NONE


@pytest.mark.parametrize("work_kind", ["medchron", "demand", "drafting", "records", "litigation"])
def test_every_request_work_kind_is_silent_on_the_same_handed_answer(
    work_kind, monkeypatch
) -> None:
    """One broker answer, one meaning, whichever kind of work asked. FALSIFIER: a kind of work that reads it as a
    refusal relays a reason to the asker (records, until 2026-12-25)."""
    out = _answered(work_kind, HANDED, monkeypatch)
    assert out["accepted"] is False and out["say"] == "none", (work_kind, out)


@pytest.mark.parametrize("work_kind", ["medchron", "demand", "drafting", "records", "litigation"])
def test_work_the_broker_gave_smd_is_never_said_refused(work_kind, monkeypatch) -> None:
    """``with_smd``: silence, or drafting's own acknowledgment of work SMD owes. Not recorded, it is neither."""
    theirs = {"ok": True, "accepted": False, "code": "with_smd", "smd_told": True}
    out = _answered(work_kind, theirs, monkeypatch)
    if work_kind == "drafting":
        assert out["say"].startswith("Received.")
    else:
        assert (out["say"], out["reason"]) == ("none", "with_smd")
    lost = _answered(work_kind, {**theirs, "smd_told": False}, monkeypatch)
    assert lost.get("reason") != "with_smd" and not str(lost.get("say")).startswith("Received.")


def _answered(work_kind, answer, monkeypatch) -> dict:
    from tests.test_task_intake_envelopes import ORIGIN, _work_kinds

    plugin = load_plugin("hermes-smd-tasks")
    module, tool, args = _work_kinds(plugin)[work_kind]
    client = type(
        "C",
        (),
        dict.fromkeys(
            ("submit", "demand_submit", "drafting_submit", "records_submit", "litigation_submit"),
            lambda _self, _envelope: dict(answer),
        ),
    )()
    for mod in (plugin, plugin.demand, plugin.drafting, plugin.records, plugin.litigation):
        monkeypatch.setattr(mod, "TasksBrokerClient", lambda: client, raising=False)
        monkeypatch.setattr(mod, "_origin", lambda *_a, **_k: ORIGIN, raising=False)
    return json.loads(getattr(module, tool)(dict(args), session_id="mail-turn-handed"))
