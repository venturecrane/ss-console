"""An act held for an administrator's go-ahead, at the establishment plugin's seam.

``shared/reply_reader`` says what a person meant; this file is what the SEAT does
with that (ss-console#2529, operator-own-matter): it reads only the acts their email
answers, releases one on an administrator's yes and nothing less, closes one on a no,
puts anything else to them again as a plain question, and never lets the reply that
asks carry anything but the broker's own sentence. A standing rule takes none of this: it waits for nobody
(``test_stated_rules.py``).

FALSIFIERS. Let an old rule quoted in the thread be read first and the act the yes
was meant for is never released. Read only an email that quotes an open act, and "the hearing one,
yes" is answered with nothing.
"""

from __future__ import annotations

from dataclasses import replace

import pytest

from shared import act_broker, firm_question, reply_reader, rule_dispatch, smd_owed
from shared.inbound import SESSION_INBOUND_ORIGIN, SESSION_TAINT
from shared.pending_acts import PENDING_ACTS, WHICH_QUESTION
from tests.conftest import load_plugin
from tests.rule_turns import bound_turn

ADMIN = "chris@firm.com"
SECOND_ADMIN = "dana@firm.com"
PARALEGAL = "sarah@firm.com"
COLLEAGUE = "lee@firm.com"
SESSION = "sess-1"
TOOL = "mcp_smokeball_delete_events"
MESSAGE_ID = "AAMksess-1="
YES = "yes_as_asked"
ACT = "7f3a2c1d"
OTHER = "0b91ee42"
RULE = "5e1f00aa"
LINES = {
    ACT: 'Delete 1 calendar event on matter 200213 ("Old deadline"). Should I go ahead?',
    OTHER: 'Delete 1 calendar event on matter 200977 ("Status hearing"). Should I go ahead?',
}

#: Wording that tells a person how to write to the Operator (Product Definition: they never learn how).
DICTATED = (
    "reply yes",
    "reply all",
    "reply done",
    "say yes",
    "answer yes",
    "the word",
    "keeping [",
    "keep the tag",
    "starting with",
    "apply that",
)


class _FakeConfig:
    connectors: dict = {}
    admins = [ADMIN, SECOND_ADMIN]

    def sender_is_admin(self, sender):
        return isinstance(sender, str) and sender.strip().lower() in self.admins

    def sender_on_roster(self, sender):
        return True

    def authored_person_name(self, address):
        return "Morgan Ellery" if address == ADMIN else None


class _FakeCustomerConfig:
    @classmethod
    def from_volume(cls, path=None):
        return _FakeConfig()


def _act(proposal_id=ACT, **over):
    return {
        "proposal_id": proposal_id,
        "kind": "tool_call",
        "state": "open",
        "scope": "act",
        "tool": TOOL,
        "payload": {"events": [{"event_id": f"e-{proposal_id}"}]},
        "text": LINES.get(proposal_id, "x"),
        "readback": f"[act {proposal_id}] {LINES.get(proposal_id, 'x')}",
        "instructed_by": PARALEGAL,
        **over,
    }


@pytest.fixture
def plugin(monkeypatch, tmp_path, reader):
    mod = load_plugin("hermes-smd-establishment")
    state: dict = {"pending": [], "requests": [], "owed": [], "declined": [], "ended": {}}
    state["reader"] = reader

    def fake_broker_request(payload):
        state["requests"].append(payload)
        if payload.get("action") == "establish_pending":
            return {"ok": True, "pending": list(state["pending"])}
        return {"ok": True, "run_id": "run-1"}

    def owed(payload):
        state["owed"].append(payload)
        return {"ok": True, "smd_told": True}

    def verdict(payload):
        if payload["action"] == "act_claim":  # how an act that has ended stands
            assert not payload["tool"], "nothing here may take an act"
            return state["ended"].get(payload["proposal_id"], {"ok": False, "message": "no such"})
        state["declined"].append(payload)
        return state.get("decline_answer", {"ok": True})

    monkeypatch.setattr(act_broker, "verdict", verdict)
    monkeypatch.setattr(mod, "_broker_request", fake_broker_request)
    monkeypatch.setattr(smd_owed, "_request", owed)
    monkeypatch.setenv("SMD_ADMIN_POSSESSION_DB_PATH", str(tmp_path / "possession.db"))
    monkeypatch.setattr(mod, "CustomerConfig", _FakeCustomerConfig)

    def clear():
        for register in (mod._ADMIN_STASH, PENDING_ACTS):
            register.clear()
        SESSION_INBOUND_ORIGIN._origins.clear()
        SESSION_TAINT._tainted.clear()

    clear()
    yield mod, state
    clear()


def _turn(mod, sender, message, session=SESSION):
    PENDING_ACTS.begin_turn(session)
    bound_turn(session, sender, MESSAGE_ID)  # the email that opened this turn
    result = mod.on_pre_llm_call(session_id=session, sender_id=sender, user_message=message)
    return (result or {}).get("context", "")


def _listings(state):
    return [r for r in state["requests"] if r["action"] == "establish_pending"]


def _yes_to(proposal_id, words="yes"):
    return (
        f"{words}\n\nOn Thu, 21 Aug 2026 at 18:04, Operator <ops@firm.com> wrote:\n"
        f"> [act {proposal_id}] {LINES[proposal_id]}\n"
    )


# ---------------------------------------------------------------------------
# The answer
# ---------------------------------------------------------------------------


def _released():
    found = PENDING_ACTS.peek_confirmed(SESSION, TOOL)
    return found.proposal_id if found is not None else None


def test_an_administrators_yes_releases_exactly_the_act_it_answers(plugin):
    mod, state = plugin
    state["pending"] = [_act(), _act(OTHER)]
    state["reader"].says = {ACT: YES, OTHER: YES}
    context = _turn(mod, ADMIN, _yes_to(OTHER))
    assert [i["id"] for i in state["reader"].asked[-1]] == [OTHER], (
        "an act their email's question never named is not read"
    )
    confirmed = PENDING_ACTS.peek_confirmed(SESSION, TOOL)
    assert confirmed is not None and confirmed.proposal_id == OTHER
    assert confirmed.payload == _act(OTHER)["payload"] and confirmed.confirmed_by == ADMIN
    assert confirmed.confirmed_message_id == MESSAGE_ID
    assert TOOL in context and ACT not in context


def test_what_the_reader_is_asked_is_the_stored_sentence_without_its_tag(plugin):
    mod, state = plugin
    state["pending"] = [_act()]
    _turn(mod, ADMIN, _yes_to(ACT))
    [[item]] = state["reader"].asked
    assert (item["id"], item["kind"], item["text"]) == (ACT, "held_act", LINES[ACT])


#: A yes the way people write one: warm words, their signature, the thread below it.
SIGNED = (
    "Sure, thanks!\n\nDana Whitfield\nPartner | Example Law, LLP\n(555) 010-0199\n"
    "This email may be privileged.\n\n"
    "From: Operator <ops@firm.com>\nSent: Thursday, August 21, 2026 6:04 PM\n"
    f"To: Sarah Quill <{PARALEGAL}>; Dana Whitfield <{SECOND_ADMIN}>\nSubject: RE: 200213\n\n"
    f"[act {ACT}] {LINES[ACT]}\n\n"
    f"From: Sarah Quill <{PARALEGAL}>\nSubject: 200213\n\nPlease take the old deadline off.\n"
)


def test_a_second_administrators_yes_releases_the_act(plugin):
    """Neither the person who asked nor the first administrator: any administrator's yes counts."""
    mod, state = plugin
    state["pending"] = [_act()]
    state["reader"].says = {ACT: YES}
    _turn(mod, SECOND_ADMIN, SIGNED)
    confirmed = PENDING_ACTS.peek_confirmed(SESSION, TOOL)
    assert confirmed is not None and confirmed.proposal_id == ACT
    assert confirmed.confirmed_by == SECOND_ADMIN


def test_the_same_yes_from_a_colleague_releases_nothing_and_gets_no_note(plugin):
    """The broker lists a colleague only what they asked for themselves, so this one is told nothing."""
    mod, state = plugin
    state["reader"].says = {ACT: YES}
    quiet = _turn(mod, COLLEAGUE, SIGNED)
    assert _released() is None and state["reader"].asked == []
    assert ACT not in quiet and "administrator can" not in quiet
    # Even if a listing handed them the act, their yes releases nothing.
    state["pending"] = [_act()]
    _turn(mod, COLLEAGUE, SIGNED)
    assert _released() is None


@pytest.mark.parametrize("answer", ["yes_with_change", "unclear", "no", "not_an_answer"])
def test_nothing_but_a_yes_as_asked_releases_an_act(plugin, answer):
    mod, state = plugin
    state["pending"] = [_act()]
    state["reader"].says = {ACT: answer}
    context = _turn(mod, ADMIN, _yes_to(ACT, "whatever they wrote"))
    assert _released() is None
    # What did not settle it is put to them again; what is about something else is left alone.
    assert (LINES[ACT] in context) is (answer != "not_an_answer")


def test_an_answer_that_could_not_be_read_is_said_and_smd_hears(plugin):
    mod, state = plugin
    state["pending"] = [_act()]
    state["reader"].says = None
    context = _turn(mod, ADMIN, _yes_to(ACT))
    assert _released() is None and state["declined"] == []
    assert "could not read their answer" in context and _act()["readback"] in context
    assert [o["request_ref"] for o in state["owed"]] == [MESSAGE_ID]
    # An email that answers no message of ours gets no word about it.
    assert LINES[ACT] not in _turn(mod, ADMIN, "Please draft the Reyes demand.")


def test_one_word_to_an_email_that_asked_about_two_acts_releases_neither(plugin):
    mod, state = plugin
    state["pending"] = [_act(), _act(OTHER)]
    state["reader"].says = {ACT: "unclear", OTHER: "unclear"}
    context = _turn(mod, ADMIN, _yes_to(ACT) + f"> [act {OTHER}] {LINES[OTHER]}\n")
    assert _released() is None
    assert LINES[ACT] in context and LINES[OTHER] in context and "which one" in context


def test_two_acts_answered_apart_each_get_their_own_answer(plugin):
    mod, state = plugin
    state["pending"] = [_act(), _act(OTHER)]
    state["reader"].says = {ACT: YES, OTHER: "no"}
    message = (
        _yes_to(ACT, "Yes to the deadline, leave the hearing") + f"> {_act(OTHER)['readback']}\n"
    )
    context = _turn(mod, ADMIN, message)
    assert _released() == ACT
    assert [d["proposal_id"] for d in state["declined"]] == [OTHER]
    assert "it is closed" in context


@pytest.mark.parametrize("asked_here", [None, ACT, OTHER])
def test_a_yes_to_both_releases_both(plugin, asked_here):
    """``asked_here``: the act this same conversation put to them, if either."""
    mod, state = plugin
    state["pending"] = [_act(), _act(OTHER)]
    state["reader"].says = {ACT: YES, OTHER: YES}
    if asked_here:
        PENDING_ACTS.note_proposed(SESSION, asked_here, TOOL, _act(asked_here)["readback"])
    context = _turn(mod, ADMIN, _yes_to(ACT, "Yes to both") + f"> {_act(OTHER)['readback']}\n")
    assert context.count(f"Call {TOOL} with exactly:") == 2
    assert context.count("An administrator agreed to what is below") == 1, "one note, not two"
    ran = []
    while (act := PENDING_ACTS.take_in_flight(SESSION, TOOL)) is not None:
        assert PENDING_ACTS.peek_confirmed(SESSION, TOOL) is None, "one call runs at a time"
        ran.append((act.proposal_id, act.payload["events"][0]["event_id"], act.confirmed_by))
        assert PENDING_ACTS.finish(SESSION, TOOL).proposal_id == act.proposal_id
    assert sorted(ran) == sorted((i, f"e-{i}", ADMIN) for i in (ACT, OTHER))
    assert not PENDING_ACTS.has_open(SESSION) and PENDING_ACTS.owed(SESSION) == []


def test_our_own_question_sent_back_with_nothing_added_releases_nothing(plugin):
    mod, state = plugin
    state["pending"] = [_act()]
    state["reader"].says = {ACT: YES}
    context = _turn(mod, ADMIN, _act()["readback"])
    assert _released() is None and LINES[ACT] in context


@pytest.mark.parametrize("answer", [YES, "yes_with_change"])
def test_nobody_elses_yes_releases_anything(plugin, answer):
    """Not even that of the person who asked for it."""
    mod, state = plugin
    state["pending"] = [_act()]
    state["reader"].says = {ACT: answer}
    for message in (_yes_to(ACT), "yes"):
        context = _turn(mod, PARALEGAL, message)
        assert _released() is None
        assert "only an Operator administrator can" in context


def test_a_no_closes_the_act_so_nobody_is_asked_again(plugin):
    mod, state = plugin
    state["pending"] = [_act()]
    state["reader"].says = {ACT: "no"}
    PENDING_ACTS.note_proposed(SESSION, ACT, TOOL, _act()["readback"])
    context = _turn(mod, ADMIN, _yes_to(ACT, "no, leave it on the calendar"))
    assert state["declined"] == [
        {
            "action": "act_decline",
            "proposal_id": ACT,
            "declined_by": ADMIN,
            "source_ref": MESSAGE_ID,
        }
    ]
    assert "it is closed" in context and _released() is None
    assert not PENDING_ACTS.has_open(SESSION) and PENDING_ACTS.owed(SESSION) == []


def test_the_person_who_asked_may_call_their_own_act_off(plugin):
    mod, state = plugin
    state["pending"] = [_act()]
    state["reader"].says = {ACT: "no"}
    context = _turn(mod, PARALEGAL, _yes_to(ACT, "never mind, leave it"))
    assert [d["declined_by"] for d in state["declined"]] == [PARALEGAL]
    assert "it is closed" in context and "administrator can" not in context


def test_a_no_the_broker_did_not_take_is_not_reported_as_closed(plugin):
    mod, state = plugin
    state["pending"] = [_act()]
    state["reader"].says = {ACT: "no"}
    state["decline_answer"] = {"ok": False, "refused": "unsupported"}
    context = _turn(mod, ADMIN, _yes_to(ACT, "no"))
    assert (
        "unsupported" in context
        and "could not be called off" in context
        and "it is closed" not in context
    )
    assert _released() is None


def test_a_yes_that_quotes_nothing_is_asked_about_the_one_open_act(plugin):
    mod, state = plugin
    state["pending"] = [_act()]
    state["reader"].says = {ACT: YES}
    context = _turn(mod, ADMIN, "Yes, place it.")
    assert _released() is None
    assert _act()["readback"] in context
    state["reader"].says = {ACT: "no"}
    _turn(mod, ADMIN, "No")
    assert state["declined"] == [], "nor does a no close what nothing shows they were answering"


def test_an_answer_to_another_message_of_ours_never_reaches_an_open_act(plugin):
    """ "Approved" to the memo. The act is only in the older history, or nowhere in the thread.
    Even a reader that takes it for a yes to the act gets the act put to them again, no more."""
    mod, state = plugin
    state["pending"] = [_act()]
    state["reader"].says = {ACT: YES}
    memo = "Approved\n\nOn Fri, 22 Aug 2026, Operator <ops@firm.com> wrote:\n> The memo is filed.\n"
    older = f">\n> On Thu, 21 Aug 2026, Operator <ops@firm.com> wrote:\n>> {_act()['readback']}\n"
    for n, message in enumerate((memo, memo + older)):
        assert LINES[ACT] in _turn(mod, ADMIN, message, f"sess-{n}")
        assert PENDING_ACTS.peek_confirmed(f"sess-{n}", TOOL) is None
    state["reader"].says = {}
    assert LINES[ACT] not in _turn(mod, ADMIN, memo, "sess-memo")


@pytest.mark.parametrize("words", ["yes", "no"])
@pytest.mark.parametrize(
    "stands, how, offered",
    [
        ("running", "is already being done", False),
        ("done", "was already committed; it has been done", False),
        ("unknown", "was started and it is not known whether it went through", False),
        ("declined", "was declined; it is not in effect", True),
        ("lapsed", "expired; ask again", True),
        ("", "", False),
    ],
)
def test_an_answer_to_an_act_that_has_ended_gets_how_it_stands(plugin, stands, how, offered, words):
    """A second administrator's yes, or a no, while the first one's is being carried out."""
    mod, state = plugin
    if stands:
        said = {"ok": False, "message": f"act {OTHER} {how}", "state": stands}
        state["ended"] = {OTHER: said}
    context = _turn(mod, SECOND_ADMIN, _yes_to(OTHER, words))
    assert (f"act {OTHER} {how}" if stands else f"act {OTHER}: nothing was done") in context
    assert ("Offer to put it to them again" in context) is offered
    assert state["reader"].asked == [] and _released() is None and state["declined"] == []


@pytest.mark.parametrize("beside", ["act", "draft"])
def test_an_act_their_email_did_not_answer_is_said_to_be_still_waiting(plugin, beside):
    mod, state = plugin
    state["pending"] = [_act(), _act(OTHER)]
    state["reader"].says = {OTHER: YES, "9c0d1e2f": "unclear"}
    words = "Yes. And no, do not delete that old deadline."
    message = (
        _yes_to(OTHER, words)
        if beside == "act"
        else f"{words}\n\nOn Thu, 21 Aug 2026, Operator wrote:\n> [draft 9c0d1e2f] Dear Ms. Quill,\n"
    )
    context = _turn(mod, ADMIN, message)
    rest = context.partition("These are still waiting for a go-ahead, and nothing")[2]
    assert LINES[ACT] in rest and (LINES[OTHER] in rest) is (beside == "draft")
    assert ACT not in [i["id"] for i in state["reader"].asked[-1]] and state["declined"] == []
    assert _released() == (OTHER if beside == "act" else None)
    assert ACT not in PENDING_ACTS.act_questions(SESSION)


def test_with_nothing_else_open_nothing_is_said_to_be_waiting(plugin):
    mod, state = plugin
    state["pending"] = [_act()]
    state["reader"].says = {ACT: YES}
    assert "These are still waiting" not in _turn(mod, ADMIN, _yes_to(ACT))


def test_a_tag_over_somebody_elses_words_is_not_our_question(plugin):
    mod, state = plugin
    state["pending"] = [_act()]
    state["reader"].says = {ACT: YES}
    strangers = f"Yes\n\nOn Thu, 21 Aug 2026, Lee <lee@else.example> wrote:\n> [act {ACT}] Are we still on for lunch?\n"
    context = _turn(mod, ADMIN, strangers)
    assert _released() is None and PENDING_ACTS.owed(SESSION) == [_act()["readback"]]
    assert LINES[ACT] in context


@pytest.mark.parametrize(
    "quoted",
    [
        f'> [act {ACT}] Delete 1 calendar event on\n> matter 200213 ("Old\n> deadline"). Should I go\n> ahead?\n',
        f"> *[act {ACT}]* Delete 1 calendar event  on matter 200213 (\u201cOld deadline\u201d). Should I go ahead?\n",
        f'> Hi Chris,\n>\n> [act\n> {ACT}] Delete 1 calendar event on matter 200213 ("Old deadline"). Should I\u00a0go ahead?\n',
    ],
)
def test_a_mail_apps_wrapping_never_turns_a_real_yes_away(plugin, quoted):
    mod, state = plugin
    state["pending"] = [_act()]
    state["reader"].says = {ACT: YES}
    _turn(mod, ADMIN, f"Yes\n\nOn Thu, 21 Aug 2026, Operator <ops@firm.com> wrote:\n{quoted}")
    assert _released() == ACT


def test_several_open_acts_are_described_and_the_next_email_may_name_one(plugin):
    """Each email is its own session, so nothing here may rest on the seat's memory of the last one."""
    mod, state = plugin
    state["pending"] = [_act(), _act(OTHER)]
    state["reader"].says = {ACT: "unclear", OTHER: "unclear"}
    asked = _turn(mod, ADMIN, "yes, thanks", "sess-first")
    assert LINES[ACT] in asked and LINES[OTHER] in asked and "which one" in asked
    state["reader"].says = {OTHER: YES}
    ours = "Two deletions wait, the old deadline and the status hearing."
    named = _turn(mod, ADMIN, _quoting("The hearing one, yes.", ours), "sess-second")
    assert LINES[OTHER] in named and LINES[ACT] not in named
    assert PENDING_ACTS.peek_confirmed("sess-second", TOOL) is None, (
        "the act was not in front of them"
    )
    # An email about something else is not chased with the list.
    state["reader"].says = {}
    assert LINES[OTHER] not in _turn(mod, ADMIN, "Can you pull the Reyes file?", "sess-third")


def test_an_email_with_nothing_open_is_never_read_and_a_lapsed_act_gets_its_word(plugin):
    mod, state = plugin
    assert "not waiting for a go-ahead" not in _turn(mod, ADMIN, "Please draft the Reyes demand.")
    assert "not waiting for a go-ahead" in _turn(mod, ADMIN, _yes_to(ACT), "sess-second")
    assert ACT not in _turn(mod, COLLEAGUE, _yes_to(ACT), "sess-third")
    assert state["reader"].asked == []


def test_a_broker_that_cannot_be_reached_is_said_and_smd_hears(plugin, monkeypatch):
    """A raised exception would mean a turn that fails because somebody said yes."""
    mod, state = plugin

    def broken(_payload):
        raise RuntimeError("socket gone")

    monkeypatch.setattr(mod, "_broker_request", broken)
    context = _turn(mod, ADMIN, _yes_to(ACT))
    assert "could not read their answer" in context and "not waiting for" not in context
    assert [o["request_ref"] for o in state["owed"]] == [MESSAGE_ID] and _released() is None
    assert "could not read" not in _turn(mod, ADMIN, "Please draft the Reyes demand.", "sess-2")


def test_a_clear_yes_over_a_later_message_puts_the_act_to_them_again(plugin):
    mod, state = plugin
    state["pending"] = [_act()]
    state["reader"].says = {ACT: YES}
    words = "Yes, go ahead and delete that old deadline on 200213."
    context = _turn(mod, ADMIN, _quoting(words, "The memo is filed.", _act()["readback"]))
    assert LINES[ACT] in context and _released() is None
    assert PENDING_ACTS.owed(SESSION) == [_act()["readback"]]


def test_a_yes_and_a_no_the_broker_refuses_are_told_in_the_brokers_words(plugin):
    """A second no, or a no that arrives while the first administrator's yes is being carried out."""
    mod, state = plugin
    state["pending"] = [_act()]
    state["reader"].says = {ACT: "no"}
    why = "This is being done now, so it could not be called off."
    state["decline_answer"] = {"ok": False, "message": why, "state": "running"}
    context = _turn(mod, SECOND_ADMIN, _yes_to(ACT, "no, leave it"))
    assert why in context and "it is closed" not in context
    assert "nothing was done" not in context.lower() and _released() is None


def test_an_agreed_act_must_be_called_before_the_reply_goes(plugin):
    mod, state = plugin
    state["pending"] = [_act(), _act(OTHER)]
    state["reader"].says = {ACT: YES, OTHER: YES}
    _turn(mod, ADMIN, _yes_to(ACT, "Yes to both") + f"> {_act(OTHER)['readback']}\n")
    for left in (ACT, OTHER):
        held = _send(mod, "Both are deleted.")
        assert held["action"] == "block" and LINES[left] in held["message"]
        PENDING_ACTS.take_in_flight(SESSION, TOOL, "run-1")
        PENDING_ACTS.finish(SESSION, TOOL)
    assert _send(mod, "Both are deleted.") is None


def test_agreed_acts_that_never_ran_are_put_again_in_one_message_and_told_to_smd(plugin):
    mod, state = plugin
    state["pending"] = [_act(), _act(OTHER)]
    state["reader"].says = {ACT: YES, OTHER: YES}
    _turn(mod, ADMIN, _yes_to(ACT, "Yes to both") + f"> {_act(OTHER)['readback']}\n")
    left = PENDING_ACTS.put_uncalled_again(SESSION)
    assert [(a.proposal_id, a.confirmed_message_id) for a in left] == [
        (ACT, MESSAGE_ID),
        (OTHER, MESSAGE_ID),
    ]
    line = PENDING_ACTS.undelivered(SESSION).readback
    assert LINES[ACT] in line and LINES[OTHER] in line
    assert PENDING_ACTS.put_uncalled_again(SESSION) == [], "told once"


def test_a_word_of_ours_typed_as_the_answer_is_theirs(plugin):
    """Approval emails from before this release list "send" as a line to type."""
    mod, _state = plugin
    tag = f"[draft {ACT}]"
    typed = reply_reader.Reading({ACT: ("send", (1,))}, (f"{tag} send",), repeated=frozenset({1}))
    assert mod._draft_answer(typed, ACT) == "send"
    pasted = replace(typed, own=(f"{tag} send to send it",))
    assert mod._draft_answer(pasted, ACT) == "unclear"


@pytest.mark.parametrize("sender, administrator", [(ADMIN, True), (PARALEGAL, False)])
def test_the_listing_asks_for_everything_open_only_for_an_administrator(
    plugin, sender, administrator
):
    mod, state = plugin
    _turn(mod, sender, _yes_to(ACT))
    assert _listings(state)
    for sent in _listings(state):
        assert sent["for_administrator"] is administrator and sent["sender"] == sender
        assert "for_admin" not in sent and "include_for_admin" not in sent


# ---------------------------------------------------------------------------
# An old rule read-back in the thread
# ---------------------------------------------------------------------------


def test_an_old_rule_in_the_quoted_thread_changes_nothing_about_the_act(plugin):
    """FALSIFIER: read any rule tag as the thing answered and the act is never released."""
    mod, state = plugin
    state["pending"] = [_act()]
    state["reader"].says = {ACT: YES}
    _turn(mod, ADMIN, _yes_to(ACT) + f"> [rule {RULE}] In client letters, be shorter.\n")
    assert _released() == ACT


def test_a_yes_to_an_old_rule_with_nothing_open_is_an_ordinary_email(plugin):
    mod, state = plugin
    context = _turn(mod, ADMIN, f"yes\n\n> [rule {RULE}] In client letters, be shorter.")
    assert RULE not in context and "read-back" not in context.replace("no read-back", "")
    assert state["owed"] == []


# ---------------------------------------------------------------------------
# The reply that asks carries the broker's sentence
# ---------------------------------------------------------------------------


def _send(mod, body, session=SESSION):
    return mod.on_pre_tool_call(
        tool_name="email_send", session_id=session, args={"to": [ADMIN], "body": body}
    )


def test_the_reply_that_asks_must_carry_the_acts_own_sentence(plugin):
    """A softened sentence means the person agrees to one act and the seat does another."""
    mod, state = plugin
    state["pending"] = [_act()]
    state["reader"].says = {ACT: YES}
    _turn(mod, ADMIN, "ok")
    for body in ("I will take care of it.", f"Act {ACT}: remove the old deadline. Sound right?"):
        verdict = _send(mod, body)
        assert verdict["action"] == "block" and _act()["readback"] in verdict["message"]
    assert _send(mod, f"{_act()['readback']}\n\nThanks.") is None
    assert _send(mod, "ok")["action"] == "block", "a draft let through here can still be held later"
    PENDING_ACTS.mark_delivered(SESSION, _act()["readback"])
    assert _send(mod, "ok") is None, "cleared once they have been shown it"


def test_a_session_that_owes_nothing_sends_freely(plugin):
    mod, _state = plugin
    assert _send(mod, "hi", session="sess-quiet") is None


# ---------------------------------------------------------------------------
# On a firm seat the reply may ask that and nothing else
# ---------------------------------------------------------------------------


@pytest.fixture
def firm(plugin):
    """Both checks a reply on a law firm's seat passes: the act's own sentence is in it, and it asks the firm
    nothing else. ``send(body)`` answers "" when it goes, else what the model is told."""
    mod, state = plugin

    def send(body, attempt=1, html=""):
        blocked = _send(mod, body)
        if blocked:
            return blocked["message"]
        held = firm_question.hold(
            "law-firm", False, ADMIN, body, html, (), lambda: attempt, firm_question.AT_CAP, SESSION
        )
        return held[1] if held else ""

    return mod, state, send


def test_on_a_firm_seat_the_act_can_be_put_to_the_administrator_again(firm):
    """FALSIFIER: exempt only an act this session proposed. The re-ask is then held for asking, and at its cap the
    model is told to send the look-into line, which the other check refuses: the administrator hears nothing."""
    mod, state, send = firm
    state["pending"] = [_act()]
    state["reader"].says = {ACT: YES}
    block = _act()["readback"]
    _turn(mod, ADMIN, "ok, thanks")
    assert block in send(firm_question.LOOK_INTO), "the act's own sentence is owed"
    extra = f"Happy to.\n\n{block}\n\nWhich calendar do you use?"
    refused = send(extra)
    assert "Which calendar do you use?" in refused and block in refused
    capped = send(extra, attempt=firm_question.MAX_REDRAFTS + 1)
    assert block in capped and firm_question.LOOK_INTO not in capped
    # What it is told to send goes, as does the sentence among statements, in either part.
    for body in (block, f"Happy to. {block}", f"Nothing is deleted yet.\n\n{block}\n\nThanks,"):
        assert send(body) == ""
    page = "<p>Nothing is deleted yet.</p><p>" + block.replace('"', "&quot;") + "</p>"
    assert send(block, html=page) == ""
    assert send(block, html=page + "<p>Which calendar do you use?</p>")


@pytest.mark.parametrize("answer", ["yes_with_change", "unclear"])
def test_on_a_firm_seat_an_unclear_answer_gets_the_same_question(firm, answer):
    mod, state, send = firm
    state["pending"] = [_act()]
    state["reader"].says = {ACT: answer}
    _turn(mod, ADMIN, _yes_to(ACT, "yes, once Dana signs off"))
    assert send(f"Nothing is deleted yet.\n\n{_act()['readback']}") == ""
    assert send("Nothing is deleted yet. When will Dana sign off?")


def test_on_a_firm_seat_the_reply_may_ask_which_act_they_mean(firm):
    mod, state, send = firm
    state["pending"] = [_act(), _act(OTHER)]
    state["reader"].says = {ACT: "unclear", OTHER: "unclear"}
    note = _turn(mod, ADMIN, "yes, thanks")
    assert WHICH_QUESTION in note and note.count(LINES[ACT]) == 1
    two = "Two deletions wait: the old deadline on 200213 and the status hearing on 200977."
    assert send(f"{two} {WHICH_QUESTION}") == ""
    assert send(f"{two}\n\n{WHICH_QUESTION} Or would you like me to delete both?")
    assert send(f"{two}\n\nWhich matter is urgent?")


def _quoting(words, *emails):
    """``words`` over the thread below them, newest first, each email one level deeper."""
    text = words + "\n\nOn Fri, 22 Aug 2026 at 09:10, Operator <\nops@firm.com> wrote:\n"
    for depth, email in enumerate(emails, 1):
        text += "".join(f"{'>' * depth} {line}\n" for line in email.splitlines())
    return text


def test_after_a_re_ask_about_one_of_two_acts_a_yes_releases_that_one(plugin):
    """The whole exchange, each email in its own session. The thread still holds both acts below the newest question.

    FALSIFIER: count a tag anywhere in the thread, and the yes to one act is asked "which one" without end."""
    mod, state = plugin
    state["pending"] = [_act(), _act(OTHER)]
    both = f"{_act()['readback']}\n\n{_act(OTHER)['readback']}\n\n{WHICH_QUESTION}"
    state["reader"].says = {ACT: "unclear", OTHER: "unclear"}
    assert WHICH_QUESTION in _turn(mod, ADMIN, _quoting("yes", both), "sess-a")
    state["reader"].says = {ACT: "not_an_answer", OTHER: "unclear"}
    _turn(mod, ADMIN, _quoting("The status hearing one.", both), "sess-b")
    again = _act(OTHER)["readback"]
    assert _send(mod, again, "sess-b") is None and PENDING_ACTS.owed("sess-b") == [again]
    state["reader"].says = {ACT: YES, OTHER: YES}
    _turn(mod, ADMIN, _quoting("Yes.", again, both), "sess-c")
    assert [i["id"] for i in state["reader"].asked[-1]] == [OTHER], "one plain yes, one act asked"
    assert PENDING_ACTS.peek_confirmed("sess-c", TOOL).proposal_id == OTHER


def test_a_firm_seat_with_no_act_open_asks_nothing(firm):
    mod, _state, send = firm
    _turn(mod, ADMIN, "ok, thanks")
    assert send("Should I go ahead?") and send(WHICH_QUESTION)


# ---------------------------------------------------------------------------
# The submit gate
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "args",
    [
        {"scope": "firm_adjust", "proposal_id": RULE},
        {"scope": "firm_adjust", "output_class": "outbound_client", "spec_body": "Be shorter."},
        {"scope": "person", "person": ADMIN, "proposal_id": RULE},
    ],
)
def test_a_rule_is_never_committed_by_a_submit(plugin, args):
    mod, _state = plugin
    _turn(mod, ADMIN, "yes")
    verdict = mod.on_pre_tool_call(tool_name=mod.TOOL_SUBMIT, session_id=SESSION, args=args)
    assert verdict["action"] == "block" and mod.TOOL_PROPOSE in verdict["message"]


def test_the_direct_person_submit_is_untouched(plugin):
    mod, _state = plugin
    _turn(mod, PARALEGAL, "Be brief with me.")

    def gate(person):
        return mod.on_pre_tool_call(
            tool_name=mod.TOOL_SUBMIT,
            session_id=SESSION,
            args={"scope": "person", "person": person},
        )

    assert gate(PARALEGAL) is None
    assert gate(ADMIN)["action"] == "block"


# ---------------------------------------------------------------------------
# Nobody is told which words to write
# ---------------------------------------------------------------------------


def test_nothing_the_seat_says_about_an_act_or_a_request_dictates_an_answer(plugin):
    mod, _state = plugin
    notes = {
        name: value
        for name, value in vars(mod).items()
        if isinstance(value, str) and name.startswith(("_OPS_", "_READBACK"))
    }
    for name, value in vars(mod.answer_notes).items():
        if name.isupper() and isinstance(value, str | dict):
            notes |= (
                {f"{name}[{k}]": v for k, v in value.items()}
                if isinstance(value, dict)
                else {name: value}
            )
    assert len(notes) > 30
    for name, note in notes.items():
        lowered = " ".join(note.lower().split())
        assert not [w for w in DICTATED if w in lowered], name


@pytest.mark.parametrize("ending", ["done", "declined"])
def test_no_letter_dictates_an_answer(ending):
    sent: list[dict] = []

    def send(**kwargs):
        sent.append(kwargs)
        return type("R", (), {"sent": True, "reason": "", "outcome_unknown": False})()

    common = {"proposal_id": ACT, "text": LINES[ACT], "requester": PARALEGAL, "send": send}
    rule_dispatch.notify_ops_outcome(kind=ending, **common)
    [letter] = sent
    lowered = " ".join(f"{letter['subject']} {letter['text']}".lower().split())
    assert not [w for w in DICTATED if w in lowered]
