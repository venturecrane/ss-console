"""The firm's rules, and what was learned from it, marked one by one by the Checker, and what a request teaches kept.

The approved plan's examples 7 and 9 and its named risk 1, the three marks and their grades, and the Worker's hand-back
of what the conversation taught. Written before the code. The Checker's line is
``RULE <id>: FOLLOWED | NOT FOLLOWED | DOES NOT APPLY, <where it looked>``. Every value is invented."""

from __future__ import annotations

import json
from collections.abc import Callable
from typing import Any

import pytest

from document_deliverables.library import reading
from document_deliverables.coordinator import thread
from document_deliverables.tests.plumbing.fake_seat import REQUESTER, SIGNER, WORDING
from document_deliverables.tests.stand import Stand
from document_deliverables.tests.stand import stand as own
from document_deliverables.tests.test_strip import word
from tasks import wording_rules_store

__all__ = ["own"]  # the fixture
KIND, OTHER_KIND = "widget_note", "gadget_list"
STATED, LEARNED, ELSEWHERE = "ab000001", "cd000002", "ef000003"
STATED_SAYS, LEARNED_SAYS = "Number every page.", "Put each party on its own line."
RIGHT = "\nVERDICT: RIGHT"
#: The steps every request has: any other the Checker's page is given in is the work going back to it.
ORDINARY = ("lead", "worker", "checker")


def rule(rid: str, says: str, *, how: str = "", kinds: tuple[str, ...] = (KIND,), **more: Any) -> dict[str, Any]:
    """One installed record; one with no ``how`` is as every record was before there was a second sort."""
    learned = {"how": "learned", "attorney": SIGNER, "proof": [says]} if how == "learned" else {}
    seen = {"evidence": [{"kind": "said", "file": "F-901", "email": "M-9", "at": "2026-03-05"}]} if learned else {}
    kept = {"rule_id": rid, "text": says, "wording": [says], "doc_kinds": [*kinds], "property": "voice"}
    return {**kept, "at": "2026-03-04T10:00:00Z", "stated_on": "2026-03-04", **learned, **seen, **more}


FIRMS = rule(STATED, STATED_SAYS)
LESSON = rule(LEARNED, LEARNED_SAYS, how="learned")


def makes(own: Stand, *rules: dict[str, Any], who: str = "", **more: Any) -> list[str]:
    """The Worker lays the Library for this kind of paper, as its page says, and makes one; what rules.txt said."""
    own.seat.firm_files[WORDING] = json.dumps({"rules": list(rules)})
    said: list[str] = []

    def work() -> None:
        row = thread.still_ours(own.seat, own.row_home)
        assert not isinstance(row, str)
        ok, lines = reading.lay(KIND, who, row, seat=own.seat, home=own.row_home, settings={})  # type: ignore[arg-type]
        assert ok, lines
        said.append((own.row_home / "library" / KIND / "rules.txt").read_text())
        own.back("new_document", "It is there.", {"path": own.work(), "folder_name": "Work"}, **more)

    own.does["worker"] = work
    return said


def marks(*lines: str, verdict: str = RIGHT) -> Callable[[], str]:
    return lambda: "\n".join(["Good.", *lines]) + verdict


def went_back(own: Stand) -> list[str]:
    """What the Checker was told each time the work went back to it, beside its one ordinary look and any fix's."""
    first = own.steps().index("checker")
    return [m for s, m in own.ran[first + 1 :] if "checker/checker.md" in m and not s.startswith("confirm")]


class Again(dict[str, Callable[[], Any]]):
    """``Stand.does`` that also answers for a step it does not name: the look asked for again, whatever it is called."""

    again: Callable[[], Any] = staticmethod(lambda: "Good." + RIGHT)

    def __contains__(self, step: object) -> bool:
        return dict.__contains__(self, step) or step not in (*ORDINARY, "fix", "confirm")

    def __missing__(self, _step: str) -> Callable[[], Any]:
        return self.again


# -- what the rules file shows --------------------------------------------------------------------------------------------


def test_every_record_is_printed_with_its_id_and_the_learned_ones_last_under_their_own_heading(own: Stand) -> None:
    said = makes(own, LESSON, FIRMS)
    assert own.go() == "filed"
    lines = said[0].splitlines()
    [stated] = [n for n, line in enumerate(lines) if STATED_SAYS in line]
    [learned] = [n for n, line in enumerate(lines) if LEARNED_SAYS in line]
    [heading] = [n for n, line in enumerate(lines) if wording_rules_store.LEARNED_HEADING in line]
    assert STATED in lines[stated] and LEARNED in lines[learned]
    assert stated < heading < learned, "a stated rule never stands under the heading of the learned ones"


def test_the_heading_is_there_only_when_something_was_learned(own: Stand) -> None:
    said = makes(own, FIRMS)
    own.go()
    assert STATED in said[0] and wording_rules_store.LEARNED_HEADING not in said[0]


def test_another_attorneys_lesson_is_not_shown(own: Stand) -> None:
    said = makes(own, {**LESSON, "attorney": "Blair Example"}, FIRMS)
    own.go()
    assert STATED in said[0] and LEARNED not in said[0] and LEARNED_SAYS not in said[0]


# -- example 7: a rule the Checker wrote nothing of ------------------------------------------------------------------------


@pytest.mark.parametrize(("left_out", "marked"), [(STATED, LEARNED), (LEARNED, STATED)])
def test_example_7_a_rule_with_no_line_goes_back_to_the_checker_once_and_the_reply_still_goes(
    own: Stand, left_out: str, marked: str
) -> None:
    """It still writes nothing the second time: no third look, and the client is answered."""
    makes(own, FIRMS, LESSON)
    own.does["checker"] = marks(f"RULE {marked}: FOLLOWED, page 1")
    assert own.go() == "filed"
    [told] = went_back(own)
    assert left_out in told
    assert own.replies() == ["It is there."] and len(own.seat.files()) == 1 and "fix" not in own.steps()


def test_a_line_for_every_rule_sends_nothing_back(own: Stand) -> None:
    """The control for example 7."""
    makes(own, FIRMS, LESSON)
    own.does["checker"] = marks(f"RULE {STATED}: FOLLOWED, page 1", f"RULE {LEARNED}: DOES NOT APPLY, no caption")
    assert own.go() == "filed" and went_back(own) == [] and own.steps() == [*ORDINARY]


def test_an_id_named_in_passing_is_not_a_line(own: Stand) -> None:
    makes(own, FIRMS)
    own.does["checker"] = marks(f"I opened the rules file, {STATED} among them.")
    assert own.go() == "filed" and len(went_back(own)) == 1


def test_a_rule_kept_for_other_kinds_of_paper_needs_no_line(own: Stand) -> None:
    said = makes(own, FIRMS, rule(ELSEWHERE, "Spell out dates.", kinds=(OTHER_KIND,)))
    own.does["checker"] = marks(f"RULE {STATED}: FOLLOWED, page 1")
    assert own.go() == "filed" and went_back(own) == [] and "Spell out dates." in said[0]


def test_what_the_second_look_finds_counts_as_the_first_looks_would(own: Stand) -> None:
    makes(own, FIRMS)
    own.does = Again(own.does)
    own.does["checker"] = marks()
    own.does.again = marks(f"WRONG RULE {STATED}: NOT FOLLOWED, page 2 has no number", verdict="\nVERDICT: WRONG")
    own.does["fix"] = own.does["worker"]
    own.does["confirm"] = marks(f"RULE {STATED}: FOLLOWED, page 2")
    assert own.go() == "filed" and own.steps().count("fix") == 1 and own.replies() == ["It is there."]


# -- several papers in one hand-back: a line for each paper a rule was laid for --------------------------------------------

THREE = (("Note 1.docx", KIND), ("Note 2.docx", KIND), ("Note 3.docx", KIND))


def hands_back(
    own: Stand,
    *rules: dict[str, Any],
    papers: tuple[tuple[str, str], ...] = THREE,
    version: str = "",
    lays: tuple[str, ...] = (),
) -> None:
    """The Worker lays the Library for each kind, or for ``lays`` alone, and hands back these papers, each a new one but the first where
    ``version`` names the client's own file it is the next version of."""
    own.seat.firm_files[WORDING] = json.dumps({"rules": list(rules)})

    def work() -> None:
        row = thread.still_ours(own.seat, own.row_home)
        assert not isinstance(row, str)
        for kind in lays or {kind for _name, kind in papers}:
            ok, lines = reading.lay(kind, "", row, seat=own.seat, home=own.row_home, settings={})  # type: ignore[arg-type]
            assert ok, lines
        made: list[dict[str, Any]] = [
            {"path": own.work(name, f"The words of {name}."), "folder_name": "Work", "kind": kind}
            for name, kind in papers
        ]
        if version:
            own.fetch(version)
            del made[0]["folder_name"]
            made[0]["file_id"] = version
        own.back("revision" if version else "new_document", "They are there.", *made)

    own.does["worker"] = own.does["fix"] = work


def line(rid: str, mark: str, paper: int) -> str:
    return f"RULE {rid}: {mark}, Note {paper}.docx, page 1"


def test_one_line_for_three_papers_goes_back_to_the_checker_once_and_the_reply_still_goes(own: Stand) -> None:
    hands_back(own, FIRMS)
    own.does["checker"] = marks(line(STATED, "FOLLOWED", 1))
    assert own.go() == "filed"
    [told] = went_back(own)
    assert told.count(STATED) == 2, "what the Checker wrote, and the rule named as short of a line"
    assert "one line for each paper" in told
    assert own.replies() == ["They are there."] and len(own.seat.files()) == 3 and "fix" not in own.steps()


def test_a_line_for_each_of_three_papers_sends_nothing_back(own: Stand) -> None:
    hands_back(own, FIRMS, LESSON)
    own.does["checker"] = marks(*(line(r, "FOLLOWED", n) for r in (STATED, LEARNED) for n in (1, 2, 3)))
    assert own.go() == "filed" and own.steps() == [*ORDINARY] and own.replies() == ["They are there."]


def test_only_the_rule_short_of_a_line_is_asked_for(own: Stand) -> None:
    hands_back(own, FIRMS, LESSON)
    own.does["checker"] = marks(*(line(STATED, "FOLLOWED", n) for n in (1, 2, 3)), line(LEARNED, "FOLLOWED", 1))
    assert own.go() == "filed"
    [told] = went_back(own)
    assert told.count(LEARNED) == 2 and told.count(STATED) == 3


@pytest.mark.parametrize("bad", [1, 2, 3])
def test_a_stated_rule_not_followed_in_one_of_three_papers_is_wrong(own: Stand, bad: int) -> None:
    hands_back(own, FIRMS)
    own.does["checker"] = marks(*(line(STATED, "NOT FOLLOWED" if n == bad else "FOLLOWED", n) for n in (1, 2, 3)))
    own.does["confirm"] = marks(line(STATED, "FOLLOWED", bad))
    assert own.go() == "filed" and went_back(own) == [] and own.steps() == [*ORDINARY, "fix", "confirm"]


def test_a_paper_owed_under_a_rule_kept_for_another_kind_sends_the_work_back(own: Stand) -> None:
    """Such a rule is laid for no paper here, so it has no line and no mark of its own: the Checker's WRONG line is
    what code acts on, whatever its last line says, with every laid rule followed."""
    hands_back(own, FIRMS)
    followed = [line(STATED, "FOLLOWED", n) for n in (1, 2, 3)]
    own.does["checker"] = marks(*followed, "WRONG: the cover note rule r9 calls for is neither made nor on the matter")
    own.does["confirm"] = marks(*followed)
    assert own.go() == "filed" and went_back(own) == [] and own.steps() == [*ORDINARY, "fix", "confirm"]


@pytest.mark.parametrize("bad", [1, 3])
def test_a_rule_kept_where_it_applies_and_short_of_the_paper_it_calls_for_is_wrong(own: Stand, bad: int) -> None:
    """A stated rule can be kept in the one paper it limits and still be broken: the paper it says goes with the set
    was not made. The Checker marks that on one line; the lines saying it does not apply elsewhere do not outweigh it."""
    hands_back(own, FIRMS)
    own.does["checker"] = marks(*(line(STATED, "NOT FOLLOWED" if n == bad else "DOES NOT APPLY", n) for n in (1, 2, 3)))
    own.does["confirm"] = marks(line(STATED, "FOLLOWED", bad))
    assert own.go() == "filed" and went_back(own) == [] and own.steps() == [*ORDINARY, "fix", "confirm"]


def test_what_the_look_asked_for_again_finds_in_another_paper_is_wrong(own: Stand) -> None:
    hands_back(own, FIRMS)
    own.does = Again(own.does)
    own.does["checker"] = marks(line(STATED, "FOLLOWED", 1))
    own.does.again = marks(line(STATED, "FOLLOWED", 2), line(STATED, "NOT FOLLOWED", 3))
    own.does["confirm"] = marks(line(STATED, "FOLLOWED", 3))
    assert own.go() == "filed" and len(went_back(own)) == 1 and own.steps().count("fix") == 1


@pytest.mark.parametrize("lines", [1, 0])
def test_a_rule_laid_for_one_kind_needs_a_line_only_for_the_papers_of_that_kind(own: Stand, lines: int) -> None:
    hands_back(own, FIRMS, papers=(("Note 1.docx", KIND), ("List.docx", OTHER_KIND)))
    own.does["checker"] = marks(*[line(STATED, "FOLLOWED", 1)] * lines)
    assert own.go() == "filed" and len(went_back(own)) == 1 - lines


def test_a_stated_rule_that_does_not_apply_to_one_paper_sends_nothing_back(own: Stand) -> None:
    hands_back(own, FIRMS)
    own.does["checker"] = marks(*(line(STATED, "DOES NOT APPLY" if n == 2 else "FOLLOWED", n) for n in (1, 2, 3)))
    assert own.go() == "filed" and own.steps() == [*ORDINARY] and own.replies() == ["They are there."]


@pytest.mark.parametrize(("lines", "asked"), [(4, 1), (5, 0)])
def test_five_papers_of_two_kinds_under_one_rule_need_five_lines(own: Stand, lines: int, asked: int) -> None:
    papers = tuple((f"Paper {n}.docx", KIND if n % 2 else OTHER_KIND) for n in range(5))
    hands_back(own, rule(STATED, STATED_SAYS, kinds=(KIND, OTHER_KIND)), papers=papers)
    own.does["checker"] = marks(*(line(STATED, "FOLLOWED", n) for n in range(lines)))
    assert own.go() == "filed" and len(went_back(own)) == asked and len(own.seat.files()) == 5


@pytest.mark.parametrize(("lines", "asked"), [(1, 1), (2, 0)])
def test_a_new_version_and_a_new_paper_in_one_hand_back_need_a_line_each(own: Stand, lines: int, asked: int) -> None:
    fid = own.seat.add_file("Note 1.docx", word("Theirs."))
    hands_back(own, FIRMS, papers=THREE[:2], version=fid)
    own.does["checker"] = marks(*(line(STATED, "FOLLOWED", n + 1) for n in range(lines)))
    assert own.go() == "filed" and len(went_back(own)) == asked and own.replies() == ["They are there."]
    assert sorted(own.sent()) == ["send_file", "send_version"]


def test_one_paper_whose_kind_was_not_named_owes_a_rule_laid_twice_one_line(own: Stand) -> None:
    """It answers to every kind laid out, and is still one paper."""
    both = rule(STATED, STATED_SAYS, kinds=(KIND, OTHER_KIND))
    hands_back(own, both, papers=(("Note 1.docx", KIND), ("List.docx", OTHER_KIND)))
    laid = own.does["worker"]

    def work() -> None:
        laid()
        own.back("new_document", "It is there.", {"path": own.work(), "folder_name": "Work"})

    own.does["worker"] = work
    own.does["checker"] = marks(line(STATED, "FOLLOWED", 1))
    assert own.go() == "filed" and own.steps() == [*ORDINARY]


UNLAID = "cover_sheet"


@pytest.mark.parametrize("beside", [UNLAID, ""], ids=["a kind nobody laid", "no kind"])
@pytest.mark.parametrize(("short", "asked"), [(0, 0), (1, 1)])
def test_a_paper_beside_one_of_a_laid_kind_owes_no_line_of_its_rules(
    own: Stand, beside: str, short: int, asked: int
) -> None:
    """The papers of the laid kind still owe one each."""
    hands_back(own, FIRMS, LESSON, papers=(*THREE[:2], ("Beside.docx", beside)), lays=(KIND,))
    said = [line(r, "FOLLOWED", n) for r in (STATED, LEARNED) for n in (1, 2)]
    own.does["checker"] = marks(*said[short:])
    assert own.go() == "filed" and len(went_back(own)) == asked and len(own.seat.files()) == 3


def test_a_kind_laid_and_not_handed_back_asks_nothing_of_a_paper_beside_a_laid_one(own: Stand) -> None:
    elsewhere = rule(ELSEWHERE, "Spell out dates.", kinds=(OTHER_KIND,))
    hands_back(own, FIRMS, elsewhere, papers=(THREE[0], ("Beside.docx", UNLAID)), lays=(KIND, OTHER_KIND))
    own.does["checker"] = marks(line(STATED, "FOLLOWED", 1))
    assert own.go() == "filed" and own.steps() == [*ORDINARY]


@pytest.mark.parametrize(("lines", "asked"), [(1, 0), (0, 1)])
def test_where_no_papers_kind_was_laid_one_line_for_each_rule_is_enough(own: Stand, lines: int, asked: int) -> None:
    hands_back(own, FIRMS, papers=(("Note 1.docx", UNLAID), ("Note 2.docx", "")), lays=(KIND,))
    own.does["checker"] = marks(*[line(STATED, "FOLLOWED", 1)] * lines)
    assert own.go() == "filed" and len(went_back(own)) == asked


# -- the three marks and what each is worth --------------------------------------------------------------------------------


@pytest.mark.parametrize("mark", ["FOLLOWED", "NOT FOLLOWED", "DOES NOT APPLY"])
@pytest.mark.parametrize("record", [FIRMS, LESSON], ids=["stated", "learned"])
def test_only_a_stated_rule_not_followed_sends_the_work_back(own: Stand, record: dict[str, Any], mark: str) -> None:
    """By the mark itself, whatever the last line says: a stated rule not followed is WRONG, a learned one COULD BE BETTER."""
    makes(own, record)
    own.does["checker"] = marks(f"RULE {record['rule_id']}: {mark}, page 2")
    own.does["fix"] = own.does["worker"]
    own.does["confirm"] = marks(f"RULE {record['rule_id']}: FOLLOWED, page 2")
    assert own.go() == "filed" and own.replies() == ["It is there."] and went_back(own) == []
    assert ("fix" in own.steps()) is (record is FIRMS and mark == "NOT FOLLOWED")


def test_the_checker_is_told_the_three_marks(own: Stand) -> None:
    makes(own, FIRMS)
    own.go()
    assert all(mark in own.given("checker") for mark in ("FOLLOWED", "NOT FOLLOWED", "DOES NOT APPLY"))


# -- what the request taught -----------------------------------------------------------------------------------------------

TAUGHT = {
    "stated": {"how": "stated", "rule": "Send a checklist with every widget note.", "proof": ["Every note gets a checklist."],
               "message_id": "M-901", "about": "wording", "kinds": [KIND], "whose": "everyone"},
    "learned": {"how": "learned", "rule": LEARNED_SAYS, "proof": ["Each party goes on its own line."],
                "message_id": "M-901", "about": "wording", "kinds": [KIND], "whose": "sender",
                "evidence": [{"kind": "said", "file": "F-901"}]},
}  # fmt: skip


def route(own: Stand, answer: Callable[[], dict[str, Any]]) -> list[tuple[dict[str, Any], int]]:
    """The seat's one route for a rule, answering as told: each thing handed to it, and how many replies had gone."""
    taken: list[tuple[dict[str, Any], int]] = []

    def op(**given: Any) -> dict[str, Any]:
        taken.append((given, len(own.seat.replies)))
        return answer()

    own.seat._op_handover_rule = op  # type: ignore[attr-defined]
    return taken


def test_a_stated_rule_and_a_lesson_are_handed_over_after_the_reply(own: Stand) -> None:
    makes(own, rules=[TAUGHT["learned"], TAUGHT["stated"]])
    taken = route(own, lambda: {"ok": True, "accepted": True, "held": "ab12cd34"})
    assert own.go() == "filed" and own.replies() == ["It is there."]
    assert [(given["how"], replies) for given, replies in taken] == [("learned", 1), ("stated", 1)]
    for given, _replies in taken:
        said = TAUGHT[given["how"]]
        assert {k: given.get(k) for k in said} == said, "what the Worker wrote, unchanged"
        assert given["owed_id"] == own.row_home.name


@pytest.mark.parametrize("many", [1, 3, 40])
@pytest.mark.parametrize("answers", [True, False], ids=["slow", "slow, and then none"])
def test_however_slow_the_seat_is_on_a_rule_the_reply_has_gone(own: Stand, many: int, answers: bool) -> None:
    """The time is counted, not waited. FALSIFIER: give one before the reply, and the client waits its 900 seconds."""
    clock, went = [0], list[int]()

    def slow() -> dict[str, Any]:
        clock[0] += 900
        if not answers:
            raise TimeoutError("no answer")
        return {"ok": True, "accepted": True, "held": "ab12cd34"}

    held = own.seat.call

    def call(op: str, **args: Any) -> dict[str, Any]:
        went.extend([clock[0]] if op == "handover_deliver" else [])
        return held(op, **args)

    makes(own, rules=[{**TAUGHT["stated"], "rule": f"Rule {n}."} for n in range(many)])
    taken = route(own, slow)
    own.patch.setattr(own.seat, "call", call)
    assert own.go() == "filed" and own.replies() == ["It is there."] and went == [0]
    assert len(taken) == many * (1 if answers else 2)


@pytest.mark.parametrize("fails", ["refused", "no answer"])
@pytest.mark.parametrize("how", ["stated", "learned"])
def test_a_route_that_takes_nothing_never_stops_or_changes_the_reply(own: Stand, how: str, fails: str) -> None:
    def answer() -> dict[str, Any]:
        if fails == "no answer":
            raise OSError("connection reset")
        return {"ok": True, "accepted": False, "reason": "not in what they wrote"}

    makes(own, rules=[TAUGHT[how]])
    taken = route(own, answer)
    assert own.go() == "filed" and own.replies() == ["It is there."] and len(own.seat.files()) == 1
    assert taken, "it was handed to the seat"


# -- example 9: nothing said, nothing kept ----------------------------------------------------------------------------------


def test_example_9_a_request_with_no_rule_and_no_correction_is_as_before(own: Stand) -> None:
    said = makes(own)
    taken = route(own, lambda: {"ok": True, "accepted": True, "held": "ab12cd34"})
    assert own.go() == "filed" and own.go() == "filed"
    assert own.steps() == [*ORDINARY] and own.sent() == ["send_file"] and own.replies() == ["It is there."]
    assert taken == [] and "NO RULES recorded" in said[0] and "Learned from" not in said[0]


# -- risk 1: a workspace one version behind ---------------------------------------------------------------------------------


def _old_shown(wording: bytes, kind: str, person: str) -> list[str]:
    """What ``reading.rules`` read out of ``wording.json`` for this kind before ``how`` and ``evidence`` were known: the
    firm's and the person's own, by kind, whatever else the record says."""
    shown = []
    for kept in json.loads(wording)["rules"]:
        parts = kept.get("wording") or [kept.get("text")]
        kinds, who = kept.get("doc_kinds") or wording_rules_store.KINDS, kept.get("attorney")
        if (not who or who.casefold() == person.casefold()) and (kind in kinds):
            shown += [" ".join(str(p).split()) for p in parts if p]
    return shown


def test_risk_1_a_workspace_one_version_behind_is_never_shown_a_candidate() -> None:
    """The seat's own code puts the records in the store; the old workspace reads it. One unexplained edit is refused at
    the store's door, so there is nothing for the old reader to mistake for a rule."""
    from shared import wording_rules

    base = {"doc_kinds": [KIND], "instructed_by": REQUESTER, "at": "2026-03-04T10:00:00Z"}
    lesson = {**base, "attorney": SIGNER, "how": "learned"}
    edit = {"kind": "edit", "file": "F-901", "at": "2026-03-04"}
    arriving = [
        {**base, "id": STATED, "text": STATED_SAYS},
        {**lesson, "id": LEARNED, "text": LEARNED_SAYS, "evidence": [{**edit, "kind": "said", "email": "M-901"}]},
        {**lesson, "id": ELSEWHERE, "text": "Single-space it.", "evidence": [edit]},  # the candidate
    ]
    kept: list[Any] = []
    for item in arriving:
        added, _notes, _ended = wording_rules.merge(kept, item, 50)
        kept = added if added is not None else kept
    doc = wording_rules.compile_adjustments({"voice": kept})
    assert doc is not None
    assert _old_shown(wording_rules.render(doc), KIND, SIGNER) == [STATED_SAYS, LEARNED_SAYS]
    assert _old_shown(wording_rules.render(doc), KIND, "Blair Example") == [STATED_SAYS]
