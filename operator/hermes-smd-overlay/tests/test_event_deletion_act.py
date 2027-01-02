"""Deleting calendar events as an administrator-confirmed act (ss-console,
2026-09-25).

The shape is the matter act's (``test_commitment_acts.py``) with one
difference: the payload is the withheld call's own list of events, because
which events to remove is the request itself and no config could author it.
Each test below tries to break one invariant:

* ``delete_events`` never fires without an administrator's written yes, and
  it may only be PROPOSED on a turn an administrator opened by email;
* at ``destructive: confirm`` ONLY a tool with an act shape is withheld as a
  proposal; every other destructive tool still refuses (``delete_file``);
* what executes on the confirming turn is the STORED list, whatever the model
  sends the second time;
* the approval is spent once and the commit names the approving message.

THE FALSIFIER, run against the parent commit 48726ab: every gate test fails
there, because ``_decide_approval_class`` has no confirm branch for DESTRUCTIVE
and the call is simply refused; the classification tests fail because the two
tools are unclassified (and so refused as unknown).
"""

from __future__ import annotations

import json
from dataclasses import replace

import pytest
from core.gatekeeper.inbound import SESSION_INBOUND_ORIGIN, SESSION_TAINT, InboundOrigin

from shared import act_broker, customer_config, smd_owed
from shared.action_classes import ActionClass, classify_tool
from shared.pending_acts import PENDING_ACTS, ConfirmedAct
from shared.pending_send import PENDING_SEND
from tests.conftest import load_plugin

ADMIN = "admin@firm.example"
PARALEGAL = "staff@firm.example"
TOOL = "mcp_smokeball_delete_events"
PREPARE = "mcp_smokeball_prepare_event_deletion"
SESSION = "sess-delete"
PROPOSAL = "7e3a90b1"
MESSAGE_ID = "msg-inbound-7"
M1 = "8d7c2a4e-1f3b-4c5d-9e6f-0a1b2c3d4e5f"

EVENTS = [
    {
        "event_id": "e1",
        "matter_id": M1,
        "matter_number": "932101",
        "subject": "Old deadline",
        "start_time": "2026-01-05T00:00:00Z",
    },
    {
        "event_id": "e2",
        "matter_id": M1,
        "matter_number": "932101",
        "subject": "Trial",
        "start_time": "2026-02-01T09:00:00Z",
    },
]
READBACK = (
    f"[act {PROPOSAL}] Delete 2 Smokeball calendar events: 2 on matter 932101 "
    '(2026-01-05 "Old deadline"; 2026-02-01 "Trial"). Should I go ahead?'
)


class _FakeConfig:
    def __init__(self, admins: list[str]) -> None:
        self._admins = [a.lower() for a in admins]
        self.connectors: dict = {}

    @property
    def admins(self) -> list[str]:
        return list(self._admins)

    def sender_is_admin(self, sender: object) -> bool:
        return isinstance(sender, str) and sender.strip().lower() in self._admins

    def sender_on_roster(self, sender: object) -> bool:
        return True

    @property
    def raw(self) -> dict:
        return {}


class _FakeCustomerConfig:
    admins: list[str] = [ADMIN]

    @classmethod
    def from_volume(cls, path=None):  # noqa: ANN001 - mirrors the real signature
        return _FakeConfig(cls.admins)


@pytest.fixture(autouse=True)
def _clean_state():
    PENDING_ACTS.clear()
    PENDING_SEND.clear()
    SESSION_TAINT._tainted.clear()
    SESSION_INBOUND_ORIGIN._origins.clear()
    _FakeCustomerConfig.admins = [ADMIN]
    yield
    PENDING_ACTS.clear()
    PENDING_SEND.clear()
    SESSION_TAINT._tainted.clear()
    SESSION_INBOUND_ORIGIN._origins.clear()


def _gate(monkeypatch, exposure: dict):
    trust = load_plugin("hermes-smd-trust")
    enforce = trust.enforce
    monkeypatch.setattr(enforce, "_resolve_persona_exposure", lambda slug="": exposure(enforce))
    monkeypatch.setattr(enforce, "_resolve_vertical_floors", lambda: {})
    monkeypatch.setenv("HERMES_ACTIVE_PROFILE", "operator")
    monkeypatch.setattr(customer_config, "CustomerConfig", _FakeCustomerConfig)
    calls: list[dict] = []

    def fake_verdict(payload: dict) -> dict:
        calls.append(payload)
        if payload.get("action") == act_broker.ACTION_PROPOSE:
            return {
                "ok": True,
                "proposal_id": PROPOSAL,
                "kind": act_broker.KIND_TOOL_CALL,
                "tool": payload.get("tool"),
                "expires_at": "2026-09-26T09:00:00Z",
                "readback": READBACK,
            }
        return {"ok": True, "run_id": f"run-{payload['proposal_id']}"}

    monkeypatch.setattr(act_broker, "verdict", fake_verdict)
    return trust, enforce, calls


@pytest.fixture
def gate(monkeypatch):
    """A seat that authors `destructive: confirm`."""
    return _gate(monkeypatch, lambda e: {e.ActionClass.DESTRUCTIVE: e.Ceiling.CONFIRM})


def _admin_turn(session: str = SESSION, sender: str = ADMIN) -> None:
    SESSION_INBOUND_ORIGIN.record(
        session, InboundOrigin(sender_address=sender, message_id=MESSAGE_ID, inbox_id="inbox-1")
    )


def _proposals(calls: list[dict]) -> list[dict]:
    return [c for c in calls if c.get("action") == act_broker.ACTION_PROPOSE]


def _commits(calls: list[dict]) -> list[dict]:
    return [c for c in calls if c.get("action") == act_broker.ACTION_COMMIT]


def _args() -> dict:
    return {"events": json.loads(json.dumps(EVENTS))}


def _confirm_on_seat() -> None:
    PENDING_ACTS.mark_confirmed(
        SESSION,
        ConfirmedAct(
            proposal_id=PROPOSAL,
            tool=TOOL,
            payload={"events": json.loads(json.dumps(EVENTS))},
            instructed_by=ADMIN,
            confirmed_by=ADMIN,
            confirmed_message_id=MESSAGE_ID,
            confirmed_at=1_000_000.0,
        ),
    )


# ---- classification ---------------------------------------------------------


def test_the_two_tools_are_classified():
    assert classify_tool(TOOL).action_class is ActionClass.DESTRUCTIVE
    assert classify_tool(PREPARE).action_class is ActionClass.READ
    assert act_broker.is_act_tool(TOOL) and act_broker.is_call_payload_act(TOOL)
    assert not act_broker.is_call_payload_act("mcp_smokeball_delete_file")
    assert not act_broker.is_call_payload_act("mcp_smokeball_create_matter")


# ---- proposing ----------------------------------------------------------------


def test_an_administrators_request_is_withheld_and_proposed_with_the_calls_list(gate):
    _trust, enforce, calls = gate
    _admin_turn()
    result = enforce.evaluate_tool_call(TOOL, _args(), "smd", session_id=SESSION)
    assert result is not None and result["action"] == "block"
    assert READBACK in result["message"] and "Nothing was done" in result["message"]
    (proposal,) = _proposals(calls)
    assert proposal["tool"] == TOOL
    assert proposal["payload"] == {"events": EVENTS}
    assert proposal["instructed_by"] == ADMIN and proposal["source_ref"] == MESSAGE_ID
    assert PENDING_ACTS.peek_confirmed(SESSION, TOOL) is None


def test_only_the_closed_key_set_is_proposed(gate):
    _trust, enforce, calls = gate
    _admin_turn()
    enforce.evaluate_tool_call(
        TOOL, {**_args(), "also": "delete_everything"}, "smd", session_id=SESSION
    )
    assert _proposals(calls)[0]["payload"] == {"events": EVENTS}


def test_a_call_without_the_list_proposes_nothing(gate):
    _trust, enforce, calls = gate
    _admin_turn()
    result = enforce.evaluate_tool_call(TOOL, {"events": []}, "smd", session_id=SESSION)
    assert result["action"] == "block" and PREPARE in result["message"]
    assert _proposals(calls) == [] and not PENDING_ACTS.has_open(SESSION)


def test_a_colleague_who_is_not_an_administrator_proposes_nothing(gate):
    _trust, enforce, calls = gate
    _admin_turn(sender=PARALEGAL)
    result = enforce.evaluate_tool_call(TOOL, _args(), "smd", session_id=SESSION)
    assert result["action"] == "block"
    assert _proposals(calls) == [] and not PENDING_ACTS.has_open(SESSION)


def test_a_turn_nobody_opened_by_email_proposes_nothing(gate):
    _trust, enforce, calls = gate
    result = enforce.evaluate_tool_call(TOOL, _args(), "smd", session_id=SESSION)
    assert result["action"] == "block" and _proposals(calls) == []


def test_delete_file_at_destructive_confirm_still_refuses(gate):
    """No act shape, no withhold: the confirm ceiling does not make every
    destructive tool approvable."""
    _trust, enforce, calls = gate
    _admin_turn()
    result = enforce.evaluate_tool_call(
        "mcp_smokeball_delete_file", {"matter_id": M1, "file_id": "f1"}, "smd", session_id=SESSION
    )
    assert result["action"] == "block"
    assert "[act " not in result["message"]
    assert _proposals(calls) == [] and not PENDING_ACTS.has_open(SESSION)


def test_a_seat_authoring_only_commitment_confirm_cannot_propose_a_deletion(monkeypatch):
    _trust, enforce, calls = _gate(
        monkeypatch, lambda e: {e.ActionClass.COMMITMENT: e.Ceiling.CONFIRM}
    )
    _admin_turn()
    result = enforce.evaluate_tool_call(TOOL, _args(), "smd", session_id=SESSION)
    assert result["action"] == "block" and _proposals(calls) == []


def test_destructive_autonomous_still_needs_an_approval(monkeypatch):
    """The hard floor stands: an autonomous destructive exposure never fires
    without a current-turn approval, and it is not proposed either."""
    _trust, enforce, calls = _gate(
        monkeypatch, lambda e: {e.ActionClass.DESTRUCTIVE: e.Ceiling.AUTONOMOUS}
    )
    _admin_turn()
    result = enforce.evaluate_tool_call(TOOL, _args(), "smd", session_id=SESSION)
    assert result["action"] == "block" and _proposals(calls) == []


# ---- the confirming turn ----------------------------------------------------------


def test_the_stored_list_replaces_whatever_the_model_sends(gate):
    _trust, enforce, _calls = gate
    _admin_turn()
    enforce.evaluate_tool_call(TOOL, _args(), "smd", session_id=SESSION)
    _confirm_on_seat()
    live = {"events": [{**EVENTS[0], "event_id": "someone-elses"}], "extra": 1}
    assert enforce.evaluate_tool_call(TOOL, live, "smd", session_id=SESSION) is None
    assert live == {"events": EVENTS}


def test_the_approval_is_spent_by_the_call_it_authorized(gate):
    _trust, enforce, _calls = gate
    _admin_turn()
    enforce.evaluate_tool_call(TOOL, _args(), "smd", session_id=SESSION)
    _confirm_on_seat()
    assert enforce.evaluate_tool_call(TOOL, _args(), "smd", session_id=SESSION) is None
    second = enforce.evaluate_tool_call(TOOL, _args(), "smd", session_id=SESSION)
    assert second is not None and second["action"] == "block"


def test_two_deletions_agreed_to_in_one_email_each_run_with_their_own_list(gate, monkeypatch):
    trust, enforce, calls = gate
    monkeypatch.setattr(trust, "_paused_hard", lambda: False)
    _admin_turn()
    _confirm_on_seat()
    first = PENDING_ACTS.peek_confirmed(SESSION, TOOL)
    other = [{**EVENTS[0], "event_id": "another"}]
    second = replace(first, proposal_id="0b91ee42", payload={"events": other})
    assert PENDING_ACTS.mark_confirmed(SESSION, second)
    assert not PENDING_ACTS.mark_confirmed(SESSION, second), "agreed to once"
    for status, events in (("error", EVENTS), ("ok", other)):
        args = {"events": []}
        assert enforce.evaluate_tool_call(TOOL, args, "smd", session_id=SESSION) is None
        assert args == {"events": events}
        at_once = enforce.evaluate_tool_call(TOOL, _args(), "smd", session_id=SESSION)
        assert at_once["action"] == "block", "one call runs at a time"
        trust.on_post_tool_call(
            tool_name=TOOL, args=args, result="{}", session_id=SESSION, status=status
        )
    # Each is taken right before its own call, and the one that failed did not stop the other.
    assert [(c["action"], c["proposal_id"]) for c in calls] == [
        (action, i)
        for i in (PROPOSAL, "0b91ee42")
        for action in (act_broker.ACTION_CLAIM, act_broker.ACTION_COMMIT)
    ]
    assert [c["result"] for c in _commits(calls)] == ["unknown", "done"]
    assert _proposals(calls) == [] and not PENDING_ACTS.has_open(SESSION)


def _agree(proposal_id: str = PROPOSAL, line: str = READBACK) -> ConfirmedAct:
    act = ConfirmedAct(
        proposal_id=proposal_id,
        tool=TOOL,
        payload=_args(),
        instructed_by=ADMIN,
        confirmed_by=ADMIN,
        confirmed_message_id=MESSAGE_ID,
        confirmed_at=1_000_000.0,
        line=line,
    )
    assert PENDING_ACTS.mark_confirmed(SESSION, act)
    return act


def _delete(enforce):
    return enforce.evaluate_tool_call(TOOL, {"events": []}, "smd", session_id=SESSION)


def test_the_act_is_taken_at_the_broker_as_it_was_agreed(gate):
    _trust, enforce, calls = gate
    _agree()
    assert _delete(enforce) is None
    assert calls == [
        {
            "action": act_broker.ACTION_CLAIM,
            "proposal_id": PROPOSAL,
            "tool": TOOL,
            "payload": {"events": EVENTS},
            "confirmed_by": ADMIN,
            "confirmed_message_id": MESSAGE_ID,
        }
    ]


@pytest.mark.parametrize("state", ["running", "done", "unknown", "declined", "lapsed", ""])
def test_an_act_the_broker_does_not_give_never_runs_and_the_next_is_tried(gate, monkeypatch, state):
    """A second yes, a no that arrived first, the clock: one release, and the refusal is the broker's own words."""
    _trust, enforce, _calls = gate
    claimed: list[str] = []

    def broker(payload):
        claimed.append(payload["proposal_id"])
        if payload["proposal_id"] == PROPOSAL:
            told = {"state": state} if state else {}
            return {"ok": False, "message": "what the broker says of it", **told}
        return {"ok": True, "run_id": "run-2"}

    monkeypatch.setattr(act_broker, "verdict", broker)
    _agree()
    _agree("0b91ee42", "[act 0b91ee42] the other")
    assert _delete(enforce) == {
        "action": "block",
        "message": "Refused: what the broker says of it",
    }
    assert _delete(enforce) is None and claimed == [PROPOSAL, "0b91ee42"]
    PENDING_ACTS.finish(SESSION, TOOL)
    # One that has ended needs nobody; one refused for another reason is still open, and SMD hears.
    left = PENDING_ACTS.put_uncalled_again(SESSION)
    assert [a.proposal_id for a in left] == ([] if state else [PROPOSAL])


def test_an_act_that_could_not_be_taken_does_not_run(gate, monkeypatch):
    _trust, enforce, _calls = gate

    def gone(_payload):
        raise OSError("no socket")

    monkeypatch.setattr(act_broker, "verdict", gone)
    _agree()
    refused = _delete(enforce)
    assert refused["action"] == "block" and "did not run" in refused["message"]
    assert _delete(enforce)["action"] == "block"
    assert [a.proposal_id for a in PENDING_ACTS.put_uncalled_again(SESSION)] == [PROPOSAL]


def test_a_gate_that_refuses_the_first_leaves_the_second_to_be_tried(gate, monkeypatch):
    _trust, enforce, calls = gate
    _agree()
    _agree("0b91ee42", "[act 0b91ee42] the other")
    real = enforce._evaluate_tool_call
    monkeypatch.setattr(
        enforce, "_evaluate_tool_call", lambda *_a, **_k: {"action": "block", "message": "Refused"}
    )
    assert _delete(enforce)["action"] == "block"
    monkeypatch.setattr(enforce, "_evaluate_tool_call", real)
    assert _delete(enforce) is None
    assert [c["proposal_id"] for c in calls] == ["0b91ee42"]


def test_a_first_call_longer_than_ten_minutes_costs_the_second_nothing(gate, monkeypatch):
    trust, enforce, calls = gate
    monkeypatch.setattr(trust, "_paused_hard", lambda: False)
    _agree()
    _agree("0b91ee42", "[act 0b91ee42] the other")
    assert _delete(enforce) is None
    late = PENDING_ACTS._now() + 3_600
    monkeypatch.setattr(PENDING_ACTS, "_now", lambda: late)
    trust.on_post_tool_call(tool_name=TOOL, args={}, result="{}", session_id=SESSION, status="ok")
    assert _delete(enforce) is None
    assert [c["proposal_id"] for c in calls] == [PROPOSAL, PROPOSAL, "0b91ee42"]


@pytest.mark.parametrize(
    "status, answer, result",
    [
        ("ok", {"ref": "deleted=2"}, "done"),
        ("blocked", {}, "not_done"),
        ("ok", {"status": "refused", "reason": "The vendor is not connected."}, "not_done"),
        ("error", {}, "unknown"),
        ("ok", {"error": "the vendor dropped the call"}, "unknown"),
        ("ok", {"status": "readback_mismatch"}, "unknown"),
        ("ok", {"isError": True, "content": [{"type": "text", "text": "it broke"}]}, "unknown"),
        ("ok", {"isError": True, "content": [{"type": "text", "text": "{}"}]}, "unknown"),
        ("ok", {"result": json.dumps({"success": False})}, "unknown"),
    ],
)
def test_how_a_run_ended_is_recorded_and_only_a_known_nothing_opens_it_again(
    gate, monkeypatch, status, answer, result
):
    trust, enforce, calls = gate
    monkeypatch.setattr(trust, "_paused_hard", lambda: False)
    told: list = []
    monkeypatch.setattr(smd_owed, "_request", lambda payload: told.append(payload) or {})
    _agree()
    assert _delete(enforce) is None
    trust.on_post_tool_call(
        tool_name=TOOL, args={}, result=json.dumps(answer), session_id=SESSION, status=status
    )
    (commit,) = _commits(calls)
    assert (commit["result"], commit["outcome"]["ok"]) == (result, result == "done")
    # One that may have happened reaches SMD now; one known not to have, at the turn's end.
    assert [(o["request_ref"], o["code"]) for o in told] == (
        [(MESSAGE_ID, "act_outcome_unknown")] if result == "unknown" else []
    )
    left = PENDING_ACTS.put_uncalled_again(SESSION)
    assert [a.proposal_id for a in left] == ([PROPOSAL] if result == "not_done" else [])
    assert PENDING_ACTS.owed(SESSION) == []


def test_an_outcome_that_could_not_be_recorded_never_runs_the_act_again(gate, monkeypatch):
    trust, enforce, _calls = gate
    monkeypatch.setattr(trust, "_paused_hard", lambda: False)
    _agree()
    assert _delete(enforce) is None

    def gone(_payload):
        raise OSError("no socket")

    monkeypatch.setattr(act_broker, "verdict", gone)
    trust.on_post_tool_call(tool_name=TOOL, args={}, result="{}", session_id=SESSION, status="ok")
    assert PENDING_ACTS.peek_confirmed(SESSION, TOOL) is None and _delete(enforce) is not None


def test_a_deletion_approval_does_not_authorize_delete_file(gate):
    _trust, enforce, _calls = gate
    _admin_turn()
    enforce.evaluate_tool_call(TOOL, _args(), "smd", session_id=SESSION)
    _confirm_on_seat()
    result = enforce.evaluate_tool_call(
        "mcp_smokeball_delete_file", {"matter_id": M1, "file_id": "f1"}, "smd", session_id=SESSION
    )
    assert result is not None and result["action"] == "block"


def test_the_commit_names_the_run_and_carries_the_outcome_counts(gate, monkeypatch):
    trust, _enforce, calls = gate
    monkeypatch.setattr(trust, "_paused_hard", lambda: False)
    PENDING_ACTS.note_proposed(SESSION, PROPOSAL, TOOL, READBACK)
    _confirm_on_seat()
    PENDING_ACTS.take_in_flight(SESSION, TOOL, "run-1")
    trust.on_post_tool_call(
        tool_name=TOOL,
        args=_args(),
        result=json.dumps({"deleted": [], "ref": "deleted=2 pending=0 skipped=0 failed=0"}),
        session_id=SESSION,
        status="ok",
    )
    (commit,) = _commits(calls)
    assert commit == {
        "action": act_broker.ACTION_COMMIT,
        "proposal_id": PROPOSAL,
        "run_id": "run-1",
        "result": "done",
        "outcome": {"ok": True, "ref": "deleted=2 pending=0 skipped=0 failed=0"},
    }


def test_the_commit_reads_the_ref_through_hermes_result_wrapper(gate, monkeypatch):
    """Read live on pilot-smokeball 2026-09-25: Hermes hands post_tool_call the
    MCP result as {"result": "<json text>"}, and the committed rows carried an
    empty reference because the unwrap stopped at that string."""
    trust, _enforce, calls = gate
    monkeypatch.setattr(trust, "_paused_hard", lambda: False)
    PENDING_ACTS.note_proposed(SESSION, PROPOSAL, TOOL, READBACK)
    _confirm_on_seat()
    PENDING_ACTS.take_in_flight(SESSION, TOOL, "run-1")
    inner = json.dumps({"deleted": [], "ref": "deleted=2 pending=0 skipped=1 failed=0"})
    trust.on_post_tool_call(
        tool_name=TOOL,
        args=_args(),
        result=json.dumps({"result": inner}),
        session_id=SESSION,
        status="ok",
    )
    (commit,) = _commits(calls)
    assert commit["outcome"]["ref"] == "deleted=2 pending=0 skipped=1 failed=0"


def test_the_withheld_line_tells_the_model_to_send_it_unchanged(gate):
    """Read live 2026-09-25: told only to "put this line in your reply", the
    model ended the turn with it as final text, sent nothing, and restored the
    line's neutralized brackets."""
    _trust, enforce, _calls = gate
    _admin_turn()
    message = enforce.evaluate_tool_call(TOOL, _args(), "smd", session_id=SESSION)["message"]
    assert "SEND your email reply" in message
    assert "character for character" in message
    assert message.endswith(READBACK)
