"""A rule any of the client's staff writes is recorded and in force in the same turn, and taken back the same way
(Captain, 2026-12-08 and 2026-12-27). The broker's half is
``workspace_broker/tests/test_staff_rules.py``. Made-up firm, people and rules throughout.

FALSIFIER: on the parent commit ``establish_propose`` wrote only a ``rule_stated`` owed item (which pages
nobody) and returned "Got it, we'll do it that way from now on." with no rule recorded.
"""

from __future__ import annotations

import importlib
import json

import pytest

from shared import (
    heartbeat,
    reply_could_not,
    rule_reading,
    smd_owed,
    stated_rules,
    turn_says,
    wording_rules_store,
)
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
#: The broker's sentences (rule_said.py), as a stand-in broker returns them.
SAY = 'Got it. From now on, for every discovery set, for everyone here: "x". If that\'s not what you want, just tell me.'
DONE = 'Done. "x" no longer applies.'
#: What the Operator Agent read, declared in the tool's fields.
DECLARED = {"about": "wording", "doc_kinds": ["discovery_set"], "whose": "everyone"}


@pytest.fixture
def stated(seat, monkeypatch):  # noqa: F811
    mod, state = seat()
    state.update(
        rules=[],
        undo=[{"ok": True, "accepted": True, "say": DONE}],
        stated=None,
        status={"ok": True, "result": {"status": "installed"}},
    )
    asked: list = []

    def broker(payload, timeout=None):
        asked.append(payload)
        state["timeouts"][payload["action"]] = timeout
        if payload["action"] == stated_rules.VERB:
            return state["stated"] or {
                "ok": True,
                "accepted": True,
                "proposal_id": "9f9f9f9f",
                "run_id": "r-1",
                "say": SAY,
            }
        if payload["action"] == stated_rules.VERB_STATUS:
            return state["status"]
        if payload["action"] == stated_rules.VERB_LIST:
            return {"ok": True, "rules": state["rules"]}
        if payload["action"] == stated_rules.VERB_UNDO:
            return state["undo"].pop(0) if len(state["undo"]) > 1 else state["undo"][0]
        return {"ok": True}

    monkeypatch.setattr(mod, "_broker_request", broker)
    monkeypatch.setattr(stated_rules, "POLL_DELAYS", (0.0, 0.0))
    state["asked"] = asked
    state["reads"] = [(rule_reading.SAME, [])]  # one answer a call, the last one kept
    state["read"] = []

    def read(own_text, text, declared):
        state["read"].append((text, declared))
        return state["reads"].pop(0) if len(state["reads"]) > 1 else state["reads"][0]

    monkeypatch.setattr(rule_reading, "read", read)
    return mod, state


def _again(mod, quote, **args):
    """The tool called on the turn that is open."""
    return json.loads(mod._propose({**DECLARED, "quote": quote, **args}, session_id=SESSION))


def _say(mod, quote, admin=True, message=REQUEST, **args):
    mod.on_pre_llm_call(session_id=SESSION, sender_id=SENDER, user_message=message)
    mod._ADMIN_STASH[SESSION]["is_admin"] = admin
    return _again(mod, quote, **args)


def _records(state):
    return [p for p in state["asked"] if p["action"] == stated_rules.VERB]


def test_a_stated_rule_is_recorded_and_installed_before_the_sentence(stated):
    mod, state = stated
    answers = [_say(mod, rule) for rule in RULES]
    sent = _records(state)
    assert [p["text"] for p in sent] == [[" ".join(r.split())] for r in RULES], (
        "their words, not the model's"
    )
    for p in sent:
        assert p["sender"] == SENDER, "the verified sender, never the model's"
        assert p["message_id"] == MSG and p["doc_kinds"] == ["discovery_set"]
    assert answers == [{"say": SAY}] * 3
    assert [p["run_id"] for p in state["asked"] if p["action"] == stated_rules.VERB_STATUS] == [
        "r-1"
    ] * 3
    assert state["owed"] == [], "in force: SMD is told nothing"


def test_the_sentence_waits_for_the_install(stated):
    """FALSIFIER: said on the record alone, a rule not yet in the wording store is promised."""
    mod, state = stated
    state["status"] = {"ok": True}  # the intake has not answered within the window
    out = _say(mod, RULES[1])
    assert out["say"].startswith("I haven't set this up") and out["forbid"] == {"promise": True}
    [owed] = state["owed"]
    assert owed["kind"] == smd_owed.KIND_RULE_UNRECORDED and "not installed" in owed["detail"]


def test_a_rule_the_store_already_holds_is_said_without_waiting(stated):
    mod, state = stated
    state["stated"] = {
        "ok": True,
        "accepted": True,
        "already_recorded": True,
        "proposal_id": "9f",
        "say": SAY,
    }
    assert _say(mod, RULES[0]) == {"say": SAY}
    assert not [p for p in state["asked"] if p["action"] == stated_rules.VERB_STATUS]


def test_anyone_the_seat_answers_states_a_rule(stated):
    """FALSIFIER: only an administrator's rule reached the broker; everyone else's was dropped in silence."""
    mod, state = stated
    assert _say(mod, RULES[0], admin=False) == {"say": SAY} and len(_records(state)) == 1


def test_a_rule_read_as_theirs_and_refused_tells_the_person_and_smd(stated):
    """FALSIFIER: the broker's plain no ended in silence, so the rule was lost."""
    mod, state = stated
    state["stated"] = {
        "ok": True,
        "accepted": False,
        "technical": False,
        "reason": "that email is a forward",
    }
    out = _say(mod, RULES[1])
    assert out["say"].startswith("I haven't set this up as a standing rule: \"Always ask about EDR")
    [owed] = state["owed"]
    assert owed["kind"] == smd_owed.KIND_RULE and "forward" in owed["detail"]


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
    assert out["say"].startswith("I haven't set this up") and out["forbid"] == {"promise": True}
    assert "SMD" not in out["say"]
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


@pytest.mark.parametrize(
    "declared",
    [
        {"whose": "sender"},
        {"whose": "Avery Quill", "reader": "adjuster", "about": "layout"},
        {"about": "something_else"},
        {"about": "files"},
        {"doc_kinds": []},
    ],
)
def test_what_the_agent_declares_reaches_the_broker_as_it_was_declared(stated, declared):
    """Code reads no meaning here."""
    mod, state = stated
    _say(mod, RULES[0], **declared)
    [sent] = _records(state)
    want = {**DECLARED, "reader": None, **declared}
    assert {k: sent[k] for k in want} == want


def test_how_to_work_with_the_person_goes_to_their_preferences(stated, monkeypatch):
    """FALSIFIER: "keep your replies to me short" was refused as a rule, they were told so, and SMD was owed it."""
    mod, state = stated
    short = "Keep your replies to me short."
    how = {"about": stated_rules.ABOUT_PERSON, "message": short}
    out = _say(mod, short, **how)
    assert set(out) == {"instruction"} and "record_peer_preference" in out["instruction"]
    assert _records(state) == [] and state["owed"] == [] and state["read"] == [], "nothing paid for"
    # A seat that keeps no preferences has no such tool: the broker answers, as for anything else.
    monkeypatch.setattr(stated_rules, "peer_memory_enabled", lambda: False)
    _say(mod, short, **how)
    assert len(_records(state)) == 1


OUR_EMAILS = "When you email us, start each new topic in a new paragraph."


@pytest.mark.parametrize("admin", [True, False])
def test_a_rule_for_our_emails_to_everyone_is_recorded_as_one(stated, admin):
    """FALSIFIER: the broker had no home for it, and they were told it was not set up."""
    mod, state = stated
    how = {"about": stated_rules.ABOUT_EMAILS, "doc_kinds": [], "whose": "everyone"}
    assert _say(mod, OUR_EMAILS, admin=admin, message=OUR_EMAILS, **how) == {"say": SAY}
    [sent] = _records(state)
    want = {**how, "doc_kinds": [wording_rules_store.OPERATOR_EMAILS], "text": [OUR_EMAILS]}
    assert {k: sent[k] for k in want} == want
    [(_text, declared)] = state["read"]
    shown = rule_reading.message([OUR_EMAILS], OUR_EMAILS, declared)
    assert "the Operator's emails to everyone here" in shown and "email thread" not in shown


def test_how_our_emails_to_one_person_read_is_that_persons_preference(stated):
    mod, state = stated
    short = "Keep your replies to me short."
    out = _say(mod, short, message=short, about=stated_rules.ABOUT_EMAILS, whose="sender")
    assert "record_peer_preference" in out["instruction"] and _records(state) == []


@pytest.mark.parametrize("status", ["none", "ok", "unusable"])
def test_the_turn_is_told_the_rules_for_our_emails_only_when_there_are_any(
    stated, monkeypatch, tmp_path, status
):
    """FALSIFIER: kept, and never read by the turn that writes the next reply."""
    mod, _state = stated
    monkeypatch.setenv("SMD_SPEC_DIR", str(tmp_path))
    rules = [
        {"text": OUR_EMAILS, "doc_kinds": [wording_rules_store.OPERATOR_EMAILS]},
        {"text": "Number the pages.", "doc_kinds": ["memo"]},
    ]
    store = wording_rules_store.Store(status, rules if status == "ok" else [])
    monkeypatch.setattr(wording_rules_store, "read", lambda _root: store)
    told = mod.on_pre_llm_call(session_id=SESSION, sender_id=SENDER, user_message="Thanks.")
    assert (OUR_EMAILS in told["context"]) is (status == "ok")
    assert "Number the pages." not in told["context"]


@pytest.mark.parametrize(
    "rule",
    ["No em dashes.", "No contractions.", "1. Please put the date on the right in all memos."],
)
def test_a_rule_of_any_length_reaches_the_broker(stated, rule):
    """FALSIFIER: a rule had to have twelve letters and three words to be theirs."""
    mod, state = stated
    assert _say(mod, rule, message=f"Thanks.\n\n{rule}") == {"say": SAY}
    assert [p["text"] for p in _records(state)] == [[rule]]


LIST = "Hi,\n\nPlease never:\n- open with bills\n- use bold\n\nThanks"


def test_the_pieces_are_read_joined_and_sent_in_their_order(stated):
    mod, state = stated
    pieces = ["Please never:", "use bold"]
    assert _say(mod, pieces, message=LIST) == {"say": SAY}
    [(text, declared)] = state["read"]
    assert text == "Please never: use bold" and declared["doc_kinds"] == ["discovery_set"]
    assert [p["text"] for p in _records(state)] == [pieces]


@pytest.mark.parametrize(
    "quote",
    [
        " ",
        [],
        ["Please never:", " "],
        ["use bold", "Please never:"],
        ["Please never:", "use italics"],
    ],
)
def test_a_piece_that_is_not_theirs_in_order_is_never_read_or_recorded(stated, quote):
    mod, state = stated
    out = _say(mod, quote, message=LIST)
    assert out["say"] == "none" and "call establish_propose again" in out["instruction"]
    assert _records(state) == [] and state["read"] == [] and state["owed"] == []


def test_missing_words_go_back_once_with_their_lines_and_are_then_recorded(stated):
    """FALSIFIER: "use bold", under "Please never:", was recorded as the opposite rule."""
    mod, state = stated
    state["reads"] = [(rule_reading.MISSING, ["Please never:"]), (rule_reading.SAME, [])]
    out = _say(mod, ["use bold"], message=LIST)
    assert out["say"] == "none" and "Please never:" in out["instruction"]
    assert out["forbid"] == {"promise": True} and _records(state) == []
    # The agent may never call again: SMD has the rule already, and the agent has the sentence that says so.
    assert 'I haven\'t set this up as a standing rule: "use bold".' in out["instruction"]
    [owed] = state["owed"]
    assert owed["kind"] == smd_owed.KIND_RULE and "use bold" not in owed["detail"]
    assert _again(mod, ["Please never:", "use bold"]) == {"say": SAY} and len(state["owed"]) == 1
    [sent] = _records(state)
    assert f"({sent['sent_back']})" in owed["detail"], "the item the broker closes when it installs"


@pytest.mark.parametrize("quote", [["use bold", "Please never:"], ["Please never - use bold"]])
def test_a_rule_sent_back_and_quoted_wrong_is_told_to_the_person_and_smd(stated, quote):
    """FALSIFIER: the rule had been read as theirs, and the second quote's slip ended it in silence."""
    mod, state = stated
    state["reads"] = [(rule_reading.MISSING, ["Please never:"])]
    _say(mod, ["use bold"], message=LIST)
    out = _again(mod, quote)
    assert out["say"] == 'I haven\'t set this up as a standing rule: "use bold".'
    assert _records(state) == [] and len({o["detail"] for o in state["owed"]}) == 1


def test_each_rule_of_an_email_goes_back_once_of_its_own(stated):
    mod, state = stated
    state["reads"] = [(rule_reading.MISSING, ["Please never:"])]
    assert _say(mod, ["open with bills"], message=LIST)["say"] == "none"
    assert _again(mod, ["use bold"])["say"] == "none"
    assert len({o["detail"] for o in state["owed"]}) == 2, "one item a rule"
    assert _again(mod, ["Please never:", "use bold"])["say"].startswith(
        "I haven't set this up as a standing rule"
    )


@pytest.mark.parametrize(
    ("reads", "kind"),
    [
        ([(rule_reading.MISSING, ["Please never:"])] * 2, smd_owed.KIND_RULE),
        ([(rule_reading.UNREAD, [])], smd_owed.KIND_RULE_UNRECORDED),
    ],
)
def test_a_rule_that_could_not_be_read_whole_goes_to_smd_and_the_reply_says_it_is_not_set_up(
    stated, reads, kind
):
    mod, state = stated
    state["reads"] = list(reads)
    out = _say(mod, ["use bold"], message=LIST)
    if len(reads) > 1:
        out = _again(mod, ["use bold"])
    assert out == {
        "say": 'I haven\'t set this up as a standing rule: "use bold".',
        "forbid": {"promise": True},
    }
    assert _records(state) == [] and {o["kind"] for o in state["owed"]} == {kind}
    assert len({o["detail"] for o in state["owed"]}) == 1, (
        "the broker keeps one item of the same words"
    )
    assert state["owed"][0]["detail"].startswith("rule stated;")
    blocks = (out["say"], turn_says.PROMISE_ENTRY)
    reply = f"Hi Pat,\n\n{out['say']}\n\nThanks,"
    assert turn_says.block_problem(blocks, reply) == ""
    assert not reply_could_not.stated_limit(reply) and turn_says.tier1_problem(reply, "") == ""


def test_a_one_time_ask_is_kept_for_smd_and_the_reply_says_nothing_of_rules(stated):
    mod, state = stated
    state["reads"] = [(rule_reading.NOT_A_RULE, [])]
    out = _say(mod, ["use bold"], message=LIST)
    assert out["say"] == "none" and "the request it is" in out["instruction"]
    assert out["forbid"] == {"promise": True} and _records(state) == []
    assert [o["kind"] for o in state["owed"]] == [smd_owed.KIND_RULE]


def test_every_seat_offers_the_rule_tool_and_the_undo(seat):  # noqa: F811
    """The old switch in a seat's file decides nothing. The rule tool asks for the agent's own reading."""
    mod, _state = seat()
    tools: dict = {}

    class Ctx:
        def register_tool(self, **kwargs):
            tools[kwargs["name"]] = kwargs

        def register_hook(self, *_a):
            pass

    mod.register(Ctx())
    fields = set(tools["establish_propose"]["schema"]["parameters"]["properties"])
    assert fields == {"quote", "about", "doc_kinds", "whose", "reader"}
    kinds = tools["establish_propose"]["schema"]["parameters"]["properties"]["doc_kinds"]
    assert kinds["items"]["enum"][-1] == "named_in_the_rule" in kinds["description"]
    about = tools["establish_propose"]["schema"]["parameters"]["properties"]["about"]
    assert (
        set(about["enum"]) > {"wording", "layout", "files"} and "'files': " in about["description"]
    )
    assert "establish_undo" in tools and "establish_pending" not in tools


def test_a_turn_with_no_verified_sender_records_nothing(stated):
    mod, state = stated
    out = json.loads(mod._propose({**DECLARED, "quote": RULES[0]}, session_id="sess-unknown"))
    assert out["say"] == "none" and _records(state) == [] and state["owed"] == []


def test_a_rule_the_broker_leaves_to_smd_is_owed_once_and_the_person_is_told(stated):
    mod, state = stated
    state["stated"] = {
        "ok": True, "accepted": False, "technical": False, "to_smd": True, "reason": "two kinds",
    }  # fmt: skip
    out = _say(mod, RULES[1])
    assert out["say"].startswith("I haven't set this up") and out["forbid"] == {"promise": True}
    [owed] = state["owed"]
    assert owed["kind"] == smd_owed.KIND_RULE and owed["detail"].startswith("rule stated;")


# -- taking one back -------------------------------------------------------------------------------------------

HELD = {
    "id": "9f9f9f9f",
    "text": "Always open with the total",
    "for": "demand letters",
    "whose": "yours",
}


def _undo(mod, rule_id="9f9f9f9f", quote="go back to how it was"):
    mod.on_pre_llm_call(
        session_id=SESSION, sender_id=SENDER, user_message="Never mind, go back to how it was."
    )
    tool = importlib.import_module(f"{mod.__name__}.stated_tools")
    return json.loads(tool._undo({"rule_id": rule_id, "quote": quote}, session_id=SESSION))


def _context(mod, message="Never mind, go back to how it was."):
    return mod.on_pre_llm_call(session_id=SESSION, sender_id=SENDER, user_message=message)[
        "context"
    ]


def test_the_undo_is_offered_only_when_there_is_a_rule_to_undo(stated):
    mod, state = stated
    assert "call establish_undo" not in _context(mod)
    state["rules"] = [HELD, {**HELD, "id": "0a0a0a0a", "whose": "someone_else"}]
    offer = _context(mod)
    assert '9f9f9f9f: "Always open with the total" (demand letters; theirs to undo)' in offer
    assert "0a0a0a0a" in offer and "set by someone else" in offer
    assert [p["sender"] for p in state["asked"] if p["action"] == stated_rules.VERB_LIST][
        -1
    ] == SENDER


def test_a_save_and_an_undo_are_given_the_time_their_mailbox_reads_may_take(stated):
    """FALSIFIER: give them the 15 s of any other ask, and a slow mailbox makes a rule read as not recorded while its
    save goes on (2026-12-30)."""
    mod, state = stated
    _say(mod, RULES[0])
    _undo(mod)
    for verb in (stated_rules.VERB, stated_rules.VERB_UNDO):
        assert state["timeouts"][verb] >= 5 * 15.0
    assert state["timeouts"][stated_rules.VERB_LIST] is None  # made on every turn: never slowed


def test_done_is_said_only_once_the_rule_is_gone(stated):
    mod, state = stated
    state["undo"] = [
        {"ok": True, "accepted": True, "wait": True},
        {"ok": True, "accepted": True, "say": DONE},
    ]
    assert _undo(mod) == {"say": DONE} and state["owed"] == []
    asked = [p for p in state["asked"] if p["action"] == stated_rules.VERB_UNDO]
    assert len(asked) == 2 and asked[0] == asked[1]
    assert (asked[0]["sender"], asked[0]["message_id"]) == (SENDER, MSG)


@pytest.mark.parametrize(
    "answer",
    [
        {"ok": True, "accepted": True, "wait": True},
        {"ok": True, "accepted": False, "technical": True, "reason": "ended without removing it"},
        {"ok": True, "accepted": False, "technical": True, "reason": "store unreadable"},
        {"ok": False, "error": "internal"},
    ],
)
def test_an_undo_that_did_not_happen_claims_nothing_and_tells_smd_once(stated, answer):
    mod, state = stated
    state["undo"] = [answer]
    out = _undo(mod, rule_id="")
    assert out["say"] == "none" and out["forbid"] == {"promise": True, "undone": True}
    assert "SMD" not in out["instruction"]
    [owed] = state["owed"]
    assert owed["kind"] == smd_owed.KIND_RULE_UNRECORDED and "undo it by hand" in owed["detail"]


@pytest.mark.parametrize("no_mailbox", [True, False])
def test_an_undo_left_to_smd_pages_unless_the_seat_has_no_mailbox(stated, no_mailbox):
    """The rule is still in force and its own people want it gone, so SMD is paged.
    FALSIFIER: page the seat set up without a mailbox too, and every undo there pages."""
    mod, state = stated
    refusal = {"ok": True, "accepted": False, "technical": False, "to_smd": True, "reason": "no"}
    state["undo"] = [{**refusal, "no_mailbox": no_mailbox}]
    out = _undo(mod, rule_id="")
    assert out["say"] == "none" and out["forbid"] == {"promise": True, "undone": True}
    [owed] = state["owed"]
    kind = smd_owed.KIND_RULE if no_mailbox else smd_owed.KIND_RULE_UNRECORDED
    assert owed["kind"] == kind and "undo it by hand" in owed["detail"]


def test_words_the_email_does_not_hold_undo_nothing_and_smd_is_not_told(stated):
    mod, state = stated
    state["undo"] = [
        {"ok": True, "accepted": False, "technical": False, "to_smd": False, "reason": "no"}
    ]
    out = _undo(mod, quote="forget it")
    assert (
        out["say"] == "none"
        and "establish_undo again" in out["instruction"]
        and state["owed"] == []
    )


CLAIMS = (
    "Done, that rule no longer applies.",
    "I've removed that rule.",
    "That rule has been removed.",
    "The standing instruction is gone now.",
    "Your preference has been cleared.",
    "We've dropped the rule about the bills.",
    "We could not find the file, but that rule is gone.",
    "I've removed your earlier rule.",
)
#: True replies on such a turn: other work undone, a rule said NOT to be, a deadline.
TRUE = (
    "I've reverted the draft to Tuesday's version.",
    "The 30-day deadline no longer applies because the court moved the hearing.",
    "I have not undone anything yet.",
    "We haven't removed that rule.",
    "That rule has not been removed.",
    "The rule in the court's order is in place until May.",
    "I cancelled the second copy and went back to how it was laid out.",
    "The total is on page 2.",
    "The court lifted the stay.",
    "I removed the Rule 408 header from the letter.",
    "I cancelled the rule-408 header.",
    "I've undone the edit and the letter is back to how it was.",
    "The draft is back to the way it was.",
)
#: True on a turn whose rule was not recorded: a court's rule, by its number.
NO_PROMISE_MADE = (
    "I added the Rule 408 header to the demand.",
    "I have noted the Rule 26 deadline.",
)


@pytest.mark.parametrize("fine", NO_PROMISE_MADE)
def test_a_courts_rule_is_not_a_standing_rule(fine):
    assert turn_says.block_problem((turn_says.PROMISE_ENTRY,), fine) == ""
    assert turn_says.block_problem((turn_says.PROMISE_ENTRY,), "I've saved your new rule.")


@pytest.mark.parametrize("claim", CLAIMS)
def test_a_reply_may_not_say_a_rule_is_gone_when_it_is_not(claim):
    blocks = (turn_says.result_forbid({"promise": True, "undone": True}),)
    assert turn_says.block_problem(blocks, f"Hi Pat,\n\n{claim}\n\nThanks,")
    assert turn_says.block_problem((turn_says.PROMISE_ENTRY,), claim) == ""


@pytest.mark.parametrize("fine", TRUE)
def test_a_true_reply_goes_out_on_a_turn_where_no_rule_went(fine):
    blocks = (turn_says.result_forbid({"promise": True, "undone": True}),)
    assert turn_says.block_problem(blocks, f"Hi Pat,\n\n{fine}\n\nThanks,") == ""


def test_another_rule_of_the_same_email_that_did_go_keeps_its_own_sentence():
    blocks = (turn_says.result_forbid({"promise": True, "undone": True}), DONE)
    assert turn_says.block_problem(blocks, f"Hi Pat,\n\n{DONE}\n\nThanks,") == ""


@pytest.mark.parametrize("html", [False, True])
def test_only_the_required_sentences_are_left_out_of_what_the_content_check_reads(html):
    say = SAY.replace('"x"', '"Open with the $12,400 in bills & cite Rowan v. Vale, 12 Cal.5th 34"')
    mine = "The lien is $9,999."
    body = f"Hi,\n\n{say}\n\n{mine}"
    if html:
        written = say.replace("&", "&amp;").replace('"', "&quot;").replace("'", "&#39;")
        body = f"<p>Hi,</p><p>{written}</p><p>{mine}</p>"
    left = turn_says.without_says(body, (say, turn_says.PROMISE_ENTRY))
    assert "12,400" not in left and "Rowan" not in left and mine in left
    assert turn_says.without_says(body, None) == body


def test_the_seats_sentence_passes_the_replys_other_checks():
    """A rule whose own words read like a limit or name nothing of ours still goes out."""
    say = SAY.replace('"x"', '"Always say we cannot provide records without a signed release"')
    text = f"Hi Pat,\n\n{say}\n\nThanks,"
    assert (
        reply_could_not.stated_limit(text) in ("", None) and turn_says.tier1_problem(text, "") == ""
    )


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
    said = "Got it, we'll do it that way from now on."
    assert turn_says.block_problem((said,), f"Hi,\n\n{said}\n\nThanks,") == ""
