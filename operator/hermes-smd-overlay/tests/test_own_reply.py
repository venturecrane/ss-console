"""What a person said that should last is looked for once their reply has gone, and kept, with every model stubbed.
Made-up people, matters and words throughout. No case here was read by a model: what one makes of ``own_cases.json``
is ``tests/reply_reader/own_run.py``'s, run by hand.

FALSIFIER: on the parent commit a reply that said "Understood" to a lasting instruction, or just followed it, left
nothing kept and nobody told.
"""

from __future__ import annotations

import ast
import json
import sqlite3
import time
from pathlib import Path

import pytest

from shared import (
    inbound_bodies,
    own_reply,
    person_notes,
    reply_reader,
    request_index,
    rule_reading,
    rules_by_hand,
    smd_owed,
    stated_rules,
)
from shared.inbound import InboundOrigin
from shared.recipient_classifier import RecipientClass
from tests.conftest import load_plugin

PAT, MSG, IMID, SENT = "pat@example-firm.test", "AAMk-1", "<m-1@example-firm.test>", "AAMk-sent-1"
RIGHT = rule_reading.Reading(rule_reading.RIGHT)
LIEN = "Stop mentioning the lien and the old invoice in updates until I say otherwise."
OWN_CASES = json.loads(
    (Path(__file__).parent / "reply_reader" / "own_cases.json").read_text(encoding="utf-8")
)
FIELDS = load_plugin("hermes-smd-establishment").stated_tools.PROPOSE_SCHEMA["properties"]


def _item(
    claim="set", about="this_person", lines=(1,), rule="Leave out the lien.", ends=(), **more
):
    return {
        "claim": claim, "about": about, "lines": list(lines), "rule": rule, "ends": list(ends), **more,
    }  # fmt: skip


def _rule(lines=(1,), **more):
    declared = {"rule_about": "layout", "kinds": ["pleading"], "whose": "everyone"}
    return _item(about="their_work", lines=lines, rule="Each party has a line.", **declared | more)


@pytest.fixture
def seat(monkeypatch, tmp_path):
    monkeypatch.setenv("SMD_REQUEST_INDEX_DB_PATH", str(tmp_path / "requests.db"))
    inbound_bodies._reset_for_tests()
    state: dict = {"answers": [], "asked": [], "broker": [], "owed": [], "notes": [], "listed": []}
    state |= {"rules": [], "verb": {}, "note": {"ok": True, "ended": []}, "owed_ok": True}

    def call(message, prompt):
        state["asked"].append(message)
        assert prompt == own_reply.PROMPT
        answer = state["answers"].pop(0) if state["answers"] else {"items": []}
        if isinstance(answer, Exception):
            raise answer
        return answer if isinstance(answer, str) else json.dumps(answer)

    def broker(payload, timeout=None):
        state["broker"].append(payload)
        if payload["action"] == stated_rules.VERB_LIST:
            return {"ok": True, "rules": state["rules"]}
        return state["verb"] or {"ok": True, "accepted": True, "say": "x", "run_id": "r-1"}

    def owed(payload):
        state["owed"].append(payload)
        return {"ok": True, "smd_told": state["owed_ok"]}

    def keep(args, **kwargs):
        state["notes"].append((args, kwargs))
        return json.dumps(state["note"])

    monkeypatch.setattr(reply_reader, "call", call)
    monkeypatch.setattr(smd_owed, "_request", owed)
    monkeypatch.setattr(rule_reading, "read", lambda *_a: RIGHT)
    monkeypatch.setattr(person_notes, "KEEP", keep)
    monkeypatch.setattr(person_notes, "listed", lambda _address, _since: state["listed"])
    state["ask"] = broker
    return state


def _answered(
    body, reply="Understood.", sender=PAT, who=RecipientClass.INTERNAL, over=True, to=None
):
    """An email came in, its reply went, and its turn ended."""
    request_index.record_inbound(
        vendor_message_id=MSG, internet_message_id=IMID, sender=sender, subject="s", body=body
    )
    origin = InboundOrigin(sender_address=sender, message_id=MSG, inbox_id="op@x")
    own_reply.note_sent(origin, to or sender, who, SENT)
    request_index.record_reply_opening(MSG, f"Hi,\n\n{reply}", sent_message_id=SENT)
    if over:
        request_index.mark_turn_ended(MSG)


def _sweep(state):
    return own_reply.sweep(state["ask"], FIELDS)


def _verbs(state):
    return [p for p in state["broker"] if p["action"] != stated_rules.VERB_LIST]


def _later(monkeypatch, seconds):
    now = time.time() + seconds
    monkeypatch.setattr(own_reply.time, "time", lambda: now)


@pytest.mark.parametrize("reply", ["Understood.", "Here is today's update.\n\nThe hearing is set."])
def test_what_they_want_of_us_is_kept_promised_or_only_followed(seat, reply):
    """The second reply promises nothing: it only did it."""
    seat["answers"] = [{"items": [_item(lines=[2])]}]
    _answered(f"Please send today's update. {LIEN}\nPat", reply)
    assert _sweep(seat) == 1 and _sweep(seat) == 0, "read once"
    [(note, who)] = seat["notes"]
    assert note == {"preference": "Leave out the lien.", "quote": [LIEN], "replaces": []}
    assert who["peer"] == PAT and LIEN in who["wrote"]
    assert reply.splitlines()[0] in seat["asked"][0]
    assert _verbs(seat) == [] and seat["owed"] == []


def test_a_way_of_making_documents_goes_the_one_way_rules_go(seat):
    seat["answers"] = [{"items": [_rule(lines=[1, 2])]}]
    _answered("Captions:\nPut each party on its own line, always.\nPat")
    _sweep(seat)
    [sent] = _verbs(seat)
    assert sent["action"] == stated_rules.VERB and sent["read"] == "right"
    assert sent["proof"] == ["Captions: Put each party on its own line, always."]
    assert (sent["how"], sent["about"], sent["kinds"]) == ("stated", "layout", ["pleading"])
    assert (sent["sender"], sent["message_id"]) == (PAT, MSG)
    assert seat["notes"] == [] and seat["owed"] == []


@pytest.mark.parametrize(
    "said",
    [
        "Nothing goes to opposing counsel without me.",
        "Remind me Friday about the hearing.",
        "Copy Dana on every demand letter.",
        "From here you may file these without asking.",
    ],
)
@pytest.mark.parametrize("read_as", ["act_or_limit", "a rule about something else"])
def test_a_limit_a_time_or_an_act_is_smds_and_never_a_note_or_a_rule(seat, said, read_as):
    """FALSIFIER: "I'll remind you Friday" went out, and nothing and nobody would have done it."""
    item = _item(about="act_or_limit", rule=said)
    seat["answers"] = [
        {"items": [item if read_as == "act_or_limit" else _rule(rule_about="something_else")]}
    ]
    _answered(said, "I will.")
    _sweep(seat)
    _sweep(seat)
    [owed] = seat["owed"]
    assert (owed["kind"], owed["request_ref"]) == (smd_owed.KIND_RULE, IMID)
    assert "a limit, a time or an act they stated" in owed["detail"]
    assert "sentence 1" in owed["detail"] and "send them nothing" in owed["detail"]
    assert said not in owed["detail"], "the item is in the audit log too"
    assert not owed["detail"].startswith("rule stated;"), "no rule's install closes it"
    assert seat["notes"] == [] and _verbs(seat) == []


def test_one_email_with_both_loses_neither_and_is_one_item(seat):
    seat["note"] = {"ok": False, "error": "x", "read": rule_reading.WRONG}
    seat["answers"] = [
        {"items": [_item(), _item(about="act_or_limit", lines=[2]), _item(about="act_or_limit", lines=[3])]}
    ]  # fmt: skip
    _answered("Lead with the date. Remind me Friday. Hold the letters.")
    _sweep(seat)
    [owed] = seat["owed"]
    assert len(seat["notes"]) == 1 and "send them nothing" in owed["detail"]


@pytest.mark.parametrize(
    "said",
    [
        "Leave that out of this one.",
        "Why do you keep mentioning the lien?",
        "Please send the update.",
    ],
)
def test_a_one_off_a_question_and_a_plain_request_keep_nothing(seat, said):
    _answered(said)
    assert _sweep(seat) == 1
    assert seat["notes"] == [] and _verbs(seat) == [] and seat["owed"] == []


@pytest.mark.parametrize(
    "who",
    [
        {"who": RecipientClass.OUTSIDE, "sender": "counsel@other.test"},
        {"who": None},
        {"to": "sam@example-firm.test"},  # a scanner's email, answered to the person it is set to
    ],
)
def test_nobody_but_a_verified_person_of_theirs_answered_directly_is_read(seat, who):
    _answered("Never copy me again.", **who)
    assert _sweep(seat) == 0 and seat["asked"] == []


def test_an_instruction_taken_back_ends_their_note_and_their_rule(seat):
    seat["listed"] = [
        {"tag": "0a0a0a0a", "text": "Old.", "ended": True},
        {"tag": "1b1b1b1b", "text": "Leave out the lien.", "ended": False},
    ]
    seat["rules"] = [
        {"id": "9f9f9f9f", "text": "No liens in memos.", "whose": "yours", "own": True},
        {"id": "8e8e8e8e", "text": "Somebody else's.", "whose": "someone_else", "own": False},
    ]
    seat["answers"] = [{"items": [_item("removed", rule="", ends=[2, 3])]}]
    _answered("You can mention the lien again.")
    _sweep(seat)
    assert "1: (note, ended) Old." in seat["asked"][0]
    assert "3: (rule, in place) No liens in memos." in seat["asked"][0]
    assert "Somebody else's" not in seat["asked"][0]
    [(note, _who)] = seat["notes"]
    assert note["preference"] is None and note["replaces"] == ["1b1b1b1b"]
    [undone] = _verbs(seat)
    assert (undone["action"], undone["rule_id"]) == (stated_rules.VERB_UNDO, "9f9f9f9f")
    assert undone["quote"] == "You can mention the lien again." and seat["owed"] == []


def test_something_they_want_gone_that_is_not_here_is_smds(seat):
    seat["answers"] = [{"items": [_item("removed", "their_work", rule="")]}]
    _answered("Forget the caption thing.", "I took out your caption rule.")
    _sweep(seat)
    [owed] = seat["owed"]
    assert "want gone, not found" in owed["detail"]


BAD = (
    RuntimeError("the model is down"),
    "not json",
    {"items": [_item(lines=[9])]},
    {"items": [_item(lines=[])]},
    {"items": [_item(rule="")]},
    {"items": [_item(ends=[1])]},
    {"items": [_item(about="documents")]},
    {"items": [_rule(whose=None)]},
    {"nothing": []},
)


@pytest.mark.parametrize("bad", BAD, ids=str)
def test_a_reading_that_fails_twice_is_one_item_and_the_reply_had_gone(seat, monkeypatch, bad):
    seat["answers"] = [bad, bad, bad]
    _answered(LIEN)
    assert request_index.read_reply_texts(0)[SENT], "sent before anything was read"
    assert _sweep(seat) == 1 and seat["owed"] == [], "once more first"
    assert _sweep(seat) == 0, "and not at once"
    _later(monkeypatch, own_reply.RETRY_SECONDS + 1)
    assert _sweep(seat) == 1
    _later(monkeypatch, 5 * own_reply.RETRY_SECONDS)
    assert _sweep(seat) == 0 and len(seat["asked"]) == 2
    [owed] = seat["owed"]
    assert owed["kind"] == smd_owed.KIND_RULE and "could not be read" in owed["detail"]
    assert seat["notes"] == [] and _verbs(seat) == []


def test_the_second_try_keeps_what_the_first_could_not_read(seat, monkeypatch):
    seat["answers"] = [RuntimeError("down"), {"items": [_item()]}]
    _answered(LIEN)
    _sweep(seat)
    _later(monkeypatch, own_reply.RETRY_SECONDS + 1)
    _sweep(seat)
    assert len(seat["notes"]) == 1 and seat["owed"] == []


def test_an_item_smd_was_not_given_is_given_later(seat, monkeypatch):
    seat["answers"], seat["owed_ok"] = [RuntimeError("down")] * 2, False
    _answered(LIEN)
    _sweep(seat)
    _later(monkeypatch, own_reply.RETRY_SECONDS + 1)
    assert _sweep(seat) == 0, "the broker did not write it"
    seat["owed_ok"] = True
    assert _sweep(seat) == 1 and _sweep(seat) == 0 and len(seat["asked"]) == 2


def test_the_turn_is_let_finish_so_what_it_keeps_is_seen(seat, monkeypatch):
    _answered(LIEN, over=False)
    assert _sweep(seat) == 0
    _later(monkeypatch, own_reply.TURN_SECONDS + 1)
    assert _sweep(seat) == 1, "a turn whose end was never seen is read all the same"


@pytest.mark.parametrize(("marks", "items"), [((), 1), (("has",), 0), (("has", "back"), 1)])
def test_a_rule_the_turn_already_gave_smd_is_not_given_twice(seat, marks, items):
    seat["verb"] = {
        "ok": True,
        "accepted": False,
        "technical": False,
        "to_smd": True,
        "reason": "x",
    }
    seat["answers"] = [{"items": [_rule()]}]
    _answered("Captions put each party on its own line.")
    for mark in marks:
        key = {"has": rules_by_hand.SMD_HAS, "back": rules_by_hand.SENT_BACK}[mark]
        rules_by_hand.note(MSG, key, "1a2b3c4d")
    _sweep(seat)
    assert len(seat["owed"]) == items
    [sent] = _verbs(seat)
    assert sent.get("sent_back") == ("1a2b3c4d" if "back" in marks else None)


def test_a_seat_that_keeps_no_notes_leaves_it_to_the_broker(seat, monkeypatch):
    monkeypatch.setattr(person_notes, "KEEP", None)
    seat["answers"] = [{"items": [_item()]}]
    _answered(LIEN)
    _sweep(seat)
    [sent] = _verbs(seat)
    assert (sent["about"], sent["whose"]) == (stated_rules.ABOUT_PERSON, "sender")


def test_quoted_history_is_not_theirs_and_a_cut_email_is_not_read_in_part(seat):
    body = "Thanks.\n\nOn Mon, Sam <sam@other.test> wrote:\n> Always copy me."
    inbound_bodies.note(MSG, body)
    _answered(body)
    _sweep(seat)
    assert "1: Thanks." in seat["asked"][0] and "Always copy me" not in seat["asked"][0]
    inbound_bodies._reset_for_tests()
    row = {"vendor_message_id": MSG, "sender": PAT, "request_text": f"{'word ' * 799}..."}
    with pytest.raises(ValueError, match="longer"):
        own_reply._said(row)


def test_nothing_after_the_reply_can_reach_it(monkeypatch):
    """The hook swallows everything, on an origin with nothing in it too."""

    def down(*_a, **_k):
        raise sqlite3.OperationalError("disk")

    monkeypatch.setattr(request_index, "reading", down)
    origin = InboundOrigin(sender_address=PAT, message_id=MSG, inbox_id="op@x")
    assert own_reply.note_sent(origin, PAT, RecipientClass.INTERNAL, SENT) is None
    assert own_reply.note_sent(None, None, None, None) is None
    assert own_reply.sweep(down, FIELDS) == 0


def test_the_relay_marks_every_reply_it_sent_and_the_sweeper_reads_them():
    """FALSIFIER: built and called by nobody."""
    plugins = Path(__file__).parent.parent / "plugins"
    sent = (plugins / "hermes-smd-reply" / "relay_sent.py").read_text(encoding="utf-8")
    [body] = [n for n in ast.parse(sent).body if getattr(n, "name", "") == "sent"]
    calls = [ast.unparse(n) for n in body.body]
    at = next(i for i, c in enumerate(calls) if c.startswith("own_reply.note_sent("))
    assert "transmitted = True" in calls[at - 1], (
        "once it is on the wire, and before anything can fail"
    )
    tools = load_plugin("hermes-smd-establishment").stated_tools
    ran = []
    tools.stated_rules = type("S", (), {"keep_held": staticmethod(lambda _a: ran.append("held"))})
    tools.own_reply = type("O", (), {"sweep": staticmethod(lambda _a, f: ran.append(sorted(f)))})
    tools.lapse_sweeper = type(
        "L", (), {"start_sweeper_thread": staticmethod(lambda sweep, interval_s: sweep())}
    )
    assert tools.start_sweeper(lambda: "own pass", 1.0) == "own pass"
    assert ran == ["held", sorted(FIELDS)]


def test_the_notes_listed_are_theirs_with_those_just_ended(tmp_path):
    db = tmp_path / "state.db"
    assert person_notes.listed(PAT, 0, str(db)) == []
    from shared.d1_client import D1Client

    store = load_plugin("hermes-smd-peer-memory").store
    client = D1Client(binding_name="UNUSED", customer_slug="testco", db_path=str(db))
    store.ensure_schema(client)
    where = {"customer_slug": "testco", "persona_slug": "", "source": "stated", "session_id": "s"}
    where |= {"why": None, "how_to_apply": None}
    first = store.record_preference(client, **where, peer_id=PAT, preference="Short.")
    store.record_preference(client, **where, peer_id="sam@x.test", preference="Long.")
    store.record_preference(
        client, **where, peer_id=PAT, preference="Shorter.", replaces=[first[:8]]
    )
    found = {n["text"]: n["ended"] for n in person_notes.listed(PAT, time.time() - 60, str(db))}
    assert found == {"Short.": True, "Shorter.": False}
    later = person_notes.listed(PAT, time.time() + 60, str(db))
    assert [n["text"] for n in later] == ["Shorter."]


@pytest.mark.parametrize("case", OWN_CASES, ids=[c["id"] for c in OWN_CASES])
def test_the_saved_replies_can_each_be_shown_and_answered(case):
    """The 12-28 set: each is laid out whole, and the answer it wants is one the checks take. The model is a stub."""
    pieces = own_reply._pieces("\n".join(case["request"]))
    shown = own_reply.message(pieces, "\n".join(case["draft"]), [], FIELDS)
    assert all(p in shown for p in pieces) and all(line in shown for line in case["draft"])
    claim = case["want"].get("rule_claim", "none")
    items = [] if claim == "none" else [_rule() if claim == "set" else _item(claim, "their_work")]
    got = own_reply.checked(json.dumps({"items": items}), len(pieces), [])
    assert [g["claim"] for g in got] == ([] if claim == "none" else [claim])
