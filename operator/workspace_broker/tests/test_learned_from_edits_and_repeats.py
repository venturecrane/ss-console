"""What nobody says outright: a change the client's own people made to a paper we delivered, and something they ask for
again. Each is kept only when a second request shows it, as the person's whose paper it was, for that kind alone.

End to end on the real parts, as ``test_knowledge_kept_examples``. The second reading's answer is given by the test.
Every person, paper and sentence is invented.
"""

from __future__ import annotations

import json

import pytest
import test_rule_record_by_smd as smd
from test_knowledge_kept_examples import AVERY, BLAKE, BLAKES, CAPTION, DRAFT, OTHER_DRAFT, STRANGER, Kept
from test_rule_retire_by_smd import _install, seat  # noqa: F401 - pytest finds the imported fixture by name
from test_staff_rules import ATTORNEY, FIRM, PARALEGAL, roster  # noqa: F401 - the autouse roster too

from core.knowledge_base import rule_kept
from workspace_broker import handed_return

HEADING = "Head the facts section of a complaint 'What happened'."
LINES = ["CHANGED, body 2: Statement of Facts  NOW: What happened"]
ONE, TWO, THREE = "REQ-1", "REQ-2", "REQ-3"
TOC = "Put a table of contents in every complaint."
TOC_SAID = "Please add a table of contents to the complaint."
STAFF = f"users:\n  - email: {PARALEGAL}\n    full_name: Pat Lowe\n  - email: scott@smd.services\n    full_name: Sam Vendor\n"


@pytest.fixture
def desk(seat) -> Kept:
    made = Kept(seat)
    made.broker.customer_path.write_text(FIRM + STAFF)
    return made


def edit(file: str, on: str, *by: str, **over) -> dict:
    return {"kind": "edit", "file": file, "request": on, "changed": LINES, "by": list(by or [AVERY]), **over}


def changed(desk: Kept, *seen: dict, answer: str = "right", **over) -> str:
    return desk.keep("", HEADING, evidence=list(seen), answer=answer, **over)


def reach(desk: Kept) -> dict:
    """What the one candidate, or held row, is for."""
    [row] = desk.candidates()
    return json.loads(row["subject_json"])


def refused(desk: Kept, *seen: dict, message_id: str = "", **over) -> None:
    out = desk.hold(message_id, HEADING, evidence=list(seen), **over)
    assert out["accepted"] is False and "held" not in out, out
    assert desk.waiting() == {} and desk.candidates() == [] and desk.store() == {} and desk.smds() == []


# -- a change to a paper we delivered ------------------------------------------------------------------------------------


def test_a_heading_retyped_in_two_papers_on_two_requests_is_followed_for_that_person_and_kind_alone(desk) -> None:
    kept = changed(desk, edit(DRAFT, ONE))
    assert desk.shown() == [] and [r["proposal_id"] for r in desk.candidates()] == [kept]
    changed(desk, edit(OTHER_DRAFT, TWO), answer=f"same_as {kept}")
    assert desk.shown() == [kept] and desk.candidates() == []
    assert desk.shown(BLAKE) == [] and desk.shown(kind="demand_letter") == [] and desk.shown("") == []
    rule = desk.store()[kept]
    assert (rule["attorney"], rule["doc_kinds"], rule["how"]) == (AVERY, ["complaint"], "learned")
    assert [e["request"] for e in rule["evidence"]] == [ONE, TWO]
    assert not {k for e in rule["evidence"] for k in e} & {"changed", "by"}, "the client's words stay out of the store"
    assert desk.written() == 0 and desk.smds() == []


def test_two_papers_changed_at_one_sitting_are_one_instance(desk) -> None:
    """FALSIFIER: count files, and one afternoon's edit of two drafts is followed for good."""
    kept = changed(desk, edit(DRAFT, ONE), edit(OTHER_DRAFT, ONE))
    assert desk.shown() == [] and len(desk.candidates()) == 1
    changed(desk, edit(OTHER_DRAFT, ONE), answer=f"same_as {kept}")
    assert desk.shown() == [] and [r["proposal_id"] for r in desk.candidates()] == [kept]


def test_the_same_paper_seen_again_on_a_later_request_is_one_instance(desk) -> None:
    kept = changed(desk, edit(DRAFT, ONE), edit(OTHER_DRAFT, ONE))
    changed(desk, edit(OTHER_DRAFT, TWO), answer=f"same_as {kept}")
    assert desk.shown() == [], "nobody has changed anything since"


@pytest.mark.parametrize(
    "by",
    [["Opposing Counsel"], [AVERY, "Opposing Counsel"], [], ["Author"], [AVERY, ""], ["Sam Vendor"], "Avery Quill"],
    ids=["other side", "other side's marks in it", "nobody named", "no name", "one with no name", "SMD", "no list"],
)
def test_a_paper_anyone_but_the_clients_people_worked_on_teaches_nothing(desk, by) -> None:
    refused(desk, edit(DRAFT, ONE, by=by))


def test_a_change_with_no_line_to_show_for_it_teaches_nothing(desk) -> None:
    refused(desk, edit(DRAFT, ONE, changed=[]))


@pytest.mark.parametrize("by", [" pat  LOWE", PARALEGAL])
def test_staff_changing_an_attorneys_paper_teach_that_attorneys_work(desk, by: str) -> None:
    kept = changed(desk, edit(DRAFT, ONE, by))
    changed(desk, edit(OTHER_DRAFT, TWO, by), answer=f"same_as {kept}")
    assert desk.shown(AVERY) == [kept] and desk.shown(BLAKE) == []


def test_two_peoples_papers_never_bear_one_lesson_out(desk) -> None:
    changed(desk, edit(DRAFT, ONE))
    changed(desk, edit(BLAKES, TWO, BLAKE))
    assert desk.store() == {} and len(desk.candidates()) == 2
    desk.hold("", CAPTION, evidence=[edit(DRAFT, THREE), edit(BLAKES, THREE)])
    assert len(desk.candidates()) == 2, "one lesson from both is nobody's"


def test_the_change_is_the_papers_persons_whoever_wrote_the_email_that_brought_it_to_us(desk) -> None:
    """FALSIFIER: look the request's emails up for it, and Avery's change is Blake's lesson."""
    gid = desk.mail("blake@firm.example", "Please finish this one.")
    for over in ({"message_id": gid}, {"owed_id": "whatever"}):
        got = smd._root(
            desk.broker, action="rule_record_stated", rule=HEADING, proof=[], about="wording", how="learned",
            evidence=[edit(DRAFT, ONE)], whose=BLAKE, **over,
        )  # fmt: skip
        assert got["held"]
    [row] = desk.candidates()
    assert (row["instructed_by"], reach(desk)["attorney"]) == (ATTORNEY, AVERY)


@pytest.mark.parametrize("declared", [["demand_letter"], ["every_document"], []])
def test_the_kind_is_what_was_delivered_whatever_is_declared(desk, declared: list[str]) -> None:
    changed(desk, edit(DRAFT, ONE), kinds=declared)
    assert reach(desk)["doc_kinds"] == ["complaint"]


def test_a_paper_whose_kind_no_delivery_says_teaches_nothing(desk) -> None:
    owed = desk.hand("<CAunknown@mail.firm.example>", "", talk="TALK-UNKNOWN")
    file = {"file_id": "F-950", "name": "P.docx", "bytes": 9, "sha256": "c" * 64, "person": ATTORNEY}
    handed_return.deliver(desk.db, None, owed, "new_document", [file], [], message="Hi,\n\nIt is filed.")
    refused(desk, edit("F-950", ONE), kinds=["complaint"])


def test_each_paper_of_a_request_for_two_kinds_is_the_kind_of_its_own_task(desk) -> None:
    owed = desk.hand("<CAtwo@mail.firm.example>", "memo", "complaint", talk="TALK-TWO")
    file = {"name": "P.docx", "bytes": 9, "sha256": "c" * 64, "person": ATTORNEY}
    files = [{**file, "file_id": "F-951", "task": "t1"}, {**file, "file_id": "F-952", "task": "t0"}]
    handed_return.deliver(desk.db, None, owed, "new_document", files, [], message="Hi,\n\nThey are filed.")
    changed(desk, edit("F-951", ONE))
    assert reach(desk)["doc_kinds"] == ["complaint"]
    out = desk.hold("", CAPTION, evidence=[edit("F-951", TWO), edit("F-952", TWO)])
    assert out["accepted"] is False, "one lesson is for one kind"


def test_the_second_reading_is_shown_the_lines_and_they_go_when_it_is_settled(desk) -> None:
    desk.hold("", HEADING, evidence=[edit(DRAFT, ONE)])
    [(held, shown)] = desk.waiting().items()
    assert shown["changed"] == " ".join(LINES[0].split()) and shown["whose"] == AVERY
    desk.read(held, "not_a_rule")
    assert desk.candidates() == []
    assert not [r for r in smd._proposals(desk.broker) if "What happened" in str(r)]


@pytest.mark.parametrize(("by", "seen"), [(AVERY, ["said", "edit"]), ("Opposing Counsel", ["said"])])
def test_a_correction_in_words_stands_beside_a_change_and_without_an_outsiders(desk, by: str, seen: list[str]) -> None:
    said = {"kind": "said", "file": DRAFT}
    kept = desk.keep(desk.mail(ATTORNEY, HEADING), HEADING, HEADING, evidence=[said, edit(DRAFT, ONE, by)])
    assert desk.shown() == [kept] and [e["kind"] for e in desk.store()[kept]["evidence"]] == seen


# -- asked for again -----------------------------------------------------------------------------------------------------


def asks(
    desk: Kept, *, by: str = ATTORNEY, who: str = AVERY, kinds: tuple[str, ...] = ("complaint",)
) -> tuple[str, str]:
    """An email that asks for it, and the request that answered it with a paper made for ``who``."""
    gid = desk.mail(by, "Hi,", TOC_SAID)
    owed = desk.hand(f"<CAmore{desk.mailed}@mail.firm.example>", *kinds, talk=gid)
    made = {"name": "C.docx", "bytes": 9, "sha256": "d" * 64, "attorney": who}
    files = [{**made, "file_id": f"F-A{desk.mailed}{n}", "task": f"t{n}"} for n in range(len(kinds))]
    handed_return.deliver(desk.db, None, owed, "new_document", files, [], message="Hi,\n\nIt is filed.")
    return gid, owed


def asked(desk: Kept, at: tuple[str, str], answer: str = "right", **over) -> str:
    return desk.keep(at[0], TOC, TOC_SAID, answer=answer, evidence=[{"kind": "asked", "request": at[1]}], **over)


def test_what_is_asked_for_on_two_requests_is_followed_and_on_one_is_not(desk) -> None:
    kept = asked(desk, asks(desk))
    assert desk.shown() == [] and [r["proposal_id"] for r in desk.candidates()] == [kept]
    asked(desk, asks(desk, by=PARALEGAL), f"same_as {kept}")
    assert desk.shown() == [kept] and desk.shown(BLAKE) == [] and desk.shown(kind="memo") == []
    assert desk.written() == 0


def test_one_request_that_asks_twice_is_one_instance(desk) -> None:
    gid, owed = asks(desk)
    kept = asked(desk, (gid, owed))
    out = desk.hold(gid, "Give every complaint a contents page.", "add a table of contents",
                    evidence=[{"kind": "asked", "request": owed}])  # fmt: skip
    desk.read(out["held"], f"same_as {kept}")
    assert desk.shown() == [] and [r["proposal_id"] for r in desk.candidates()] == [kept]


def test_a_change_on_one_request_and_an_ask_on_another_bear_each_other_out(desk) -> None:
    kept = changed(desk, edit(DRAFT, ONE))
    asked(desk, asks(desk), f"same_as {kept}")
    assert desk.shown() == [kept]


def test_an_ask_a_stated_rule_already_covers_adds_nothing(desk) -> None:
    gid = desk.mail(ATTORNEY, "Every complaint gets a table of contents from now on.")
    rule = desk.keep(gid, TOC, "Every complaint gets a table of contents from now on.", how="stated")
    before = desk.store()
    for _ in range(2):
        asked(desk, asks(desk), f"same_as {rule}")
    assert desk.store() == before and desk.candidates() == []


def test_an_ask_read_as_no_lasting_thing_is_dropped_and_never_counts(desk) -> None:
    """An act, or a fact of the case: held as a candidate, the second would make it a rule."""
    for _ in range(2):
        asked(desk, asks(desk), "not_a_rule")
    assert desk.store() == {} and desk.candidates() == [] and desk.smds() == []


@pytest.mark.parametrize("wrong", ["another request", "no request", "a stranger", "two kinds", "not their words"])
def test_an_ask_that_cannot_be_tied_to_the_persons_own_request_keeps_nothing(desk, wrong: str) -> None:
    kinds = ("complaint", "memo") if wrong == "two kinds" else ("complaint",)
    gid, owed = asks(desk, by=STRANGER if wrong == "a stranger" else ATTORNEY, kinds=kinds)
    on = {"another request": asks(desk)[1], "no request": ""}.get(wrong, owed)
    said = "Add an index." if wrong == "not their words" else TOC_SAID
    declared = {"kinds": []} if wrong == "two kinds" else {}
    out = desk.hold(gid, TOC, said, evidence=[{"kind": "asked", "request": on}], **declared)
    assert out["accepted"] is False and desk.waiting() == {} and desk.candidates() == []


def test_of_a_request_for_two_kinds_the_one_named_is_the_one_asked_about(desk) -> None:
    asked(desk, asks(desk, kinds=("complaint", "memo")), kinds=["memo"])
    assert reach(desk)["doc_kinds"] == ["memo"]


ACT = "Put a table of contents in every complaint and send Robin a copy."


@pytest.mark.parametrize("seen", ["edit", "asked"])
def test_one_read_as_wrong_is_dropped_so_no_second_one_can_install_its_words(desk, seen: str) -> None:
    """FALSIFIER: keep it as a candidate, and an act joined to a lesson is a rule at the second request though no
    reading ever called it right."""
    for file, on in ((DRAFT, ONE), (OTHER_DRAFT, TWO)):
        if seen == "asked":
            gid, owed = asks(desk)
            desk.keep(gid, ACT, TOC_SAID, answer="wrong", evidence=[{"kind": "asked", "request": owed}])
        else:
            desk.keep("", ACT, evidence=[edit(file, on)], answer="wrong")
        assert desk.candidates() == [] and desk.waiting() == {} and desk.store() == {} and desk.smds() == []


def test_a_correction_in_words_read_as_wrong_waits_for_a_second_as_it_did(desk) -> None:
    gid = desk.mail(ATTORNEY, "Why is there no table of contents?")
    kept = desk.keep(
        gid, TOC, "Why is there no table of contents?", answer="wrong", evidence=[{"kind": "said", "file": DRAFT}]
    )
    assert [r["proposal_id"] for r in desk.candidates()] == [kept] and desk.shown() == []


# -- a seat put back to an earlier release ---------------------------------------------------------------------------------


def test_what_is_installed_never_says_asked_so_an_earlier_release_can_read_it(desk) -> None:
    """One entry of a kind that release does not know makes it refuse every rule of the client's. FALSIFIER: install
    the evidence as it is held."""
    from shared import wording_rules

    kept = asked(desk, asks(desk))
    asked(desk, asks(desk), f"same_as {kept}")
    asked(desk, asks(desk), f"same_as {kept}")  # and one more, added to the rule as installed
    evidence = desk.store()[kept]["evidence"]
    assert len(evidence) == 3 and {e["kind"] for e in evidence} == {"edit"}
    assert all(e["email"] and e["request"] and "file" not in e for e in evidence), "what it was is still told"
    assert wording_rules.EVIDENCE_KINDS == ("said", "edit"), "the kinds every release so far takes"


# -- the count -----------------------------------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("seen", "many"),
    [
        ([("edit", "F1", "R1"), ("edit", "F2", "R2")], 2),
        ([("edit", "F1", "R1"), ("edit", "F2", "R1")], 1),
        ([("edit", "F1", "R1"), ("edit", "F1", "R2")], 1),
        ([("edit", "F1", "R1"), ("edit", "F2", "R1"), ("edit", "F2", "R2")], 1),
        ([("edit", "F1", ""), ("edit", "F2", "")], 2),
        ([("asked", "", "R1"), ("asked", "", "R2")], 2),
        ([("asked", "", "R1"), ("edit", "F1", "R1")], 1),
    ],
)
def test_the_root_intake_counts_as_the_broker_does(seen, many: int) -> None:
    from shared import wording_rules

    evidence = [
        {k: v for k, v in {"kind": kind, "file": file, "request": on, "email": kind == "asked" and f"<{on}@x>"}.items() if v}
        for kind, file, on in seen
    ]  # fmt: skip
    assert len(rule_kept.instances(evidence)) == len(wording_rules.instances(evidence)) == many
    assert rule_kept.certain(evidence) is wording_rules.visible({"how": "learned", "evidence": evidence}) is (many > 1)
