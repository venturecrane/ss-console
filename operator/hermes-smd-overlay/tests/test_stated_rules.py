"""A firm administrator's written rule is recorded and in force in the same turn (Captain, 2026-12-08),
on a ``rules_by_hand: enforce`` seat. Made-up firm, people and rules throughout.

FALSIFIER: on the parent commit ``establish_propose`` wrote only a ``rule_stated`` owed item (which pages
nobody) and returned "Got it, we'll do it that way from now on." with no rule recorded.
"""

from __future__ import annotations

import json

import pytest

from shared import heartbeat, rules_by_hand, smd_owed, stated_rules, turn_says
from tests.test_rules_by_hand import MSG, SENDER, SESSION, seat  # noqa: F401 - the fixture

#: A made-up firm's drafting request that also states three standing rules (the shape of 2026-12-08).
REQUEST = (
    "Please prepare RFAs, RFPDs and special interrogatories for the Rowan matter.\n\n"
    "For special interrogatories, never duplicate the form interrogatories.\n"
    "Always ask about EDR data: whether it exists, was downloaded, what it says, who has it, "
    "and whether it was destroyed.\n"
    "Always ask about crash-avoidance system data, conversations with other drivers, and "
    "conversations with law enforcement.\n\nThanks,\nPat"
)
RULES = (
    "never duplicate the form interrogatories",
    "Always ask about EDR data: whether it exists, was downloaded, what it says, who has it, and "
    "whether it was destroyed.",
    "Always ask about crash-avoidance system data, conversations with other drivers, and "
    "conversations with law enforcement.",
)
SUBJECT = {"output_class": "work_product", "property": "voice", "doc_kinds": ["discovery_set"]}


@pytest.fixture
def stated(seat, monkeypatch):  # noqa: F811
    mod, state = seat("enforce")
    state.update(stated=None, status={"ok": True, "result": {"status": "installed"}})
    asked: list = []

    def broker(payload):
        asked.append(payload)
        if payload["action"] == stated_rules.VERB:
            return state["stated"] or {
                "ok": True,
                "accepted": True,
                "proposal_id": "9f9f9f9f",
                "run_id": "r-1",
            }
        if payload["action"] == stated_rules.VERB_STATUS:
            return state["status"]
        return {"ok": True}

    monkeypatch.setattr(mod, "_broker_request", broker)
    monkeypatch.setattr(stated_rules, "POLL_DELAYS", (0.0, 0.0))
    state["asked"] = asked
    return mod, state


def _say(mod, quote, admin=True, **args):
    mod.on_pre_llm_call(session_id=SESSION, sender_id=SENDER, user_message=REQUEST)
    mod._ADMIN_STASH[SESSION]["is_admin"] = admin
    base = {"scope": "firm_adjust", "subject": SUBJECT, "text": "Paraphrase.", "quote": quote,
            "instructed_by": "someone-else@example-firm.test", "source_ref": "model-said"}  # fmt: skip
    return json.loads(mod._propose({**base, **args}, session_id=SESSION))


def _records(state):
    return [p for p in state["asked"] if p["action"] == stated_rules.VERB]


def test_an_administrators_rule_is_recorded_and_installed_before_the_sentence(stated):
    mod, state = stated
    answers = [_say(mod, rule) for rule in RULES]
    sent = _records(state)
    assert [p["text"] for p in sent] == [" ".join(r.split()) for r in RULES], (
        "their words, not the model's"
    )
    for p in sent:
        assert p["sender"] == SENDER, "the verified sender, never the model's"
        assert p["message_id"] == MSG and p["subject"]["doc_kinds"] == ["discovery_set"]
    assert answers == [{"say": rules_by_hand.SAY}] * 3
    assert [p["run_id"] for p in state["asked"] if p["action"] == stated_rules.VERB_STATUS] == [
        "r-1"
    ] * 3
    assert state["owed"] == [], "in force: SMD is told nothing"


def test_the_sentence_waits_for_the_install(stated):
    """FALSIFIER: said on the record alone, a rule not yet in the wording store is promised."""
    mod, state = stated
    state["status"] = {"ok": True}  # the intake has not answered within the window
    out = _say(mod, RULES[1])
    assert out["say"] == "none" and out["forbid"] == {"promise": True}
    [owed] = state["owed"]
    assert owed["kind"] == smd_owed.KIND_RULE_UNRECORDED and "not installed" in owed["detail"]


def test_a_rule_the_store_already_holds_is_said_without_waiting(stated):
    mod, state = stated
    state["stated"] = {
        "ok": True,
        "accepted": True,
        "already_recorded": True,
        "proposal_id": "9f",
        "installed_at": 1,
    }
    assert _say(mod, RULES[0]) == {"say": rules_by_hand.SAY}
    assert not [p for p in state["asked"] if p["action"] == stated_rules.VERB_STATUS]


def test_anyone_but_an_administrator_records_nothing_and_promises_nothing(stated):
    mod, state = stated
    out = _say(mod, RULES[0], admin=False)
    assert out["say"] == "none" and out["forbid"] == {"promise": True}
    assert (
        "administrators" in out["instruction"]
        and "call establish_propose again" not in out["instruction"]
    )
    assert _records(state) == [] and state["owed"] == [], "not a failure: SMD is not told"


def test_a_refusal_that_is_not_a_failure_tells_smd_nothing(stated):
    mod, state = stated
    state["stated"] = {
        "ok": True,
        "accepted": False,
        "technical": False,
        "reason": "that email is a forward",
    }
    out = _say(mod, RULES[1])
    assert out["say"] == "none" and "forward" in out["instruction"] and state["owed"] == []


@pytest.mark.parametrize(
    "answer",
    [
        {"ok": True, "accepted": False, "technical": True, "reason": "the store cannot be read"},
        {"ok": False, "error": "internal"},
        OSError("socket gone"),
    ],
)
def test_only_a_failed_write_pages_smd_and_the_reply_promises_nothing(stated, answer):
    mod, state = stated
    if isinstance(answer, Exception):
        state["asked"].clear()
        mod._broker_request = lambda payload: (_ for _ in ()).throw(answer)
    else:
        state["stated"] = answer
    out = _say(mod, RULES[1])
    assert out["say"] == "none" and out["forbid"] == {"promise": True}
    assert "SMD" not in out["instruction"]
    [owed] = state["owed"]
    # A paging kind: the silent rule_stated item sat unseen on 2026-12-08. rule_owed_close closes it by
    # this prefix once the rule from that email installs.
    assert (
        owed["kind"] == smd_owed.KIND_RULE_UNRECORDED
        and owed["kind"] not in heartbeat.SMD_TASK_KINDS
    )
    assert owed["detail"].startswith("rule stated;") and "send them nothing" in owed["detail"]


def test_a_quote_that_is_not_their_words_is_never_recorded(stated):
    mod, state = stated
    out = _say(mod, "Always ask about the weather on the day of the crash.")
    assert out["say"] == "none" and "call establish_propose again" in out["instruction"]
    assert _records(state) == [] and state["owed"] == []
    assert _say(mod, None)["say"] == "none" and _records(state) == []


def test_the_kinds_are_cut_to_their_words_and_filled_from_them(stated, monkeypatch):
    mod, state = stated
    _say(mod, RULES[0], subject={**SUBJECT, "doc_kinds": ["memo"]})  # the email names no memo
    _say(mod, RULES[0], subject={"output_class": "work_product", "property": "voice"})
    assert [p["subject"].get("doc_kinds") for p in _records(state)] == [["discovery_set"]] * 2
    monkeypatch.setattr(
        mod.wording_rules, "switched_on", lambda: True
    )  # the reach gate refuses outright
    state["asked"].clear()
    out = _say(mod, RULES[0], subject={**SUBJECT, "doc_kinds": ["memo"]})
    assert out["say"] == "none" and _records(state) == []


def test_a_personal_rule_is_not_recorded(stated):
    mod, state = stated
    assert _say(mod, RULES[1], scope="person")["say"] == "none"
    assert _records(state) == [] and state["owed"] == []


def test_a_reply_on_an_unrecorded_rule_may_not_promise_later_work():
    blocks = (turn_says.PROMISE_ENTRY,)
    good = "Hi Pat,\n\nThe sets are started.\n\nThanks,"
    assert turn_says.block_problem(blocks, good) == ""
    for promise in (
        "We'll do it that way from now on.",
        "Going forward we will ask about EDR data.",
    ):
        problem = turn_says.block_problem(blocks, f"{good}\n\n{promise}")
        assert problem.startswith("must not promise how later work will be done"), promise
    # The seat's own sentence, registered because the rule was recorded, goes out.
    assert (
        turn_says.block_problem((rules_by_hand.SAY,), f"Hi,\n\n{rules_by_hand.SAY}\n\nThanks,")
        == ""
    )
