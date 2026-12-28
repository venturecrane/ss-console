"""An act held for an administrator's go-ahead, at the establishment plugin's seam.

``shared/rule_confirm`` decides what a reply did; this file is what the SEAT does
with that decision (ss-console#2529, operator-own-matter): it binds the approval to
the one act the administrator read, puts an unclear answer to them again as a plain
question, and never lets the reply that asks carry anything but the broker's own
sentence. A standing rule takes none of this: it waits for nobody
(``test_stated_rules.py``).

FALSIFIERS. Let an old rule quoted in the thread be read first and the act the yes
was meant for is never released. Drop the seat's memory that it asked which act, and "the hearing
one" is answered with nothing.
"""

from __future__ import annotations

import pytest

from shared import rule_dispatch, smd_owed
from shared.inbound import SESSION_INBOUND_ORIGIN, SESSION_TAINT
from shared.pending_acts import PENDING_ACTS
from tests.conftest import load_plugin
from tests.rule_turns import bound_turn

ADMIN = "chris@firm.com"
SECOND_ADMIN = "dana@firm.com"
PARALEGAL = "sarah@firm.com"
COLLEAGUE = "lee@firm.com"
SESSION = "sess-1"
TOOL = "mcp_smokeball_delete_events"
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
def plugin(monkeypatch, tmp_path):
    mod = load_plugin("hermes-smd-establishment")
    state: dict = {"pending": [], "requests": [], "owed": []}

    def fake_broker_request(payload):
        state["requests"].append(payload)
        if payload.get("action") == "establish_pending":
            return {"ok": True, "pending": list(state["pending"])}
        return {"ok": True, "run_id": "run-1"}

    def owed(payload):
        state["owed"].append(payload)
        return {"ok": True, "smd_told": True}

    monkeypatch.setattr(mod, "_broker_request", fake_broker_request)
    monkeypatch.setattr(smd_owed, "_request", owed)
    monkeypatch.setenv("SMD_ADMIN_POSSESSION_DB_PATH", str(tmp_path / "possession.db"))
    monkeypatch.setattr(mod, "CustomerConfig", _FakeCustomerConfig)

    def clear():
        for register in (mod._ADMIN_STASH, mod._READBACK_OWED, mod._ASKED_WHICH, PENDING_ACTS):
            register.clear()
        SESSION_INBOUND_ORIGIN._origins.clear()
        SESSION_TAINT._tainted.clear()

    clear()
    yield mod, state
    clear()


def _turn(mod, sender, message, session=SESSION):
    bound_turn(session, sender, f"AAMk{session}=")  # the email that opened this turn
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


@pytest.mark.parametrize("words", ["yes", "go ahead", "Sounds good, go ahead.", "please do"])
def test_an_administrators_plain_yes_releases_exactly_the_act_it_answers(plugin, words):
    mod, state = plugin
    state["pending"] = [_act(), _act(OTHER)]
    context = _turn(mod, ADMIN, _yes_to(OTHER, words))
    confirmed = PENDING_ACTS.peek_confirmed(SESSION, TOOL)
    assert confirmed is not None and confirmed.proposal_id == OTHER
    assert confirmed.payload == _act(OTHER)["payload"] and confirmed.confirmed_by == ADMIN
    assert TOOL in context and ACT not in context


#: A yes the way people write one: warm words, their signature, the thread below it.
SIGNED = (
    "Sure, thanks!\n\nDana Whitfield\nPartner | Example Law, LLP\n(555) 010-0199\n"
    "This email may be privileged.\n\n"
    "From: Operator <ops@firm.com>\nSent: Thursday, August 21, 2026 6:04 PM\n"
    f"To: Sarah Quill <{PARALEGAL}>; Dana Whitfield <{SECOND_ADMIN}>\nSubject: RE: 200213\n\n"
    f"[act {ACT}] {LINES[ACT]}\n\n"
    f"From: Sarah Quill <{PARALEGAL}>\nSubject: 200213\n\nPlease take the old deadline off.\n"
)


def test_a_second_administrators_warm_signed_yes_releases_the_act(plugin):
    """Neither the person who asked nor the first administrator: any administrator's yes counts."""
    mod, state = plugin
    state["pending"] = [_act()]
    _turn(mod, SECOND_ADMIN, SIGNED)
    confirmed = PENDING_ACTS.peek_confirmed(SESSION, TOOL)
    assert confirmed is not None and confirmed.proposal_id == ACT
    assert confirmed.confirmed_by == SECOND_ADMIN


def test_the_same_yes_from_a_colleague_releases_nothing_and_gets_no_note(plugin):
    """The broker lists a colleague only what they asked for themselves, so this one is told nothing."""
    mod, state = plugin
    state["pending"] = []
    quiet = _turn(mod, COLLEAGUE, SIGNED)
    assert PENDING_ACTS.peek_confirmed(SESSION, TOOL) is None
    assert ACT not in quiet and "administrator can" not in quiet
    # Even if a listing handed them the act, their yes releases nothing.
    state["pending"] = [_act()]
    _turn(mod, COLLEAGUE, SIGNED)
    assert PENDING_ACTS.peek_confirmed(SESSION, TOOL) is None


def test_one_yes_to_an_email_that_asked_about_two_acts_releases_neither(plugin):
    mod, state = plugin
    state["pending"] = [_act(), _act(OTHER)]
    message = _yes_to(ACT) + f"> [act {OTHER}] {LINES[OTHER]}\n"
    context = _turn(mod, ADMIN, message)
    assert PENDING_ACTS.peek_confirmed(SESSION, TOOL) is None
    assert LINES[ACT] in context and LINES[OTHER] in context and "which one" in context


def test_nobody_elses_yes_releases_anything(plugin):
    """Not even that of the person who asked for it."""
    mod, state = plugin
    state["pending"] = [_act()]
    for message in (_yes_to(ACT), "yes"):
        context = _turn(mod, PARALEGAL, message)
        assert PENDING_ACTS.peek_confirmed(SESSION, TOOL) is None
        assert "only an Operator administrator can" in context


def test_a_declined_act_says_so_and_does_nothing(plugin):
    mod, state = plugin
    state["pending"] = [_act()]
    context = _turn(mod, ADMIN, f"no, leave it on the calendar [act {ACT}]")
    assert "did NOT agree" in context
    assert PENDING_ACTS.peek_confirmed(SESSION, TOOL) is None


def test_a_yes_to_nothing_in_particular_is_asked_about_the_one_open_act(plugin):
    mod, state = plugin
    state["pending"] = [_act()]
    context = _turn(mod, ADMIN, "ok, thanks")
    assert PENDING_ACTS.peek_confirmed(SESSION, TOOL) is None
    assert _act()["readback"] in context


def test_several_open_acts_are_described_and_the_next_email_may_name_one(plugin):
    mod, state = plugin
    state["pending"] = [_act(), _act(OTHER)]
    asked = _turn(mod, ADMIN, "yes, thanks")
    assert LINES[ACT] in asked and LINES[OTHER] in asked and "which one" in asked
    # "the hearing one" is neither a yes nor a tag; it answers the question just asked.
    named = _turn(mod, ADMIN, "The status hearing one.")
    assert LINES[OTHER] in named
    assert PENDING_ACTS.peek_confirmed(SESSION, TOOL) is None, "naming one is not a yes to it"
    # Once: an email about something else is not chased with the list.
    assert LINES[OTHER] not in _turn(mod, ADMIN, "Can you pull the Reyes file?")


def test_an_ordinary_turn_never_asks_the_broker_what_is_open(plugin):
    """This runs on every attributed turn. A message with no tag and no
    affirmative cannot be an answer, so it costs no round trip."""
    mod, state = plugin
    state["pending"] = [_act()]
    _turn(mod, ADMIN, "Please draft the demand letter for the Reyes matter.")
    assert _listings(state) == []


def test_a_broker_that_cannot_answer_costs_the_turn_nothing(plugin, monkeypatch):
    """An unrecognized answer means the person is asked again; a raised exception
    means a turn that fails because somebody said yes."""
    mod, _state = plugin

    def broken(_payload):
        raise RuntimeError("socket gone")

    monkeypatch.setattr(mod, "_broker_request", broken)
    assert _turn(mod, ADMIN, _yes_to(ACT))
    assert PENDING_ACTS.peek_confirmed(SESSION, TOOL) is None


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
    old = f"> [rule {RULE}] In client letters, be shorter.\n"
    asked = _turn(mod, ADMIN, f"yes\n\n{old}")
    assert _act()["readback"] in asked and PENDING_ACTS.peek_confirmed(SESSION, TOOL) is None
    _turn(mod, ADMIN, _yes_to(ACT) + old)
    assert PENDING_ACTS.peek_confirmed(SESSION, TOOL).proposal_id == ACT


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
    _turn(mod, ADMIN, "ok")
    for body in ("I will take care of it.", f"Act {ACT}: remove the old deadline. Sound right?"):
        verdict = _send(mod, body)
        assert verdict["action"] == "block" and _act()["readback"] in verdict["message"]
    assert _send(mod, f"{_act()['readback']}\n\nThanks.") is None
    assert _send(mod, "ok") is None, "cleared once they have been shown it"


def test_a_session_that_owes_nothing_sends_freely(plugin):
    mod, _state = plugin
    assert _send(mod, "hi", session="sess-quiet") is None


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
        if isinstance(value, str)
        and name.startswith(("_ASK_", "_ACT_", "_OPS_", "_DECLINED", "_READBACK"))
    }
    notes |= {f"_ASK_NOTES[{k}]": v for k, v in mod._ASK_NOTES.items()}
    assert len(notes) > 15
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
