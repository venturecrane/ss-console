"""What a person said that should last is looked for once their reply has gone, and kept, with every model stubbed.
Made-up people, matters and words throughout. No case here was read by a model: what one makes of ``own_cases.json``
is ``tests/reply_reader/own_run.py``'s, run by hand.

FALSIFIER: on the parent commit a reply that said "Understood" to a lasting instruction, or just followed it, left
nothing kept and nobody told.
"""

from __future__ import annotations

import contextlib
import json
import sqlite3
import time
from pathlib import Path
from unittest import mock

import pytest
from core.gatekeeper import inbound_bodies
from core.gatekeeper.inbound import InboundOrigin
from core.knowledge_base import notes_store

from shared import (
    own_reply,
    person_notes,
    reply_reader,
    request_index,
    rule_reading,
    rules_by_hand,
    smd_owed,
    stated_rules,
)
from shared.recipient_classifier import RecipientClass
from tests.conftest import load_plugin

PAT, MSG, IMID, SENT = "pat@example-firm.test", "AAMk-1", "<m-1@example-firm.test>", "AAMk-sent-1"
RIGHT = rule_reading.Reading(rule_reading.RIGHT)
LIEN = "Stop mentioning the lien and the old invoice in updates until I say otherwise."
OWN_CASES = json.loads(
    (Path(__file__).parent / "reply_reader" / "own_cases.json").read_text(encoding="utf-8")
)
FIELDS = load_plugin("hermes-smd-establishment").stated_tools.propose_schema()["properties"]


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
    own_reply._unwritten.clear()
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
    body, reply="Understood.", sender=PAT, who=RecipientClass.INTERNAL, over=True, to=None, mid=MSG
):
    """An email came in, its reply went, and its turn ended. ``mid``: another email's id."""
    request_index.record_inbound(
        vendor_message_id=mid, internet_message_id=IMID, sender=sender, subject="s", body=body
    )
    origin = InboundOrigin(sender_address=sender, message_id=mid, inbox_id="op@x")
    own_reply.note_sent(origin, to or sender, who, SENT)
    request_index.record_reply_opening(mid, f"Hi,\n\n{reply}", sent_message_id=SENT)
    if over:
        request_index.mark_turn_ended(mid)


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


def _passes_while_reading(seat, monkeypatch, *, passes, fails):
    """The first reading failed and the second is made; while it is under way other passes come, a minute apart, as a
    second loop's would. What each of them did."""
    seat["answers"] = [RuntimeError("503")]
    _answered(LIEN)
    assert _sweep(seat) == 1
    _later(monkeypatch, own_reply.RETRY_SECONDS + 1)
    stub, did = reply_reader.call, []

    def slow(asked, prompt):
        for _ in range(passes):
            _later(monkeypatch, 60)
            did.append(_sweep(seat))
        if fails:
            raise TimeoutError("no answer")
        return stub(asked, prompt)

    seat["answers"] = [{"items": [_item(), _item(about="act_or_limit")]}]
    monkeypatch.setattr(reply_reader, "call", slow)
    assert _sweep(seat) == 1
    return did


@pytest.mark.parametrize("passes", [1, 3])
def test_a_pass_during_the_second_reading_files_nothing_and_loses_nothing(
    seat, monkeypatch, passes
):
    """FALSIFIER: a second try that had STARTED was taken for one that had failed, so the other pass filed "could not
    be read" and what the good reading had for SMD was dropped behind it (2026-12-31)."""
    assert _passes_while_reading(seat, monkeypatch, passes=passes, fails=False) == [0] * passes
    assert [note["preference"] for note, _who in seat["notes"]] == ["Leave out the lien."]
    [item] = seat["owed"]
    assert "a limit, a time or an act" in json.dumps(item) and "could not be read" not in str(item)
    _later(monkeypatch, 5 * own_reply.RETRY_SECONDS)
    assert _sweep(seat) == 0 and len(seat["owed"]) == 1


def test_a_second_reading_that_fails_beside_other_passes_is_one_item(seat, monkeypatch):
    assert _passes_while_reading(seat, monkeypatch, passes=2, fails=True) == [0, 0]
    [item] = seat["owed"]
    assert "could not be read" in json.dumps(item) and seat["notes"] == []
    _later(monkeypatch, 5 * own_reply.RETRY_SECONDS)
    assert _sweep(seat) == 0 and len(seat["owed"]) == 1


def test_two_passes_that_saw_one_email_waiting_make_one_reading(seat):
    """Both looked before either had marked it: the try is the first one's."""
    _answered(LIEN)
    rows = [{**r, "reply": "Understood."} for r in own_reply._waiting(0) * 2]
    for row in rows:
        own_reply._step(row, seat["ask"], FIELDS, True)
    assert len(seat["asked"]) == 1 and seat["owed"] == []


@pytest.mark.parametrize("may_read", [True, False])
def test_a_process_that_died_in_its_second_reading_still_leaves_smd_the_item(
    seat, monkeypatch, may_read
):
    """Said once the reading can no longer be running, whether or not learning has anything left to spend: an old
    email's reading may be under way when the last of it goes."""
    _answered(LIEN)
    _later(monkeypatch, own_reply.UNREAD_MAX_SECONDS)
    [row] = own_reply._waiting(0)
    assert all(own_reply._mark(row, key) for key in own_reply.TRIES)
    _later(monkeypatch, own_reply.RETRY_SECONDS - 5)
    assert own_reply.sweep(seat["ask"], FIELDS, may_read) == 0 and seat["owed"] == []
    _later(monkeypatch, 10)
    assert own_reply.sweep(seat["ask"], FIELDS, may_read) == 1
    [item] = seat["owed"]
    assert "could not be read" in json.dumps(item) and seat["asked"] == []


def test_an_item_smd_was_not_given_is_given_later(seat, monkeypatch):
    seat["answers"], seat["owed_ok"] = [RuntimeError("down")] * 2, False
    _answered(LIEN)
    _sweep(seat)
    _later(monkeypatch, own_reply.RETRY_SECONDS + 1)
    assert _sweep(seat) == 1 and _sweep(seat) == 0, "the broker did not write it: not at once"
    seat["owed_ok"] = True
    _later(monkeypatch, 2 * own_reply.RETRY_SECONDS + 2)
    assert _sweep(seat) == 1 and _sweep(seat) == 0 and len(seat["asked"]) == 2


def test_an_item_that_cannot_be_written_lets_the_next_email_be_read(seat, monkeypatch):
    """FALSIFIER: the oldest email was tried again every pass, and no later one was read for up to a week."""
    seat["answers"], seat["owed_ok"] = [{"items": [_item("removed", rule="")]}], False
    _answered("Forget the caption thing.")
    assert _sweep(seat) == 1
    _later(monkeypatch, own_reply.RETRY_SECONDS + 1)
    assert _sweep(seat) == 1 and len(seat["owed"]) == 2, "two tries"
    _answered(LIEN, mid="AAMk-2")
    seat["answers"] = [{"items": [_item()]}]
    _later(monkeypatch, 2 * own_reply.RETRY_SECONDS + 1200)
    assert _sweep(seat) == 1 and len(seat["notes"]) == 1 and len(seat["owed"]) == 2
    seat["owed_ok"] = True
    _later(monkeypatch, 2 * own_reply.RETRY_SECONDS + own_reply.OWED_LATER_SECONDS)
    assert _sweep(seat) == 1 and _sweep(seat) == 0, "and it is not lost"


def test_a_stop_between_the_item_and_its_mark_writes_the_same_item_again(seat, monkeypatch):
    """The broker writes one item for the same words of the same email (``rule_owed_close.record_verb``). FALSIFIER:
    the email was read a second time, and what that said of it was a second item."""
    seat["answers"] = [{"items": [_item("removed", rule="")]}, {"items": [_rule(), _rule()]}]
    _answered("Forget the caption thing.")
    real = own_reply._mark

    def stops(row, key):
        if key == own_reply.DONE:
            raise SystemExit
        return real(row, key)

    monkeypatch.setattr(own_reply, "_mark", stops)
    with pytest.raises(SystemExit):
        _sweep(seat)
    monkeypatch.setattr(own_reply, "_mark", real)
    _later(monkeypatch, own_reply.RETRY_SECONDS + 1)
    assert _sweep(seat) == 1 and _sweep(seat) == 0
    assert len(seat["owed"]) == 2 and seat["owed"][0] == seat["owed"][1] and len(seat["asked"]) == 1


def test_only_so_many_things_are_acted_on_for_one_email(seat):
    seat["answers"] = [{"items": [_item(lines=[n]) for n in range(1, 9)]}]
    _answered("\n".join(f"Always do thing {n}." for n in range(1, 9)))
    _sweep(seat)
    assert len(seat["notes"]) == own_reply.ITEMS_MAX
    [owed] = seat["owed"]
    assert "3 more things they said" in owed["detail"]


def test_with_nothing_left_to_spend_an_email_waits_and_is_smds_before_its_words_go(
    seat, monkeypatch
):
    _answered(LIEN)
    assert own_reply.sweep(seat["ask"], FIELDS, False) == 0 and seat["asked"] == []
    _later(monkeypatch, own_reply.UNREAD_MAX_SECONDS + 1)
    assert own_reply.sweep(seat["ask"], FIELDS, False) == 1 and seat["asked"] == []
    [owed] = seat["owed"]
    assert "could not be read" in owed["detail"]


NOTE = {"tag": "1b1b1b1b", "text": "Leave out the lien.", "ended": False}
RULE_KEPT = {"id": "9f9f9f9f", "text": "No liens in memos.", "whose": "yours", "own": True}
NO = {"ok": True, "accepted": False, "technical": False, "to_smd": True, "reason": "x"}


@pytest.mark.parametrize("refused", [False, True])
def test_a_note_that_takes_the_place_of_a_rule_ends_it_by_the_rules_own_route(seat, refused):
    """FALSIFIER: only the notes it replaced were ended, so the old rule stayed in force and nobody was told."""
    seat["rules"], seat["verb"] = [RULE_KEPT], NO if refused else {}
    seat["answers"] = [{"items": [_item(ends=[1])]}]
    _answered("Mention the lien to me, just not in memos to me.")
    _sweep(seat)
    [undone] = _verbs(seat)
    assert (undone["action"], undone["rule_id"]) == (stated_rules.VERB_UNDO, "9f9f9f9f")
    assert [n["replaces"] for n, _ in seat["notes"]] == [[]]
    assert [("still in place" in o["detail"]) for o in seat["owed"]] == ([True] if refused else [])


@pytest.mark.parametrize(
    ("verb", "note", "ended", "owed"),
    [
        ({}, {"ok": True}, True, ""),
        ({}, {"ok": False}, True, "still in place"),
        (NO, {"ok": True}, False, "a rule they stated, not kept"),
        ({"ok": True, "accepted": True, "declined": True}, {"ok": True}, False, ""),
        ({"ok": True, "accepted": True, "held": "1a"}, {"ok": True}, False, "is in place"),
        (
            {"ok": True, "accepted": True, "candidate": True, "proposal_id": "1a"},
            {"ok": True},
            False,
            "is in place",
        ),
    ],
    ids=["ended", "note-refuses", "rule-refused", "no-rule", "held", "candidate"],
)
def test_a_rule_that_takes_the_place_of_a_note_ends_it_once_it_is_kept(
    seat, verb, note, ended, owed
):
    seat["listed"], seat["verb"], seat["note"] = [NOTE], verb, note
    seat["answers"] = [{"items": [_rule(ends=[1])]}]
    _answered("Everyone's pleadings: each party on its own line.")
    _sweep(seat)
    assert [(n["preference"], n["replaces"]) for n, _ in seat["notes"]] == (
        [(None, ["1b1b1b1b"])] if ended else []
    )
    assert [owed in o["detail"] for o in seat["owed"]] == ([True] if owed else [])


OLD = "Always copy me."
QUOTED = {
    "gmail": f"Thanks.\n\nOn Mon, Dec 28, 2026 at 9:14 AM Pat Doe <{PAT}> wrote:\n\n> {OLD}\n> Pat",
    "outlook": f"Thanks.\n\nFrom: Pat Doe <{PAT}>\nSent: Monday, December 28, 2026 9:14 AM\nTo: Operator\n"
    f"Subject: Updates\n\n{OLD}\nPat",
    "outlook-rule": f"Thanks.\n\n________________________________\nFrom: Pat Doe <{PAT}>\nSent: Monday\n"
    f"To: Operator\nSubject: Updates\n\n{OLD}",
    "forward": f"Thanks.\n\n---------- Forwarded message ---------\nFrom: Pat Doe <{PAT}>\nDate: Mon, Dec 28\n"
    f"Subject: Updates\nTo: Sam <sam@other.test>\n\n{OLD}",
    "inline": f"On Mon, Dec 28, 2026 at 9:14 AM Operator <op@x.test> wrote:\n\n> Shall I go on?\n\nThanks.\n\n> {OLD}",
}


@pytest.mark.parametrize("app", QUOTED)
def test_what_they_wrote_in_an_earlier_email_is_not_read_again(seat, app):
    """Their own earlier instruction, since taken back perhaps, sits quoted under each later reply. FALSIFIER: the
    whole message was read as said now, so it was kept again after every reply in the thread."""
    inbound_bodies.note(MSG, QUOTED[app])
    _answered(QUOTED[app])
    _sweep(seat)
    [asked] = seat["asked"]
    assert "Thanks." in asked.split("REPLY")[0] and OLD not in asked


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


def test_what_the_mail_provider_says_is_new_is_what_they_said(seat):
    """A quote no mark of ours finds: AgentMail had cut it, and the broker reads the same text."""
    inbound_bodies.note(MSG, f"Thanks.\n\nPat wrote\n{OLD}", "Thanks.")
    _answered("Thanks.")
    _sweep(seat)
    assert "1: Thanks." in seat["asked"][0] and OLD not in seat["asked"][0]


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


@pytest.mark.parametrize("error", [None, RuntimeError])
def test_a_reply_is_committed_and_on_the_ledger_before_it_is_marked(monkeypatch, error):
    """FALSIFIER: the mark was made between the send and both, outside what traces a fault there, so a fault in it left
    the email free to be answered twice."""
    relay_sent = load_plugin("hermes-smd-reply").relay_sent
    did: list[str] = []

    class Plugin:
        """The plugin's own names, each saying it was called."""

        _CURRENT_CALL = _ACT_BODIES = _WORKING_DRAFTS = mock.Mock()

        def __getattr__(self, name):
            return lambda *_a, **_k: did.append(name)

    def reading(*_a):
        did.append("marked")
        if error:
            raise error("the index is gone")

    monkeypatch.setattr(relay_sent, "_plugin", Plugin())
    monkeypatch.setattr(relay_sent, "sent_metadata", lambda *_a: {})
    monkeypatch.setattr(own_reply.request_index, "reading", reading)
    monkeypatch.setattr(relay_sent.reply_sent, "notify", lambda *_a: did.append("notified"))
    origin = InboundOrigin(sender_address=PAT, message_id=MSG, inbox_id="op@x")
    who = RecipientClass.INTERNAL
    relay_sent.sent("s", origin, "k", PAT, "", ("Hi", ""), (None, None), "m", "a", who, True)
    assert did == ["_commit_reply", "_emit_reply_event", "marked", "notified", "_discard_drafts"]


def _threads(monkeypatch, may):
    """The establishment plugin's threads as it starts them, each ``(name, its pass)``, and what learning ran."""
    tools = load_plugin("hermes-smd-establishment").stated_tools
    threads, ran = [], []
    monkeypatch.setattr(tools.stated_rules, "keep_held", lambda _a: ran.append("held"))
    monkeypatch.setattr(tools.own_reply, "sweep", lambda _a, f, m: ran.append((sorted(f), m)))
    monkeypatch.setattr(tools.cost_breaker, "learning", lambda: contextlib.nullcontext(may))

    def start(*, sweep, interval_s, name="letters"):
        threads.append((name, sweep))
        return name

    monkeypatch.setattr(tools.lapse_sweeper, "start_sweeper_thread", start)
    assert tools.start_sweeper(lambda: ran.append("letters"), 1.0) == "letters"
    return threads, ran


@pytest.mark.parametrize("may", [True, False])
def test_a_letter_to_staff_never_waits_for_learning(monkeypatch, may):
    """FALSIFIER: one thread ran both, so the pass after a slow reading was when the next letter went. With nothing
    left to spend, no held rule is claimed (each claim is one of its few offers) and SMD's items still go."""
    [(_one, letters), (name, learn)], ran = _threads(monkeypatch, may)
    letters()
    assert ran == ["letters"] and name == "smd-learning"
    assert learn().touched == 0
    assert ran[1:] == [*(["held"] if may else []), (sorted(FIELDS), may)]


def test_the_notes_listed_are_theirs_with_those_just_ended(tmp_path):
    db = tmp_path / "state.db"
    assert person_notes.listed(PAT, 0, str(db)) == []
    from shared.d1_client import D1Client

    store = notes_store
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
