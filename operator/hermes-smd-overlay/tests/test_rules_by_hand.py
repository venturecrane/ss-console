"""What the seat says about a standing rule, and that nothing about one is listed,
confirmed or read back: a "yes" to a read-back sent before rules applied at once
gets one fixed sentence and SMD keeps the record. The rule tool itself is
``test_stated_rules.py``; an open act winning over an old rule is
``test_establishment_confirm.py``.

The setting ``logic_in_code.rules_by_hand`` may still be in a seat's file and is read by
nothing, so the fixture takes a mode and every mode behaves the same.
"""

from __future__ import annotations

import pytest

from shared import smd_owed
from shared.inbound import SESSION_INBOUND_ORIGIN, SESSION_TAINT, InboundOrigin
from shared.pending_acts import PENDING_ACTS
from tests.conftest import load_plugin
from tests.email_turn import email_arrived, open_email

SENDER = "pat@example-firm.test"
SESSION = "sess-rbh"
MSG = "<m-rbh-1@example-firm.test>"
IDS = ("a1b2c3d4", "b2c3d4e5", "c3d4e5f6", "d4e5f6a7", "e5f6a7b8", "f6a7b8c9", "0a1b2c3d")


class _Config:
    connectors: dict = {}
    admins = [SENDER]

    def sender_is_admin(self, sender):
        return str(sender).strip().lower() == SENDER

    def sender_on_roster(self, sender):
        return True


class _CustomerConfig:
    @classmethod
    def from_volume(cls, path=None):
        return _Config()


def _row(pid):
    return {
        "proposal_id": pid,
        "kind": "rule",
        "state": "open",
        "scope": "person",
        "subject": {"person": SENDER},
        "text": f"Lead every memo with the answer ({pid}).",
        "readback": f"[rule {pid}] Lead every memo with the answer.",
        "instructed_by": SENDER,
    }


@pytest.fixture
def seat(monkeypatch, tmp_path):
    def make(mode):
        cfg = tmp_path / "customer.yaml"
        cfg.write_text(f"logic_in_code:\n  rules_by_hand: {mode}\n" if mode else "customer_id: x\n")
        monkeypatch.setenv("SMD_CUSTOMER_YAML_PATH", str(cfg))
        mod = load_plugin("hermes-smd-establishment")
        state: dict = {"broker": [], "owed": [], "owed_ok": True}

        def broker(payload):
            state["broker"].append(payload)
            if payload.get("action") == "establish_pending":
                return {"ok": True, "pending": [_row(p) for p in IDS]}
            return {"ok": True, "proposal_id": "9f9f9f9f", "readback": "[rule 9f9f9f9f] x"}

        def owed(payload):
            state["owed"].append(payload)
            return {"ok": True, "smd_told": state["owed_ok"]}

        monkeypatch.setattr(mod, "_broker_request", broker)
        monkeypatch.setattr(smd_owed, "_request", owed)
        monkeypatch.setattr(mod, "CustomerConfig", _CustomerConfig)
        # No reply plugin on this seat, whatever an earlier test loaded.
        monkeypatch.setenv("SMD_ADMIN_POSSESSION_DB_PATH", str(tmp_path / "possession.db"))
        mod._ADMIN_STASH.clear()
        PENDING_ACTS.clear()
        SESSION_INBOUND_ORIGIN._origins.clear()
        SESSION_TAINT._tainted.clear()
        email_arrived(InboundOrigin(sender_address=SENDER, message_id=MSG, inbox_id="op@x"))
        SESSION_INBOUND_ORIGIN.note_turn_prompt(SESSION, MSG)
        open_email(SESSION, MSG)
        return mod, state

    yield make
    SESSION_TAINT._tainted.clear()


@pytest.mark.parametrize("mode", ["enforce", "observe", None])
def test_a_rule_is_never_submitted_and_never_listed(seat, mode):
    mod, state = seat(mode)
    args = {"scope": "person", "person": SENDER, "proposal_id": IDS[0]}
    verdict = mod.on_pre_tool_call(tool_name=mod.TOOL_SUBMIT, session_id=SESSION, args=args)
    assert verdict and verdict["action"] == "block"
    assert "establish_pending" not in mod.ESTABLISH_TOOLS
    assert state["broker"] == []


@pytest.mark.parametrize("message", [f"[rule {IDS[0]}] yes and [rule {IDS[1]}] yes", "yes"])
def test_a_yes_to_an_old_rule_read_back_is_an_ordinary_email(seat, message):
    """Even a listing that still held old rule rows says nothing about them."""
    mod, state = seat(None)
    out = mod.on_pre_llm_call(session_id=SESSION, sender_id=SENDER, user_message=message)
    assert {p["action"] for p in state["broker"]} <= {"establish_pending", "rule_undo_list"}
    assert not any(pid in out["context"] for pid in IDS)
    assert state["owed"] == []


@pytest.mark.parametrize("state_name", ["lapsed", "declined", "committed"])
def test_an_old_rule_row_ends_with_no_letter(seat, monkeypatch, state_name):
    mod, _ = seat(None)
    sent: list = []
    monkeypatch.setattr(mod.rule_dispatch, "notify_ops_outcome", lambda **k: sent.append(k))
    row = {**_row(IDS[0]), "state": state_name}
    assert mod._dispatch_outcome_letter(kind=state_name, row=row) is True
    assert sent == [] and not mod._reportable_outcome(row)
