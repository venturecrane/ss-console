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

import test_reply_binding as rb
import test_rule_record_by_smd as smd
from test_knowledge_kept_examples import (  # noqa: F401 - pytest finds the imported fixture by name
    AVERY,
    CAPTION,
    CAPTION_SAID,
    DRAFT,
    _fill,
    _lesson,
    desk,
)
from test_reply_binding import AGENT_UID
from test_rule_retire_by_smd import seat  # noqa: F401 - pytest finds the imported fixture by name
from test_staff_rules import ATTORNEY, PARALEGAL, SECOND, UNDO, roster  # noqa: F401 - pytest finds the imported fixture by name

from core.knowledge_base import preference_purge, rule_held, rule_record_verbs
from workspace_broker import handed_return
from core.knowledge_base.rule_record_words import RecordRefused

ONE, OTHER = 7001, 7002
BLAKE_ORR = "Blake Orr"
_NOW = time.time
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
    monkeypatch.setattr(rule_held.time, "time", lambda: now + rule_held.AGAIN_S + 1)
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


def _later(monkeypatch, hours: float) -> None:
    at = _NOW() + hours * 3600
    monkeypatch.setattr(rule_held.time, "time", lambda: at)


@pytest.mark.parametrize("how", ["stated", "learned"])
def test_a_row_nobody_can_read_costs_a_few_readings_and_ends_as_its_kind_does(desk, monkeypatch, how: str) -> None:
    """FALSIFIER: an unread row was offered at every pass, a paid call each, for its whole week."""
    held = _hold(desk, how=how, **({"evidence": []} if how == "stated" else {}))
    offered = 0
    for tick in range(4 * (rule_held.READS_MAX + 2)):  # a pass every quarter of an hour
        _later(monkeypatch, tick * 0.26)
        offered += held in _listed(desk, ONE)
    assert offered == rule_held.READS_MAX
    assert _row(desk, held)["payload"]["ended"] == "expired" and desk.store() == {}
    assert len(desk.smds()) == (how == "stated") and desk.written() == 0


def test_rows_nobody_can_read_do_not_keep_the_others_waiting(desk) -> None:
    """FALSIFIER: only the oldest few were read at a pass, so that many unreadable ones starved every later one."""
    bad = [_hold(desk, f"Point {n} stands alone.", f"Point {n} stands alone.") for n in range(rule_held.PER_PASS)]
    good = _hold(desk)
    assert _listed(desk, ONE) == bad and _listed(desk, ONE) == [good]


def test_a_rule_smds_item_could_not_be_written_for_blocks_no_other_and_is_smds_later(desk, monkeypatch) -> None:
    """FALSIFIER: the refused row stayed held with no kinds on it, and listing it raised for every row at every pass."""
    from workspace_broker import waiting_rules

    real = waiting_rules.hand_over
    monkeypatch.setattr(
        waiting_rules, "hand_over", lambda _db, _append, rows, _why="": {r["proposal_id"] for r in rows}
    )
    said = "Always number the exhibits."
    ask = {"how": "stated", "whose": "Nobody Here", "evidence": []}
    assert desk.hold(desk.mail(ATTORNEY, said), said, said, **ask)["accepted"] is False
    good = _hold(desk)
    assert _listed(desk, ONE) == [good] and desk.smds() == []
    monkeypatch.setattr(waiting_rules, "hand_over", real)
    assert _listed(desk, OTHER) == [] and len(desk.smds()) == 1 and desk.candidates()[0]["proposal_id"] == good


def test_a_row_that_cannot_be_shown_for_any_reason_leaves_the_others_shown(desk) -> None:
    broken, good = _hold(desk, "Dates go first.", "Dates go first."), _hold(desk)
    conn = sqlite3.connect(desk.db)
    with conn:
        conn.execute("UPDATE pending_rules SET subject_json='{}' WHERE proposal_id=?", (broken,))
    conn.close()
    assert _listed(desk, ONE) == [good]


# -- two rules on the same words ------------------------------------------------------------------------------------


@pytest.mark.parametrize("how", ["stated", "learned"])
def test_two_rules_on_the_same_words_are_both_kept(desk, how: str) -> None:
    """FALSIFIER: a row was found by its words alone, so the second rule was answered as the first and lost."""
    said = "Number the exhibits and bold their titles."
    gid = desk.mail(ATTORNEY, said)
    ask = {"how": how, **({"evidence": SAID} if how == "learned" else {})}
    ids = [desk.keep(gid, rule, said, **ask) for rule in ("Number the exhibits.", "Put exhibit titles in bold.")]
    assert len(set(ids)) == 2 and set(desk.store()) == set(ids)
    assert desk.hold(gid, "Number the exhibits", said, **ask)["held"] == ids[0], "said twice, it is held once"


def test_words_taken_back_bring_back_no_rule_on_them_however_it_is_worded(desk) -> None:
    gid = desk.mail(ATTORNEY, CAPTION_SAID)
    kept = desk.keep(gid, CAPTION, CAPTION_SAID, evidence=SAID)
    desk.email(ATTORNEY, UNDO)
    desk.undo(kept)
    desk.install()
    again = desk.hold(gid, "Give every party a line of its own.", CAPTION_SAID, evidence=SAID)
    assert again["accepted"] is False and desk.waiting() == {}


# -- a removal finds every row that holds the words -----------------------------------------------------------------


def _purged(desk, **ask) -> list[str]:
    """What the probe finds before the removal; it must find nothing after, and no row may hold the words."""
    ask = {"attorney": AVERY, "kind": "complaint", **ask}
    before = smd._root(desk.broker, action=preference_purge.PROBE, **ask)["remaining"]
    assert smd._root(desk.broker, action=preference_purge.VERB, **ask, confirm=True)["accepted"] is True
    desk.install()
    assert smd._root(desk.broker, action=preference_purge.PROBE, **ask)["remaining"] == []
    return before


def _held_words(desk) -> str:
    conn = sqlite3.connect(desk.db)
    try:
        return json.dumps(conn.execute("SELECT text, payload_json FROM pending_rules").fetchall())
    finally:
        conn.close()


@pytest.mark.parametrize("over", [{"matter": "900999"}, {"reader": "a neighbour"}, {"about": "something else"}])
def test_a_removal_finds_the_words_of_a_rule_refused_for_its_reach(desk, over: dict) -> None:
    """FALSIFIER: the refused row named no attorney, so the removal missed it and the probe said nothing was left."""
    said = "On these, call the plaintiff by her first name."
    out = desk.hold(desk.mail(ATTORNEY, said), said, said, how="stated", **over)
    assert out["accepted"] is False and out["to_smd"] is True and said in _held_words(desk)
    assert len(_purged(desk)) == 1 and said not in _held_words(desk)


@pytest.mark.parametrize("swept", [False, True])
def test_a_removal_finds_a_row_that_stopped_on_its_way_to_being_kept(desk, swept: bool) -> None:
    """FALSIFIER: a broker that stopped between the two writes left a row of the other kind, which nothing looked at."""
    held = _hold(desk)
    pending = desk.broker.establishment.pending
    row = _row(desk, held)
    rule_held.becomes(pending, held, row["subject"], row["text"])
    if swept:
        pending.sweep(now=time.time() + rule_held.HELD_S + 60, ledger=desk.broker.ledger)
    assert CAPTION_SAID in _held_words(desk)
    assert _purged(desk) == [held] and CAPTION_SAID not in _held_words(desk) and CAPTION not in _held_words(desk)


def test_a_removal_finds_the_words_of_a_rule_another_took_the_place_of(desk) -> None:
    old = desk.corrects()
    new = desk.corrects("Put the parties on one line.", "Captions go back on one line.", answer=f"replaces {old}")
    _collect(desk)
    assert list(desk.store()) == [new] and CAPTION in _held_words(desk)
    assert old in _purged(desk) and CAPTION not in _held_words(desk)


def test_a_lesson_removed_before_its_second_instance_is_added_stays_removed(desk) -> None:
    """FALSIFIER: the run that only adds evidence carries the lesson whole, and installed it again."""
    kept = desk.corrects()
    held = _hold(desk, "Again, each party goes on a separate line.", "List every party separately.")
    desk.waiting()
    told = {**desk.told[held], "action": "rule_record_stated", "held": held, "read": f"same_as {kept}"}
    assert smd._agent(desk.broker, **told)["proposal_id"] == kept
    ask = {"attorney": AVERY, "kind": "complaint", "confirm": True}
    smd._root(desk.broker, action=preference_purge.VERB, **ask)
    runs = desk.broker.establishment.runs_dir
    order = sorted(runs.iterdir(), key=lambda d: "withdraw" not in json.loads((d / "submission.json").read_text()))
    assert len(order) == 2
    for run in order:
        desk.intake.process_run(run)
    assert desk.store() == {}


# -- whose a rule is to end -----------------------------------------------------------------------------------------

NARROW, NARROW_SAID = "Put the parties on one line.", "Captions go back on one line."


@pytest.mark.parametrize(
    ("first", "later"),
    [
        ({"whose": "everyone"}, {"whose": "sender"}),  # the firm's, then this attorney's own
        ({"kinds": ["complaint", "memo"]}, {"kinds": ["memo"]}),  # two kinds, then one of them
        ({}, {"reader": "adjuster"}),  # everybody it is written to, then one reader
    ],
)
def test_a_rule_for_less_work_ends_no_rule_for_more(desk, first: dict, later: dict) -> None:
    """FALSIFIER: only the owner was compared, so the firm's rule left when one attorney asked otherwise for theirs."""
    old = desk.keep(desk.mail(ATTORNEY, CAPTION_SAID), CAPTION, CAPTION_SAID, how="stated", **first)
    ask = {"how": "stated", "answer": f"replaces {old}", **later}
    new = desk.keep(desk.mail(ATTORNEY, NARROW_SAID), NARROW, NARROW_SAID, **ask)
    assert set(desk.store()) == {old, new}


def test_a_rule_for_one_kind_ends_no_candidate_for_another(desk) -> None:
    maybe = desk.edited()
    said = "In my memos the parties go on one line."
    ask = {"how": "stated", "kinds": ["memo"], "answer": f"replaces {maybe}"}
    desk.keep(desk.mail(ATTORNEY, said), "Put the parties on one line in a memo.", said, **ask)
    assert [r["proposal_id"] for r in desk.candidates()] == [maybe]


def test_the_second_reading_is_told_what_each_of_their_items_covers(desk) -> None:
    desk.keep(desk.mail(ATTORNEY, CAPTION_SAID), CAPTION, CAPTION_SAID, how="stated")
    _hold(desk, NARROW_SAID, NARROW, how="stated", whose="everyone", evidence=[])
    [row] = _as(desk, ONE, action="rule_held")["held"]
    [item] = row["theirs"]
    assert item["covers"] == {"kinds": ["complaint"], "whose": AVERY}


@pytest.mark.parametrize("how", ["stated", "learned"])
def test_an_attorneys_own_word_ends_what_somebody_else_taught_about_their_documents(desk, how: str) -> None:
    """FALSIFIER: the attorney's rule went to SMD and the paralegal's lesson stayed in force."""
    old = desk.corrects(by=PARALEGAL)
    ask = {"how": how, "answer": f"replaces {old}", **({"evidence": SAID} if how == "learned" else {})}
    new = desk.keep(desk.mail(ATTORNEY, NARROW_SAID), NARROW, NARROW_SAID, **ask)
    assert list(desk.store()) == [new] and desk.smds() == []


def test_a_rule_stated_against_somebody_elses_lesson_is_kept_beside_it(desk) -> None:
    old = desk.corrects(by=SECOND)
    ask = {"how": "stated", "whose": "everyone", "answer": f"replaces {old}"}
    new = desk.keep(desk.mail(PARALEGAL, NARROW_SAID), NARROW, NARROW_SAID, **ask)
    assert set(desk.store()) == {old, new} and desk.smds() == []


# -- whose document, and how many times -----------------------------------------------------------------------------


@pytest.mark.parametrize("older", ["", BLAKE_ORR, AVERY])
def test_a_thread_with_a_delivery_that_names_nobody_teaches_nobody(desk, older: str) -> None:
    """FALSIFIER: the delivery with no attorney was left out, and the lesson went to the other one's."""
    desk.email(PARALEGAL, CAPTION_SAID)
    for n, who in enumerate((older, AVERY)):
        owed = desk.hand(f"<CAthread{n}@mail.firm.example>", "complaint")
        made = {"file_id": f"F-95{n}", "name": "C.docx", "bytes": 9, "sha256": "c" * 64}
        made |= {"attorney": who} if who else {}
        handed_return.deliver(desk.db, None, owed, "new_document", [made], [], message="Hi,\n\nIt is filed.")
    out = desk.hold(rb.GRAPH_ID, CAPTION, CAPTION_SAID, evidence=[{"kind": "said"}])
    assert out["accepted"] is (older == AVERY), out


def test_one_email_about_two_documents_is_one_instance() -> None:
    from shared import wording_rules
    from core.knowledge_base import rule_kept

    one = [{"kind": "said", "file": f, "email": "<CA1@x>", "at": "2026-12-30"} for f in (DRAFT, "F-902")]
    more = {"kind": "said", "email": "<CA2@x>", "at": "2026-12-30"}
    edits = [{"kind": "edit", "file": f, "at": "2026-12-30"} for f in (DRAFT, "F-902", DRAFT)]
    assert rule_kept.instances(one) == one[:1] and len(rule_kept.instances([*one, more])) == 2
    assert len(rule_kept.instances(edits)) == 2
    for seen in (one, [*one, more], edits):
        assert wording_rules.instances(seen) == rule_kept.instances(seen), "root counts the same"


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
    handed_return.deliver(desk.db, None, owed, "new_document", [made], [], message="Hi,\n\nIt is filed.")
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
    with pytest.raises(handed_return.Refused):
        _old(desk, "01NOSUCHROW000000000000000", STATED)
