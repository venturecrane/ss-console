"""Asking to move a colleague's cases, and the yes that moves them (hermes-smd-tasks/staff_reassign.py).

The model passes what the email asks for with the person's words; who asked and what they wrote come from the turn's
verified email. The move itself runs only on a confirmed act, with the list the broker holds."""

from __future__ import annotations

import json

import pytest

from shared import act_broker
from shared.action_classes import ActionClass, classify_tool
from shared.pending_acts import PENDING_ACTS, ConfirmedAct
from tests.test_event_deletion_act import (  # noqa: F401 - the shared fixture and helpers
    MESSAGE_ID,
    PROPOSAL,
    SESSION,
    _admin_turn,
    _clean_state,
    _gate,
    _proposals,
)
from tests.test_litigation_tools import ADMIN, IMID, TASK, _clear, _email

MOVE = "staff_reassign_move"
ASK = "Move all of Pat Doe's cases to Dana Roe. Do not touch the Lopez matter"
ASKED = {
    "from": [{"name": "Pat Doe", "words": "all of Pat Doe's cases"}],
    "to": [{"name": "Dana Roe", "words": "to Dana Roe"}],
    "leave": [{"case": "Lopez", "words": "Do not touch the Lopez matter"}],
    "when": "now",
}
LIST = "a" * 32


@pytest.fixture
def tools(monkeypatch):
    from tests.conftest import load_plugin

    mod = load_plugin("hermes-smd-tasks").staff_reassign
    sent: list[dict] = []
    answer = {"ok": True, "accepted": True, "task_id": TASK, "state": "queued"}

    def request(_self, payload, wait=0):
        sent.append(payload)
        return dict(answer)

    monkeypatch.setenv("SMD_WORKSPACE_BROKER_SOCKET", "/nowhere.sock")
    monkeypatch.setattr(mod.TasksBrokerClient, "_request", request)
    _clear()
    yield mod, sent, answer
    _clear()


def test_the_values_go_as_read_and_the_sender_comes_from_the_email(tools) -> None:
    mod, sent, _answer = tools
    _email(text=ASK)
    out = json.loads(mod.staff_reassign({**ASKED, "keep_to": [], "other_limit_words": ""}))
    assert out["accepted"] is True and out["message"].startswith("Nothing has moved.")
    assert sent == [
        {
            "action": "staff_reassign_submit",
            "requester": ADMIN,
            "message_ref": IMID,
            "request_text": ASK,
            "asked": ASKED,
        }
    ]


def test_a_refusal_is_relayed_and_a_turn_no_email_opened_asks_for_nothing(tools) -> None:
    mod, sent, answer = tools
    assert json.loads(mod.staff_reassign(ASKED))["accepted"] is False and sent == []
    _email(text=ASK)
    answer.update(accepted=False, reason='"next month" asks for the move at a later time')
    out = json.loads(mod.staff_reassign(ASKED))
    assert out == {"accepted": False, "reason": '"next month" asks for the move at a later time'}


def test_the_schema_names_no_sender_and_offers_a_field_for_every_limit(tools) -> None:
    mod, _sent, _answer = tools
    schema = mod.TOOLS["staff_reassign"][1]
    assert not {"requester", "message_ref", "request_text", "approved"} & set(schema["properties"])
    assert {"leave", "keep_to", "other_limit_words", "when"} <= set(schema["properties"])
    assert schema["additionalProperties"] is False and schema["required"] == ["when"]
    assert set(mod.TOOLS[MOVE][1]["properties"]) == {"list"}


@pytest.fixture
def gate(monkeypatch):
    """A seat that authors `commitment: confirm`."""
    return _gate(monkeypatch, lambda e: {e.ActionClass.COMMITMENT: e.Ceiling.CONFIRM})


def test_the_ask_queues_and_the_move_is_a_commitment() -> None:
    assert classify_tool("staff_reassign").action_class is ActionClass.INTERNAL_WRITE
    assert classify_tool(MOVE).action_class is ActionClass.COMMITMENT
    assert act_broker.is_act_tool(MOVE) and act_broker.is_call_payload_act(MOVE)


def test_a_move_nobody_said_yes_to_is_refused_and_proposes_nothing(gate) -> None:
    _trust, enforce, calls = gate
    _admin_turn()
    got = enforce.evaluate_tool_call(MOVE, {"list": LIST}, "smd", session_id=SESSION)
    assert got["action"] == "block" and "nothing was moved" in got["message"]
    assert _proposals(calls) == [] and not PENDING_ACTS.has_open(SESSION)


def test_a_confirmed_move_carries_the_brokers_list_whatever_the_model_wrote(gate) -> None:
    _trust, enforce, _calls = gate
    _admin_turn()
    payload = {
        "reassign": {"approved": {"cases": ["m1"]}},
        "from": ["Pat Doe"],
        "to": "Dana Roe",
        "list": LIST,
    }
    act = ConfirmedAct(PROPOSAL, MOVE, payload, ADMIN, ADMIN, MESSAGE_ID, 1_000_000.0)
    PENDING_ACTS.mark_confirmed(SESSION, act)
    args = {"list": "b" * 32, "cases": ["m2"]}
    assert enforce.evaluate_tool_call(MOVE, args, "smd", session_id=SESSION) is None
    assert args == {"list": LIST}
