"""What the seat says about a standing rule, and that nothing about one is listed,
confirmed or read back: a "yes" to a read-back sent before rules applied at once
gets one fixed sentence and SMD keeps the record. The rule tool itself is
``test_stated_rules.py``; an open act winning over an old rule is
``test_establishment_confirm.py``.

The setting ``logic_in_code.rules_by_hand`` is still in seats' files and read by
nothing, so the fixture takes a mode and every mode behaves the same.
"""

from __future__ import annotations

import pytest

from shared import rules_by_hand, smd_owed
from shared.inbound import SESSION_INBOUND_ORIGIN, SESSION_TAINT, InboundOrigin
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
        mod._READBACK_OWED.clear()
        SESSION_INBOUND_ORIGIN._origins.clear()
        SESSION_TAINT._tainted.clear()
        email_arrived(InboundOrigin(sender_address=SENDER, message_id=MSG, inbox_id="op@x"))
        SESSION_INBOUND_ORIGIN.note_turn_prompt(SESSION, MSG)
        open_email(SESSION, MSG)
        return mod, state

    yield make
    SESSION_TAINT._tainted.clear()


def test_the_one_acknowledgment_promises_nothing_later_and_asks_nothing():
    """Captain, 2026-12-02 ("we need to not be so robotic"): a stated rule is
    acknowledged once, in plain words, and asks for no yes. Since 2026-12-08 it is
    said for a stated rule only once the rule is in force (test_stated_rules.py).
    FALSIFIER: the old sentence ("Got it. I'll confirm in this thread once that's in
    place.") fails here."""
    say = rules_by_hand.SAY
    assert say == "Got it, we'll do it that way from now on."
    lowered = say.lower()
    assert "?" not in say
    for promise in (
        "confirm",
        "once",
        "in place",
        "let you know",
        "get back",
        "reply",
        "i'll",
        "will",
    ):
        assert promise not in lowered, promise
    for note in (rules_by_hand.REPLY_NOTE, rules_by_hand.NUDGE):
        assert "will confirm" not in note and "confirm it with the person" not in note


@pytest.mark.parametrize("mode", ["enforce", "observe", None])
def test_a_rule_is_never_submitted_and_never_listed(seat, mode):
    mod, state = seat(mode)
    args = {"scope": "person", "person": SENDER, "proposal_id": IDS[0]}
    verdict = mod.on_pre_tool_call(tool_name=mod.TOOL_SUBMIT, session_id=SESSION, args=args)
    assert verdict and verdict["action"] == "block"
    assert "establish_pending" not in mod.ESTABLISH_TOOLS
    assert state["broker"] == []


@pytest.mark.parametrize("mode", ["enforce", None])
@pytest.mark.parametrize("message", [f"[rule {IDS[0]}] yes and [rule {IDS[1]}] yes", "yes"])
def test_a_yes_over_seven_open_rules_confirms_nothing_and_is_owed_once(seat, mode, message):
    mod, state = seat(mode)
    context = mod.on_pre_llm_call(session_id=SESSION, sender_id=SENDER, user_message=message)[
        "context"
    ]
    assert {p["action"] for p in state["broker"]} <= {"establish_pending", "rule_undo_list"}
    assert not any(pid in context for pid in IDS)
    assert "[rule" not in context and "Reply yes" not in context
    assert rules_by_hand.SAY in context
    assert len(state["owed"]) == 1 and state["owed"][0]["detail"].startswith("reply about a rule")


@pytest.mark.parametrize(
    "rows, message, noted",
    [
        ([], f"what became of [rule {IDS[0]}]?", True),
        ([], "yes", False),
        ([{"kind": "rule"}], "yes", True),
        ([{"kind": "rule"}, {"kind": "tool_call"}], "yes", False),
        ([{"kind": "tool_call"}], f"yes [rule {IDS[0]}]", False),
        ([{"kind": "ops_request"}], "yes", False),
        ([{"kind": "rule"}], f"yes [act {IDS[0]}]", False),
        ([{"kind": "rule"}], "Please draft the letter.", False),
        ([{"kind": "rule"}], None, False),
    ],
)
def test_which_emails_the_old_read_back_note_answers(seat, rows, message, noted):
    """An open act always wins: this note never takes a yes that act could read."""
    seat(None)
    assert (rules_by_hand.reply_for(SESSION, message, lambda: rows) is not None) is noted


@pytest.mark.parametrize("state_name", ["lapsed", "declined", "committed"])
def test_an_old_rule_row_ends_with_no_letter(seat, monkeypatch, state_name):
    mod, _ = seat(None)
    sent: list = []
    monkeypatch.setattr(mod.rule_dispatch, "notify_act_lapsed", lambda **k: sent.append(k))
    monkeypatch.setattr(mod.rule_dispatch, "notify_ops_outcome", lambda **k: sent.append(k))
    row = {**_row(IDS[0]), "state": state_name}
    assert mod._dispatch_outcome_letter(kind=state_name, row=row) is True
    assert sent == [] and not mod._reportable_outcome(row)
