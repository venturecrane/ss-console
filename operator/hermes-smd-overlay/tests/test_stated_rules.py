"""A rule any of the client's staff writes is recorded and in force in the same turn, and taken back the same way
(Captain, 2026-12-08 and 2026-12-27). The broker's half is
``workspace_broker/tests/test_staff_rules.py``. Made-up firm, people and rules throughout.

FALSIFIER: on the parent commit ``establish_propose`` wrote only a ``rule_stated`` owed item (which pages
nobody) and returned "Got it, we'll do it that way from now on." with no rule recorded.
"""

from __future__ import annotations

import contextlib
import importlib
import json

import pytest
from core.caretaker import heartbeat
from core.knowledge_base import wording_rules_store

from shared import reply_could_not, rule_reading, smd_owed, stated_rules, turn_says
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
#: The rule in the Operator Agent's one line; the store keeps this beside their words.
RULE = "Put it the way they asked."
#: What the Operator Agent read, declared in the tool's fields.
DECLARED = {"about": "wording", "kinds": ["discovery_set"], "whose": "everyone"}
Reading = rule_reading.Reading
RIGHT, WHY = Reading(rule_reading.RIGHT), "The heading says never; say so."
WRONG = Reading(rule_reading.WRONG, why=WHY)


@pytest.fixture
def stated(seat, monkeypatch):  # noqa: F811
    mod, state = seat()
    state.update(
        rules=[],
        held=[],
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
        if payload["action"] == stated_rules.VERB_HELD:
            return {"ok": True, "held": state["held"]}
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
    state["reads"] = [RIGHT]  # one answer a call, the last one kept
    state["read"] = []

    def read(own_text, item, theirs):
        state["read"].append((own_text, item, theirs))
        return state["reads"].pop(0) if len(state["reads"]) > 1 else state["reads"][0]

    monkeypatch.setattr(rule_reading, "read", read)
    return mod, state


def _again(mod, proof, **args):
    """The tool called on the turn that is open."""
    given = {**DECLARED, "rule": RULE, "proof": proof, **args}
    return json.loads(mod._propose(given, session_id=SESSION))


def _say(mod, proof, admin=True, message=REQUEST, **args):
    mod.on_pre_llm_call(session_id=SESSION, sender_id=SENDER, user_message=message)
    mod._ADMIN_STASH[SESSION]["is_admin"] = admin
    return _again(mod, proof, **args)


def _silent(out):
    """Nothing about rules may be said, and no later work promised."""
    return out["say"] == "none" and out["forbid"] == {"promise": True}


def _nothing_undone(out):
    """Nor may the reply say that a rule is gone."""
    return out["say"] == "none" and out["forbid"] == {"promise": True, "undone": True}


def _records(state):
    return [p for p in state["asked"] if p["action"] == stated_rules.VERB]


def test_a_stated_rule_is_recorded_and_installed_before_the_sentence(stated):
    mod, state = stated
    answers = [_say(mod, rule) for rule in RULES]
    sent = _records(state)
    assert [p["proof"] for p in sent] == [[" ".join(r.split())] for r in RULES], (
        "their words, beside the one line"
    )
    for p in sent:
        assert p["sender"] == SENDER, "the verified sender, never the model's"
        assert p["message_id"] == MSG and p["kinds"] == ["discovery_set"]
        assert (p["rule"], p["how"], p["read"]) == (RULE, "stated", "right")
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
    assert _silent(out)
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


def test_a_rule_read_as_theirs_and_refused_is_smds_and_the_reply_says_nothing(stated):
    """FALSIFIER: the broker's plain no was nobody's, so the rule was lost."""
    mod, state = stated
    state["stated"] = {
        "ok": True,
        "accepted": False,
        "technical": False,
        "reason": "that email is a forward",
    }
    out = _say(mod, RULES[1])
    assert _silent(out)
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
        mod._broker_request = lambda payload, timeout=None: (_ for _ in ()).throw(answer)
    else:
        state["stated"] = answer
    out = _say(mod, RULES[1])
    assert _silent(out)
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
        {"kinds": []},
        {"kinds": ["complaint"], "matter": "9001"},
        {"kinds": ["every_document"]},
    ],
)
def test_what_the_agent_declares_reaches_the_broker_as_it_was_declared(stated, declared):
    """Code reads no meaning here."""
    mod, state = stated
    _say(mod, RULES[0], **declared)
    [sent] = _records(state)
    want = {**DECLARED, **declared}
    assert {k: sent[k] for k in want} == want


def test_how_to_work_with_the_person_goes_to_their_preferences(stated, monkeypatch):
    """FALSIFIER: "keep your replies to me short" was refused as a rule, they were told so, and SMD was owed it."""
    mod, state = stated
    short = "Keep your replies to me short."
    how = {"about": stated_rules.ABOUT_PERSON, "message": short}
    monkeypatch.setattr(stated_rules.person_notes, "KEEP", lambda *_a, **_k: '{"ok": true}')
    out = _say(mod, short, **how)
    assert out == {"ok": True} and _records(state) == [] and state["owed"] == []
    # A seat that keeps no preferences has no such tool: the broker answers, as for anything else.
    monkeypatch.setattr(stated_rules.person_notes, "KEEP", None)
    _say(mod, short, **how)
    assert len(_records(state)) == 1


@pytest.mark.parametrize(
    "about",
    [
        {"about": stated_rules.ABOUT_PERSON},
        {"about": stated_rules.ABOUT_EMAILS, "whose": "sender"},
    ],
)
@pytest.mark.parametrize("answer", [{"ok": True, "ended": []}, {"ok": False, "error": "Not kept"}])
def test_how_to_work_with_the_person_is_kept_in_their_notes_at_once(
    stated, monkeypatch, about, answer
):
    """FALSIFIER: the turn was told to call another tool, and what they said was lost when it did not."""
    mod, state = stated
    given = []

    def keep(args, **kwargs):
        given.append((args, kwargs))
        return json.dumps(answer)

    monkeypatch.setattr(stated_rules.person_notes, "KEEP", keep)
    said = "Until I say otherwise, lead with the deadline."
    assert _say(mod, [said], message=said, rule="Lead with the deadline.", **about) == answer
    note = {"preference": "Lead with the deadline.", "quote": [said], "replaces": []}
    assert given == [(note, {"session_id": SESSION})]
    assert _records(state) == [] and state["owed"] == [] and state["read"] == []


OUR_EMAILS = "When you email us, start each new topic in a new paragraph."


@pytest.mark.parametrize("admin", [True, False])
def test_a_rule_for_our_emails_to_everyone_is_recorded_as_one(stated, admin):
    """FALSIFIER: the broker had no home for it, and they were told it was not set up."""
    mod, state = stated
    how = {"about": stated_rules.ABOUT_EMAILS, "kinds": [], "whose": "everyone"}
    assert _say(mod, OUR_EMAILS, admin=admin, message=OUR_EMAILS, **how) == {"say": SAY}
    [sent] = _records(state)
    want = {**how, "kinds": [wording_rules_store.OPERATOR_EMAILS], "proof": [OUR_EMAILS]}
    assert {k: sent[k] for k in want} == want
    [(_own, item, _theirs)] = state["read"]
    shown = rule_reading.message([OUR_EMAILS], item, [])
    assert "the Operator's emails to everyone here" in shown and "email thread" not in shown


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
    assert [p["proof"] for p in _records(state)] == [[rule]]


LIST = "Hi,\n\nPlease never:\n- open with bills\n- use bold\n\nThanks"


def test_the_rule_and_its_proof_are_read_against_the_whole_email(stated):
    mod, state = stated
    pieces = ["use bold", "Please never:"]  # each is theirs: the order is nobody's concern now
    assert _say(mod, pieces, message=LIST, rule="Never  use\nbold.") == {"say": SAY}
    [(own, item, theirs)] = state["read"]
    assert own.strip() == LIST and theirs == []
    assert (item["rule"], item["proof"]) == ("Never use bold.", pieces)
    assert [p["proof"] for p in _records(state)] == [pieces]


def test_the_reading_is_shown_the_senders_own_items_and_nobody_elses(stated):
    mod, state = stated
    mine = {**HELD, "own": True}
    state["rules"] = [mine, {**HELD, "id": "0a0a0a0a", "own": False}, {**HELD, "id": "0b0b0b0b"}]
    state["reads"] = [Reading(rule_reading.REPLACES, "9f9f9f9f")]
    assert _say(mod, RULES[0]) == {"say": SAY}
    [(_own, _item, theirs)] = state["read"]
    assert theirs == [mine]
    assert [p["read"] for p in _records(state)] == ["replaces 9f9f9f9f"]


@pytest.mark.parametrize(
    "proof",
    [" ", [], ["Please never:", " "], ["Please never:", "use italics"], [None]],
)
def test_a_piece_that_is_not_theirs_is_never_read_or_recorded(stated, proof):
    mod, state = stated
    out = _say(mod, proof, message=LIST)
    assert _silent(out) and "call establish_propose again" in out["instruction"]
    assert _records(state) == [] and state["read"] == [] and state["owed"] == []


def test_a_wrong_reading_goes_back_once_with_why_and_is_then_recorded(stated):
    """FALSIFIER: "use bold", under "Please never:", was recorded as the opposite rule."""
    mod, state = stated
    state["reads"] = [WRONG, RIGHT]
    out = _say(mod, ["use bold"], message=LIST)
    assert _silent(out) and WHY in out["instruction"] and _records(state) == []
    # The agent may never call again: SMD has the rule already.
    [owed] = state["owed"]
    assert owed["kind"] == smd_owed.KIND_RULE and "use bold" not in owed["detail"]
    assert _again(mod, ["Please never:", "use bold"]) == {"say": SAY} and len(state["owed"]) == 1
    [sent] = _records(state)
    assert f"({sent['sent_back']})" in owed["detail"], "the item the broker closes when it installs"


def test_the_standing_half_of_a_sentence_is_the_same_rule_tried_again(stated):
    """ "This one 14 point, and going forward the claim number on top": the second try gives part of the first."""
    mod, state = stated
    line = "Make this one 14 point, and going forward put the claim number on top."
    half = "going forward put the claim number on top"
    state["reads"] = [WRONG, RIGHT]
    _say(mod, [line], message=line)
    assert _again(mod, [half]) == {"say": SAY}
    [sent] = _records(state)
    assert sent["proof"] == [half] and sent["sent_back"]


def test_a_rule_sent_back_and_then_misquoted_is_smds(stated):
    """FALSIFIER: the rule had been read as theirs, and the second try's slip lost it."""
    mod, state = stated
    state["reads"] = [WRONG]
    _say(mod, ["use bold"], message=LIST)
    assert _silent(_again(mod, ["Please never - use bold"]))
    assert _records(state) == [] and len({o["detail"] for o in state["owed"]}) == 1


def test_each_of_three_rules_of_one_email_has_its_own_try(stated):
    mod, state = stated
    three = [["Please never:", "open with bills"], ["Please never:", "use bold"], ["Thanks"]]
    state["reads"] = [WRONG] * 3 + [RIGHT]
    _say(mod, three[0], message=LIST)
    for proof in three[1:]:
        assert _silent(_again(mod, proof)) and _records(state) == []
    assert len({o["detail"] for o in state["owed"]}) == 3, "one item a rule"
    assert [_again(mod, proof) for proof in three] == [{"say": SAY}] * 3
    assert len({p["sent_back"] for p in _records(state)}) == 3


@pytest.mark.parametrize("reads", [[WRONG, WRONG], [Reading(rule_reading.NOT_A_RULE)]])
def test_a_final_no_is_the_brokers_to_close_and_the_reply_says_nothing(stated, reads):
    mod, state = stated
    state["reads"] = list(reads)
    state["stated"] = {"ok": True, "accepted": True, "declined": True}
    out = _say(mod, ["use bold"], message=LIST)
    if len(reads) > 1:
        out = _again(mod, ["use bold"])
    assert _silent(out)
    [sent] = _records(state)
    assert sent["read"] == reads[-1].said and sent.get("why", "") == reads[-1].why
    assert len(state["owed"]) == len(reads) - 1, "the broker opens SMD's item, once"


def test_a_rule_the_turn_could_not_have_read_is_held_and_nobody_is_paged(stated):
    """FALSIFIER: a model that did not answer ended the rule, paged SMD, and told the person so."""
    mod, state = stated
    state["reads"] = [Reading(rule_reading.UNREAD)]
    state["stated"] = {"ok": True, "accepted": True, "held": "9c9c9c9c"}
    assert _silent(_say(mod, RULES[0]))
    [sent] = _records(state)
    assert "read" not in sent and sent["proof"] == [RULES[0]] and state["owed"] == []


def test_a_rule_in_force_with_no_sentence_leaves_the_reply_silent_and_pages_nobody(stated):
    mod, state = stated
    state["stated"] = {"ok": True, "accepted": True, "already_recorded": True, "say": ""}
    assert _silent(_say(mod, RULES[0])) and state["owed"] == []


def test_a_rule_neither_read_nor_held_pages_smd(stated):
    mod, state = stated
    state["reads"] = [Reading(rule_reading.UNREAD)]
    state["stated"] = {"ok": False, "error": "internal"}
    assert _silent(_say(mod, RULES[0]))
    assert [o["kind"] for o in state["owed"]] == [smd_owed.KIND_RULE_UNRECORDED]


# -- what the broker holds, read by the sweeper ------------------------------------------------------------------


def _held(n, **request):
    given = {"message_id": MSG, "rule": f"Rule {n}.", "proof": [f"rule {n}"], "how": "learned"}
    return {
        "id": f"9c00000{n}",
        "request": {**DECLARED, **given, **request},
        "own_text": f"Always rule {n}.",
        "theirs": [HELD],
    }


@pytest.fixture
def sweep(stated, monkeypatch):
    """One pass of the plugin's own learning thread, as it runs it: the second, after the letters'."""
    mod, state = stated
    tool = importlib.import_module(f"{mod.__name__}.stated_tools")
    started: list = []
    monkeypatch.setattr(
        tool.lapse_sweeper, "start_sweeper_thread", lambda **kw: started.append(kw["sweep"])
    )
    monkeypatch.setattr(tool.cost_breaker, "learning", lambda: contextlib.nullcontext(True))
    mod.start_lapse_sweeper()
    return started[1], state


@pytest.mark.parametrize(
    "reading",
    [RIGHT, WRONG, Reading(rule_reading.NOT_A_RULE), Reading(rule_reading.SAME_AS, "9f9f9f9f")],
)
def test_the_sweeper_reads_what_is_held_and_hands_the_answer_back(sweep, reading):
    once, state = sweep
    state["held"], state["reads"] = [_held(1), _held(2, how="stated")], [reading]
    once()
    assert [(own, item["rule"], theirs) for own, item, theirs in state["read"]] == [
        ("Always rule 1.", "Rule 1.", [HELD]),
        ("Always rule 2.", "Rule 2.", [HELD]),
    ]
    sent = _records(state)
    assert [(p["held"], p["how"], p["read"]) for p in sent] == [
        ("9c000001", "learned", reading.said),
        ("9c000002", "stated", reading.said),
    ]
    assert all(p.get("why", "") == reading.why for p in sent), "nobody is there to try again"
    assert state["owed"] == [], "what SMD is told of it is the broker's"


def test_what_the_sweeper_cannot_read_stays_held(sweep):
    once, state = sweep
    state["held"], state["reads"] = [_held(1), _held(2)], [Reading(rule_reading.UNREAD), RIGHT]
    once()
    assert [p["held"] for p in _records(state)] == ["9c000002"] and state["owed"] == []


@pytest.mark.parametrize("held", [None, "x", [{"id": "9c"}], [3]])
def test_a_list_the_sweeper_cannot_use_ends_the_pass_quietly(sweep, held):
    once, state = sweep
    state["held"] = held
    once()
    assert _records(state) == [] and state["owed"] == []


def test_one_held_rule_the_broker_refuses_does_not_stop_the_next(sweep):
    once, state = sweep
    state["held"], state["stated"] = [_held(1), _held(2)], {"ok": False, "error": "busy"}
    once()
    assert len(_records(state)) == 2 and state["owed"] == []


def test_one_pass_reads_all_the_broker_offers(sweep):
    """How many a pass reads is the broker's one number (``rule_held.PER_PASS``)."""
    once, state = sweep
    state["held"] = [_held(n) for n in range(8)]
    once()
    assert len(state["read"]) == 8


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
    assert fields == {"rule", "proof", "about", "kinds", "whose", "reader", "matter"}
    kinds = tools["establish_propose"]["schema"]["parameters"]["properties"]["kinds"]
    assert "enum" not in kinds["items"], "any kind of document may be named"
    named = {*wording_rules_store.KINDS, wording_rules_store.EVERY}
    assert all(k in kinds["description"] for k in named)
    about = tools["establish_propose"]["schema"]["parameters"]["properties"]["about"]
    assert (
        set(about["enum"]) > {"wording", "layout", "files"} and "'files': " in about["description"]
    )
    assert "establish_undo" in tools and "establish_pending" not in tools


def test_a_turn_with_no_verified_sender_records_nothing(stated):
    mod, state = stated
    out = json.loads(
        mod._propose({**DECLARED, "rule": RULE, "proof": [RULES[0]]}, session_id="sess-unknown")
    )
    assert out["say"] == "none" and _records(state) == [] and state["owed"] == []


def test_a_rule_the_broker_leaves_to_smd_is_owed_once(stated):
    mod, state = stated
    state["stated"] = {
        "ok": True, "accepted": False, "technical": False, "to_smd": True, "reason": "two kinds",
    }  # fmt: skip
    out = _say(mod, RULES[1])
    assert _silent(out)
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
    state["rules"] = [{**HELD, "how": "learned"}]
    assert "(demand letters; learned from past work; theirs to undo)" in _context(mod)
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
    assert _nothing_undone(out)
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
    assert _nothing_undone(out)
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
    assert reply_could_not.stated_limit(text) in ("", None)
    assert not turn_says.tier1_phrase(text, "")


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


# -- said in a chat, where there is no email to read it back from ----------------------------------------------

CHAT = "agent:main:telegram:dm:7001"


def _chat(mod, words, rule_id=None, session=CHAT):
    """One turn with a person in a chat: declared as a rule, or as one to take back when ``rule_id`` is given."""
    mod.on_pre_llm_call(session_id=session, sender_id="7001", user_message=f"Morning. {words}")
    if rule_id is None:
        return json.loads(
            mod._propose({**DECLARED, "rule": RULE, "proof": [words]}, session_id=session)
        )
    tool = importlib.import_module(f"{mod.__name__}.stated_tools")
    return json.loads(tool._undo({"rule_id": rule_id, "quote": words}, session_id=session))


@pytest.mark.parametrize(
    "words", ["Number the pages from now on.", "Tenants get one page, always."]
)
def test_a_rule_said_in_a_chat_is_smds_to_record(stated, words):
    """FALSIFIER: it was dropped with nothing written and nobody told."""
    mod, state = stated
    out = _chat(mod, words)
    assert _silent(out) and _records(state) == []
    [owed] = state["owed"]
    assert owed["kind"] == smd_owed.KIND_RULE and owed["request_ref"] == f"session:{CHAT}"
    assert "record it by hand, send them nothing; from 7001" in owed["detail"]


def test_two_rules_of_one_chat_are_two_items_and_one_said_again_is_the_same(stated):
    """The broker keeps one open item of a kind, reference and detail (``rule_owed_close.record_verb``)."""
    mod, state = stated
    for words in ("Number the pages.", "No bold headings.", "Number the pages."):
        _chat(mod, words)
    first, second, again = [o["detail"] for o in state["owed"]]
    assert first == again != second


def test_a_rule_taken_back_in_a_chat_is_smds_to_undo(stated):
    mod, state = stated
    out = _chat(mod, "Drop the page numbers.", rule_id="9f9f9f9f")
    assert _nothing_undone(out)
    assert not [p for p in state["asked"] if p["action"] == stated_rules.VERB_UNDO]
    [owed] = state["owed"]
    assert "undo it by hand" in owed["detail"] and owed["request_ref"] == f"session:{CHAT}"


def test_words_the_chat_does_not_hold_are_no_rule_of_theirs(stated):
    mod, state = stated
    mod.on_pre_llm_call(session_id=CHAT, sender_id="7001", user_message="Thanks, that is all.")
    given = {**DECLARED, "rule": RULE, "proof": ["Number the pages."]}
    assert _silent(json.loads(mod._propose(given, session_id=CHAT))) and state["owed"] == []


# -- the readers offered are the seat's own --------------------------------------------------------------------


@pytest.mark.parametrize(
    ("setting", "want"),
    [
        ("document_readers: [tenants, board_members]", ["tenants", "board_members"]),
        ("document_readers: [suppliers]", ["suppliers"]),
        ("customer_id: x", list(wording_rules_store.READERS)),
        ("document_readers: [", list(wording_rules_store.READERS)),
    ],
)
def test_the_rule_tool_offers_the_readers_the_seat_lists(
    seat,  # noqa: F811
    monkeypatch,
    tmp_path,
    setting,
    want,
):
    """FALSIFIER: the law firm's readers were typed in, so a rule for "tenants" could not be declared."""
    mod, _state = seat()
    cfg = tmp_path / "customer.yaml"
    cfg.write_text(f"{setting}\n")
    monkeypatch.setenv("SMD_CUSTOMER_YAML_PATH", str(cfg))
    tools = {}
    mod.register(
        type("Ctx", (), {
            "register_tool": lambda _s, **k: tools.update({k["name"]: k["schema"]}),
            "register_hook": lambda *_a, **_k: None,
        })()
    )  # fmt: skip
    reader = tools["establish_propose"]["parameters"]["properties"]["reader"]
    assert reader["enum"] == [*want, None]
    assert ", ".join(want) in reader["description"] and "{" not in reader["description"]
