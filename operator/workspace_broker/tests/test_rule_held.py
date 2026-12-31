"""What waits for its second reading (``rule_held``) and what the reading does to it (``rule_kept``), beyond the
examples of ``test_knowledge_kept_examples.py``: two sweepers, a write that fails, room, and what is left afterwards.

On the same real parts: the broker's verbs, the root intake and the applier. Every person and sentence is invented.
"""

from __future__ import annotations

import json
import sqlite3
import sys
import time
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import test_rule_record_by_smd as smd
from test_knowledge_kept_examples import AVERY, CAPTION, CAPTION_SAID, DRAFT, _fill, _lesson, desk  # noqa: F401
from test_reply_binding import AGENT_UID
from test_rule_retire_by_smd import seat  # noqa: F401 - pytest finds the imported fixture by name
from test_staff_rules import ATTORNEY, PARALEGAL, SECOND, UNDO, roster  # noqa: F401 - and this one

from workspace_broker import handover_return, preference_purge, rule_held, rule_record_verbs
from workspace_broker.rule_record_words import RecordRefused

ONE, OTHER = 7001, 7002
SAID = [{"kind": "said", "file": DRAFT}]


def _as(desk, pid: int, **ask) -> dict:
    return desk.broker.handle(ask, peer_pid=pid, peer_uid=AGENT_UID)


def _listed(desk, pid: int) -> list[str]:
    return [h["id"] for h in _as(desk, pid, action="rule_held")["held"]]


def _hold(desk, said: str = CAPTION_SAID, rule: str = CAPTION, by: str = ATTORNEY, **over) -> str:
    out = desk.hold(desk.mail(by, said), rule, said, **{"evidence": SAID, **over})
    assert out.get("held"), out
    return out["held"]


def _row(desk, rule_id: str) -> dict:
    return desk.broker.establishment.pending.get(rule_id)


# -- one reader at a time -------------------------------------------------------------------------------------------


def test_a_held_row_goes_to_one_of_two_sweepers_and_only_it_may_answer(desk) -> None:
    """FALSIFIER: the gateway and its gate child both listed it, and it was read, and paid for, twice."""
    held = _hold(desk)
    assert (_listed(desk, ONE), _listed(desk, OTHER)) == ([held], [])
    answer = {"action": "rule_record_stated", "held": held, "read": "wrong"}
    assert _as(desk, OTHER, **answer)["accepted"] is False and not rule_held.is_candidate(_row(desk, held))
    assert _as(desk, ONE, **answer)["candidate"] is True


def test_a_row_whose_sweeper_never_answered_goes_to_the_other_once_its_time_is_up(desk, monkeypatch) -> None:
    held = _hold(desk)
    assert _listed(desk, ONE) == [held]
    now = time.time()
    monkeypatch.setattr(rule_held.time, "time", lambda: now + rule_held.CLAIM_S + 1)
    assert (_listed(desk, OTHER), _listed(desk, ONE)) == ([held], [])


def test_a_write_that_failed_is_offered_again_later_and_then_kept(desk, monkeypatch) -> None:
    held, real = _hold(desk), rule_record_verbs._record

    def fails(*_a, **_k):
        raise RecordRefused("the disk is full")

    monkeypatch.setattr(rule_record_verbs, "_record", fails)
    assert desk.read(held)["technical"] is True and desk.waiting() == {} and desk.smds() == []
    monkeypatch.setattr(rule_record_verbs, "_record", real)
    now = time.time()
    monkeypatch.setattr(rule_held.time, "time", lambda: now + rule_held.AGAIN_S + 1)
    assert desk.read(held)["accepted"] is True and desk.shown() == [held]


# -- room -----------------------------------------------------------------------------------------------------------


def test_the_share_of_a_property_is_the_root_intakes_own() -> None:
    from shared import wording_rules

    assert rule_record_verbs.LEARNED_MAX == wording_rules.LEARNED_CAP


def _collect(desk) -> None:
    """Each run's result read, as the seat's install watch reads them."""
    for path in [*desk.broker.establishment.results_dir.glob("*.json")]:
        desk.broker.establishment.status({"run_id": path.stem})


def test_an_item_that_left_for_a_stated_rule_has_its_row_say_when_and_why(desk) -> None:
    oldest, newer = _lesson(desk, 1), _lesson(desk, 2)
    _fill(desk, 48)
    _collect(desk)
    before = time.time()
    said = "Always state the venue first."
    stated = desk.keep(desk.mail(PARALEGAL, said), said, said, how="stated", whose="everyone")
    assert stated in desk.store() and oldest not in desk.store()
    assert _row(desk, oldest)["replaced_by"] is None, "never before the intake says so"
    _collect(desk)
    row = _row(desk, oldest)
    assert row["replaced_by"] == stated and row["replaced_at"] >= before and row["payload"]["ended"] == "room"
    assert _row(desk, newer)["replaced_by"] is None


def test_two_stated_rules_on_their_way_to_a_full_property_each_end_one_item(desk) -> None:
    """FALSIFIER: the one still installing was counted, one item made room for both, and the second was refused."""
    lessons = [_lesson(desk, n) for n in (1, 2, 3)]
    _fill(desk, 47)
    stated = []
    for said in ("Always state the venue first.", "Always end with a prayer for relief."):
        held = _hold(desk, said, said, PARALEGAL, how="stated", whose="everyone", evidence=[])
        assert _listed(desk, ONE) == [held]
        out = _as(desk, ONE, action="rule_record_stated", held=held, read="right")
        assert out["accepted"] is True and not out.get("declined"), out
        stated.append(held)
    desk.install()
    assert len(desk.store()) == 50 and set(stated) <= set(desk.store())
    assert [i for i in lessons if i in desk.store()] == [lessons[2]]


# -- what is left afterwards ----------------------------------------------------------------------------------------


def test_what_a_person_took_back_is_not_learned_again_from_the_same_email(desk) -> None:
    mail = desk.mail(ATTORNEY, CAPTION_SAID)
    kept = desk.keep(mail, CAPTION, CAPTION_SAID, evidence=SAID)
    desk.email(ATTORNEY, UNDO)
    desk.undo(kept)
    desk.install()
    assert desk.undo(kept)["accepted"] is True and desk.store() == {}
    again = desk.hold(mail, CAPTION, CAPTION_SAID, evidence=SAID)
    assert again["accepted"] is False and desk.waiting() == {}
    conn = sqlite3.connect(desk.db)
    left = json.dumps(conn.execute("SELECT * FROM pending_rules").fetchall())
    conn.close()
    assert CAPTION not in left and CAPTION_SAID not in left


def test_the_same_thing_seen_again_adds_its_evidence_and_changes_nothing_else(desk) -> None:
    kept = desk.corrects()
    was = desk.store()[kept]
    said = "Again, each party goes on a separate line."
    held = _hold(desk, said, "List every party of a complaint separately.")
    assert desk.read(held, f"same_as {kept}")["proposal_id"] == kept
    now = desk.store()
    assert list(now) == [kept] and len(now[kept]["evidence"]) == 2
    assert {k: v for k, v in now[kept].items() if k != "evidence"} == {k: v for k, v in was.items() if k != "evidence"}


def test_what_is_held_and_what_is_not_yet_certain_goes_with_a_removal(desk) -> None:
    held, maybe = _hold(desk), desk.edited()
    ask = {"attorney": AVERY, "kind": "complaint"}
    live = smd._root(desk.broker, action=preference_purge.VERB, **ask, confirm=True)
    assert live["accepted"] is True, live
    assert smd._root(desk.broker, action=preference_purge.PROBE, **ask)["remaining"] == []
    for rule_id in (held, maybe):
        assert _row(desk, rule_id) is None


# -- whose, which matter, and words nothing here was written from ---------------------------------------------------


@pytest.mark.parametrize(("matter", "kept"), [("900301", True), ("900999", False)])
def test_a_rule_for_one_matter_is_kept_for_it_and_never_wider(desk, matter: str, kept: bool) -> None:
    said = "On this one, call the plaintiff by her first name."
    gid = desk.mail(ATTORNEY, said)
    desk.hand("<CAmore1@mail.firm.example>", "complaint", talk=gid)
    out = desk.hold(gid, said, said, how="stated", whose="everyone", matter=matter)
    if not kept:
        assert out["accepted"] is False and out["to_smd"] is True and len(desk.smds()) == 1 and desk.store() == {}
        return
    assert desk.read(out["held"])["accepted"] is True
    assert desk.store()[out["held"]]["matter"] == matter


def test_words_kind_and_person_nothing_here_was_written_from(desk) -> None:
    """A second attorney, a kind on no list, and an instruction said as a remark."""
    ref = "<CAlien@mail.firm.example>"
    owed = desk.hand(ref, "notice_of_lien", talk="TALK-LIEN")
    made = {"file_id": "F-990", "name": "Notice.docx", "bytes": 9, "sha256": "b" * 64, "attorney": "Blake Orr"}
    handover_return.deliver(desk.db, None, owed, "new_document", [made], [], message="Hi,\n\nIt is filed.")
    said = "The recorder bounces these when the parcel number is missing from the first page."
    held = desk.hold(
        desk.mail(SECOND, "Hi,", said, "Thanks"), "Put the parcel number on the first page of a notice of lien.", said,
        kinds=["Notice of Lien"], evidence=[{"kind": "said", "file": "F-990"}],
    )["held"]  # fmt: skip
    assert desk.read(held)["accepted"] is True
    assert desk.shown("Blake Orr", "notice_of_lien") == [held]
    assert desk.shown(AVERY, "notice_of_lien") == desk.shown("Blake Orr", "complaint") == []


# -- a workspace one release behind: it names the handed row, already delivered, and no email -----------------------------

STATED = "Open a complaint with the venue."


def _handed(desk, *messages: tuple[str, str], claimed: str = "") -> str:
    """A delivered row whose thread holds ``messages``, (who, what they wrote), the first being the request."""
    owed = desk.hand("<CAthread@mail.firm.example>", "complaint", talk="TALK-OLD")
    gids = []
    for i, (who, said) in enumerate(messages):
        gids.append(desk.mail(who, said))
        desk.box.thread[-1] |= {"conversationId": "TALK-OLD", "receivedDateTime": f"2026-12-01T10:0{i}:00Z"}
    conn = sqlite3.connect(desk.db)
    with conn:
        conn.execute("UPDATE smd_owed SET request_graph_id=?, claimed_at=? WHERE id=?", (gids[0], claimed, owed))
    conn.close()
    assert desk.deliver(owed)["ok"] is True
    return owed


def _old(desk, owed: str, *proof: str) -> dict:
    rule = {"rule": " ".join(proof), "proof": [*proof], "kinds": ["complaint"], "whose": "sender", "how": "stated"}
    return smd._root(desk.broker, action="rule_record_stated", owed_id=owed, about="wording", **rule)


@pytest.mark.parametrize("at", [0, 2])
def test_a_rule_named_by_its_delivered_row_is_found_in_whichever_message_of_theirs_says_it(desk, at: int) -> None:
    """FALSIFIER: look only at the request, or refuse a closed row, and every rule of the old workspace is lost."""
    said = ["Please draft it.", "Any news?", "Thank you."]
    said[at] = STATED
    owed = _handed(desk, *((ATTORNEY, s) for s in said))
    out = _old(desk, owed, STATED)
    assert out["accepted"] is True
    desk.read(out["held"])
    assert (desk.store()[out["held"]]["text"], desk.store()[out["held"]]["attorney"]) == (STATED, AVERY)


@pytest.mark.parametrize(
    ("theirs", "claimed"),
    [
        ([(ATTORNEY, "Please draft it."), (SECOND, STATED)], ""),  # somebody else's words in the thread
        ([(ATTORNEY, "Please draft it."), (ATTORNEY, STATED)], "2026-12-01T10:00:30.000Z"),  # written after the claim
        ([(ATTORNEY, "Please draft it.")], ""),  # nowhere
    ],
)
def test_words_the_requester_did_not_write_before_the_claim_are_held_nowhere(desk, theirs, claimed: str) -> None:
    out = _old(desk, _handed(desk, *theirs, claimed=claimed), STATED)
    assert (out["accepted"], out["technical"], out["to_smd"]) == (False, False, False)
    assert _listed(desk, ONE) == [] and desk.smds() == []


def test_a_row_nobody_handed_on_names_no_email(desk) -> None:
    with pytest.raises(handover_return.Refused):
        _old(desk, "01NOSUCHROW000000000000000", STATED)
