"""A job request the broker passed straight to the firm's workspace at intake (workspace_broker/job_intake.py):
every lane's submit tool says nothing about it to the firm (``say: "none"``), and no lane wording that a job was
queued reaches the reply. Every value is invented."""

from __future__ import annotations

import json

import pytest

from tests.test_demand_tools import MATTER, _clear, _Client, _email


@pytest.fixture
def demand(monkeypatch):
    from tests.conftest import load_plugin

    mod = load_plugin("hermes-smd-lanes").demand
    client = _Client()
    monkeypatch.setattr(mod, "JobsBrokerClient", lambda: client)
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
    """FALSIFIER: drop ``handed`` from demand_job_submit and the turn relays a refusal reason."""
    mod, client = demand
    monkeypatch.setattr(client, "demand_submit", lambda envelope: dict(HANDED))
    _email()
    out = json.loads(mod.demand_job_submit(dict(MATTER)))
    assert (
        out["say"] == "none" and out["reason"] == "handed_to_workspace" and out["accepted"] is False
    )
    assert "queued" not in json.dumps(out)


def test_any_other_answer_is_not_read_as_handed(demand) -> None:
    mod, _client = demand
    assert mod.handed({"ok": True, "accepted": False, "reason": "x"}) is None
    assert mod.handed({"ok": True, "accepted": True, "job_id": "J"}) is None
    assert mod.handed({"handed_to_workspace": "true"}) is None


def test_the_drafting_tool_says_none_on_the_handed_code() -> None:
    from tests.conftest import load_plugin

    drafting = load_plugin("hermes-smd-lanes").drafting
    assert drafting.refusal_say("handed_to_workspace", "memo", "9999-INV") == drafting.SAY_NONE
