"""What code reads of the agents' words, lists of the work and adds up in it: the verdict, the name a file is saved
under, what changed, the totals, and the line of an act that waits. Every value is invented."""

from __future__ import annotations

import json
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest

from document_deliverables.plumbing import CASE_FILES, Row, files
from document_deliverables.reply import with_acts
from document_deliverables.tests.plumbing.fake_seat import MATTER, ROW, Killed
from document_deliverables.tests.stand import Stand, stand
from document_deliverables.tests.test_strip import word

__all__ = ["stand"]  # the fixture
ACT = "[act 7K2M9P4Q]"
CAPTION, BODY, LAST = "Heron v. Plover", "The first ground.", "The last ground."


def paper(*paragraphs: str) -> bytes:
    return word("</w:t></w:r></w:p><w:p><w:r><w:t>".join(paragraphs))


def hands_back(stand: Stand, *paragraphs: str, name: str = "Work.docx", **more: Any) -> Callable[[], None]:
    """A step that leaves one new Word file of these paragraphs."""

    def works() -> None:
        path = Path(stand.work(name))
        path.write_bytes(paper(*paragraphs))
        message = more.pop("message", "It is there.")
        stand.back("new_document", message, {"path": str(path), "folder_name": "Work"}, **more)

    return works


def listed(stand: Stand) -> str:
    return (stand.row_home / "read" / "changes.txt").read_text()


# -- the verdict and the Lead's ending ---------------------------------------------------------------------------------


def fixed_after(stand: Stand, confirm: str, first: str = "WRONG: the date.\nVERDICT: WRONG") -> None:
    stand.makes()
    stand.makes("fix")
    stand.does["checker"] = lambda: first
    stand.does["confirm"] = stand.does["confirm 2"] = lambda: confirm


PLAIN = [
    "VERDICT: RIGHT",
    "Good.\n**VERDICT: RIGHT.**\n\n",
    "WRONG: the date. Fixed, page 2.\nVERDICT: RIGHT",
    "**VERDICT:** RIGHT",
    "VERDICT: **RIGHT**",
    "> VERDICT: RIGHT",
    "# VERDICT: RIGHT",
    "- VERDICT: RIGHT",
    "Verdict: Right",
    "VERDICT: RIGHT\n---",
    "```\nVERDICT: RIGHT\n```",
]
NO_ANSWER = [
    "VERDICT: RIGHT - all fixed",
    "VERDICT: RIGHT (both fixed)",
    "VERDICT:RIGHT",
    "VERDICT: RIGHT\n\nNOTE DISAGREES: note 3.",
    "VERDICT: RIGHT\nPREFERENCES RIGHT: none",
    "VERDICT: RIGHT except the total",
    "VERDICT: RIGHT once the date on page 2 is fixed",
    "VERDICT: RIGHT or WRONG",
    "It is all in order.",
]


@pytest.mark.parametrize("said", PLAIN)
def test_a_plain_right_is_the_answer_at_the_confirm_whatever_marks_it_wears(stand: Stand, said: str) -> None:
    """A line above it that opens with WRONG may say what was fixed: there the verdict decides."""
    fixed_after(stand, said)
    assert stand.go() == "filed" and stand.steps() == ["lead", "worker", "checker", "fix", "confirm"]


@pytest.mark.parametrize("said", PLAIN[:2] + PLAIN[3:])
def test_a_plain_right_is_the_answer_at_the_first_check(stand: Stand, said: str) -> None:
    stand.makes()
    stand.does["checker"] = lambda: said
    assert stand.go() == "filed" and stand.steps() == ["lead", "worker", "checker"]


@pytest.mark.parametrize("said", NO_ANSWER)
@pytest.mark.parametrize("then", ["VERDICT: RIGHT", "VERDICT: WRONG", "VERDICT: RIGHT, I think", "Fine."])
def test_a_last_line_that_is_no_answer_is_asked_for_once_more(stand: Stand, said: str, then: str) -> None:
    """FALSIFIER: take it for WRONG, and the finished document goes to SMD; take RIGHT and more for right."""
    fixed_after(stand, said)
    stand.does["verdict of confirm"] = stand.does["verdict of confirm 2"] = lambda: then
    right = then == "VERDICT: RIGHT"
    assert stand.go() == ("filed" if right else "person:still_wrong")
    more = [] if right else ["fix 2", "confirm 2", "verdict of confirm 2"]
    assert stand.steps() == ["lead", "worker", "checker", "fix", "confirm", "verdict of confirm", *more]
    asked = stand.given("verdict of confirm")
    assert "answer with that one line alone" in asked and said in asked


@pytest.mark.parametrize("then", ["VERDICT: RIGHT", "VERDICT: WRONG", "Fine."])
def test_the_first_check_is_asked_once_more_too(stand: Stand, then: str) -> None:
    fixed_after(stand, "VERDICT: RIGHT", first="VERDICT: RIGHT - no findings")
    stand.does["verdict of checker"] = lambda: then
    more = [] if then == "VERDICT: RIGHT" else ["fix", "confirm"]
    assert stand.go() == "filed"
    assert stand.steps() == ["lead", "worker", "checker", "verdict of checker", *more]


@pytest.mark.parametrize("said", ["VERDICT: RIGHT\nOn a second look: VERDICT: WRONG", "VERDICT: RIGHT\nWRONG: page 2."])
def test_a_second_thought_below_the_verdict_never_passes_unasked(stand: Stand, said: str) -> None:
    fixed_after(stand, said)
    stand.does["verdict of confirm"] = stand.does["verdict of confirm 2"] = lambda: "VERDICT: WRONG"
    assert stand.smds() == "still_wrong"


@pytest.mark.parametrize("said", ["VERDICT: WRONG", "VERDICT: RIGHT\n- VERDICT: WRONG", "**Verdict: wrong.**"])
def test_a_plain_wrong_is_the_answer_and_is_not_asked_again(stand: Stand, said: str) -> None:
    fixed_after(stand, said)
    assert stand.smds() == "still_wrong" and stand.steps()[-3:] == ["confirm", "fix 2", "confirm 2"]


@pytest.mark.parametrize("mark", ["", "- ", "* ", "1. ", "2) ", "### ", "**", "> - "])
@pytest.mark.parametrize("end", ["VERDICT: RIGHT", "VERDICT: RIGHT - no more"])
def test_a_finding_above_a_right_verdict_at_the_first_check_is_wrong_unasked(stand: Stand, mark: str, end: str) -> None:
    fixed_after(stand, "VERDICT: RIGHT", first=f"{mark}WRONG: the date.\n{end}")
    assert stand.go() == "filed" and stand.steps() == ["lead", "worker", "checker", "fix", "confirm"]


@pytest.mark.parametrize("said", ["Nothing here is WRONG.\nVERDICT: RIGHT", "WRONGLY put.\nVERDICT: RIGHT"])
def test_the_word_inside_a_line_is_no_finding(stand: Stand, said: str) -> None:
    stand.makes()
    stand.does["checker"] = lambda: said
    assert stand.go() == "filed" and stand.steps() == ["lead", "worker", "checker"]


@pytest.mark.parametrize(
    ("said", "how"),
    [
        ("LEAD: PLAN (three steps)", "filed"),
        ("LEAD: NOTHING ASKED - a thanks alone", "closed:nothing_asked"),
        ("**LEAD: ALREADY ANSWERED ours-1** (this morning)", "closed:already_answered"),
    ],
)
def test_the_leads_ending_is_read_by_its_opening_words(stand: Stand, said: str, how: str) -> None:
    stand.makes()
    stand.does["lead"] = lambda: f"1. Do it.\n{said}"
    assert stand.go() == how
    if how == "closed:already_answered":
        assert stand.seat.deliveries[ROW]["answered_by"] == "ours-1"


# -- new paper or new version ------------------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("there", "made"),
    [
        ("Complaint.docx", "Amended Complaint.docx"),
        ("Notice of Deposition.docx", "First Amended Notice of Deposition.docx"),
        ("Responses, Set One.docx", "Supplemental Responses, Set One.docx"),
    ],
)
def test_an_amended_or_supplemental_paper_is_saved_beside_the_one_it_amends(
    stand: Stand, there: str, made: str
) -> None:
    fid = stand.seat.add_file(there, word("Theirs."))
    stand.does["worker"] = lambda: (stand.fetch(fid), hands_back(stand, "Ours.", name=made)())
    assert stand.go() == "filed" and stand.sent() == ["send_file"]
    assert sorted(f["name"] for f in stand.seat.files()) == sorted([there, made])


# -- what changed ------------------------------------------------------------------------------------------------------


def test_a_fix_that_also_drops_a_paragraph_shows_it_at_the_confirm(stand: Stand) -> None:
    stand.does["worker"] = hands_back(stand, "Heron v. Plovr", BODY, LAST)
    stand.does["checker"] = lambda: "WRONG: the caption.\nVERDICT: WRONG"
    stand.does["fix"] = hands_back(stand, CAPTION, LAST)
    seen = list[str]()
    says = stand.does["confirm 2"] = lambda: "WRONG: a ground is gone.\nVERDICT: WRONG"
    stand.does["confirm"] = lambda: seen.append(listed(stand)) or says()
    assert stand.smds() == "still_wrong" and not stand.seat.files()
    assert "beside the copy the Checker read (" in seen[0] and f"LEFT OUT, body 2: {BODY}" in seen[0]
    assert f"NOW: {CAPTION}" in seen[0] and LAST not in seen[0]
    assert "What code lists for you" in stand.given("confirm")
    assert "What code lists for you" not in stand.given("checker")  # a first draft: there is nothing beside it


def test_a_paper_nobody_read_is_put_to_the_checker_once(stand: Stand, monkeypatch: pytest.MonkeyPatch) -> None:
    """Fetched for the work and never looked at; one more comes with the fix, and only that one is new to the confirm."""
    here, texts = stand.row_home / CASE_FILES, {b"%PDF-1": ["", ""], b"%PDF-2": ["", ""]}
    monkeypatch.setattr(files, "_layers", lambda path: texts.get(path.read_bytes()))
    seen, makes = list[str](), hands_back(stand, CAPTION, BODY)

    def brings(n: int) -> None:
        makes()
        here.mkdir(parents=True, exist_ok=True)
        (here / f"f-{n} Letter {n}.pdf").write_bytes(b"%%PDF-%d" % n)

    def reads() -> None:  # one of the two pages the Checker was already given: the paper is not put to it again
        (page := stand.row_home / "pages" / "f-1" / "1.txt").parent.mkdir(parents=True)
        page.write_text(f"=== Letter 1.pdf | page 1 | {files.BY_AGENT} ===\nSeen.\n")

    stand.does |= {"worker": lambda: brings(1), "fix": lambda: (brings(2), reads())}
    stand.does["checker"] = lambda: seen.append(listed(stand)) or "WRONG: page 1 says it.\nVERDICT: WRONG"
    stand.does["confirm"] = lambda: seen.append(listed(stand)) or "VERDICT: RIGHT"
    assert stand.go() == "filed"
    assert "NOT READ: pages 1-2 of " in seen[0] and "Letter 1.pdf" in seen[0]
    assert "What code lists for you" in stand.given("checker")
    assert "NOT READ: pages 1-2 of " in seen[1] and "Letter 2.pdf" in seen[1] and "Letter 1.pdf" not in seen[1]


def test_the_copy_the_checker_read_outlives_a_kill_in_the_fix(stand: Stand) -> None:
    """FALSIFIER: set the files aside as the fix is started again, and what it had already dropped is never listed."""
    stand.does["worker"] = hands_back(stand, CAPTION, BODY, LAST)
    stand.does["checker"] = lambda: "WRONG: the caption.\nVERDICT: WRONG"
    drops, killed = hands_back(stand, CAPTION, LAST), list[bool]()

    def fix() -> None:
        drops()
        if not killed:
            killed.append(True)
            raise Killed

    stand.does["fix"] = fix
    with pytest.raises(Killed):
        stand.go()
    assert stand.go() == "filed" and f"LEFT OUT, body 2: {BODY}" in listed(stand)


def test_a_file_dropped_or_brought_in_by_the_fix_is_said(stand: Stand) -> None:
    stand.does["worker"] = hands_back(stand, BODY, name="One.docx")
    stand.does["checker"] = lambda: "WRONG: the name.\nVERDICT: WRONG"
    stand.does["fix"] = hands_back(stand, LAST, name="Two.docx")
    assert stand.go() == "filed"
    assert "Two.docx: a file the Checker has not read" in listed(stand)
    assert "One.docx: handed back before the fix, and not now" in listed(stand)


def test_a_new_version_is_listed_beside_the_clients_own_copy(stand: Stand) -> None:
    fid = stand.seat.add_file("Theirs.docx", paper(CAPTION, BODY, LAST))

    def works() -> None:
        stand.fetch(fid)
        path = Path(stand.work())
        path.write_bytes(paper(CAPTION, BODY, "A new ground.", LAST))
        stand.back("revision", "It is changed.", {"path": str(path), "file_id": fid})

    stand.does["worker"] = works
    assert stand.go() == "filed" and "beside the client's own copy (" in listed(stand)
    assert "ADDED, body 3: A new ground." in listed(stand)
    assert "changes.txt" in stand.given("checker")


def test_a_ready_made_runs_document_is_listed_beside_what_the_run_made(stand: Stand) -> None:
    stand.judged(0, "{}")
    visits = [f"Visit {n} to Dr. Wren." for n in range(1, 21)]

    def works() -> None:
        made = stand.row_home / "recipe" / "run-1" / "filed" / "Visits.docx"
        made.parent.mkdir(parents=True)
        made.write_bytes(paper(*visits))
        hands_back(stand, *visits[:17])()

    stand.does["worker"] = works
    assert stand.go() == "filed"
    assert "beside what the ready-made run made (" in listed(stand) and listed(stand).count("LEFT OUT") == 3


def test_after_a_fix_only_what_the_fix_changed_is_listed(stand: Stand) -> None:
    """FALSIFIER: list it beside the client's copy again, and what the Checker passed is put to it a second time."""
    fid = stand.seat.add_file("Theirs.docx", paper(CAPTION, BODY, LAST))
    path = Path(stand.rec.work / "Work.docx")

    def works(*paragraphs: str) -> None:
        stand.fetch(fid)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(paper(*paragraphs))
        short = total("$9.00", "$8.00", where="reply")
        stand.back("revision", "It is $9.00.", {"path": str(path), "file_id": fid}, totals=[short])

    stand.does["worker"] = lambda: works(CAPTION, LAST)
    stand.does["checker"] = lambda: "WRONG: the name.\nVERDICT: WRONG"
    stand.does["fix"] = lambda: works("Heron v. Plover, Inc.", LAST)
    assert stand.go() == "filed" and "NOW: Heron v. Plover, Inc." in listed(stand)
    assert "client's own copy" not in listed(stand) and "LEFT OUT" not in listed(stand)
    assert "its parts come to $8.00. Unchanged by the fix: still WRONG if you found it WRONG." in listed(stand)


def test_a_wrong_total_the_fix_left_as_it_was_is_still_said_to_be_wrong(stand: Stand) -> None:
    """FALSIFIER: say only that it was the same before, which the Checker's page reads as judged already."""
    given = [total("$1,500.00", "$1,000.00")]
    stand.does["worker"] = stand.does["fix"] = hands_back(stand, "Total $1,500.00", totals=given)
    stand.does["checker"] = lambda: "WRONG: the total.\nVERDICT: WRONG"
    stand.does["confirm"] = stand.does["confirm 2"] = lambda: "WRONG: the total.\nVERDICT: WRONG"
    assert stand.smds() == "still_wrong"
    assert "nothing changed" in listed(stand)
    assert (
        listed(stand)
        .splitlines()[-1]
        .endswith("its parts come to $1,000.00. Unchanged by the fix: still WRONG if you found it WRONG.")
    )


@pytest.mark.parametrize("keeps", [True, False])
def test_a_later_draft_saved_as_a_new_file_is_listed_beside_the_one_it_was_made_from(stand: Stand, keeps: bool) -> None:
    fid = stand.seat.add_file("Demand.docx", paper(CAPTION, BODY, LAST))
    drafts = hands_back(stand, *((CAPTION, LAST) if keeps else ("Another paper.", "Its words.")), name="Demand v2.docx")
    stand.does["worker"] = lambda: (stand.fetch(fid), drafts())
    assert stand.go() == "filed" and sorted(f["name"] for f in stand.seat.files()) == ["Demand v2.docx", "Demand.docx"]
    assert ("What code lists for you" in stand.given("checker")) is keeps
    assert (f"LEFT OUT, body 2: {BODY}" in listed(stand)) is keeps


def test_the_count_given_is_every_line_of_the_list(stand: Stand) -> None:
    fid = stand.seat.add_file("Theirs.docx", paper(CAPTION, BODY, LAST, "Page two."))
    drafts = hands_back(stand, "Heron v. Plover, Inc.", "The first ground, corrected.", LAST, "Page two.", "One more.")
    stand.does["worker"] = lambda: (stand.fetch(fid), drafts())
    assert stand.go() == "filed" and len(listed(stand).splitlines()) == 6
    assert "changes.txt: 6 lines." in stand.given("checker")


def test_the_list_opens_with_how_many_were_changed(stand: Stand) -> None:
    """Every entry's finding turned round, its date and clinic kept: code passes it, so the Checker is told how many."""
    stand.judged(0, "{}")
    made = [f"0{1 + n % 9}/1{n % 10}/2024 Lark Clinic {n}: right knee pain and was told to rest." for n in range(30)]
    now = [x.replace("right knee pain and was told to rest", "left knee pain and was cleared for work") for x in made]

    def works() -> None:
        path = stand.row_home / "recipe" / "recipe-1" / "filed" / "Visits.docx"
        path.parent.mkdir(parents=True)
        path.write_bytes(paper(*made))
        hands_back(stand, *now)()

    stand.does["worker"] = works
    assert stand.go() == "filed"
    assert listed(stand).splitlines()[0].endswith("Visits.docx): 30 of its 30 paragraphs were changed")


def test_the_fetched_copy_itself_is_not_taken_back(stand: Stand) -> None:
    fid = stand.seat.add_file("Theirs.docx", paper(CAPTION, BODY, LAST))

    def edits_it() -> None:
        at = stand.fetch(fid)
        at.write_bytes(paper(CAPTION, LAST))
        stand.back("revision", "It is changed.", {"path": str(at), "file_id": fid})

    stand.does["worker"] = stand.does["fix refused"] = edits_it
    assert stand.smds() == "not_ready_to_save" and stand.sent() == []
    assert "is what `fetch` gave you" in stand.given("fix refused")


def test_the_clients_copy_is_beside_the_work_after_the_fix_when_the_checker_read_the_fetched_one(stand: Stand) -> None:
    """FALSIFIER: compare after the fix with what the Checker read alone, and the paragraph gone is not said again."""
    fid, theirs = stand.seat.add_file("Theirs.docx", paper(CAPTION, BODY, LAST)), (CAPTION, LAST)

    def edits_it() -> None:
        at = stand.fetch(fid)
        at.write_bytes(paper(*theirs))
        stand.back("revision", "It is changed.", {"path": str(at), "file_id": fid})

    def own_copy() -> None:
        stand.fetch(fid)
        path = Path(stand.work())
        path.write_bytes(paper(*theirs))
        stand.back("revision", "It is changed.", {"path": str(path), "file_id": fid})

    stand.does["worker"], stand.does["fix refused"] = edits_it, own_copy
    assert stand.go() == "filed" and "beside the client's own copy (" in listed(stand)
    assert f"LEFT OUT, body 2: {BODY}" in listed(stand)


def test_the_clients_copy_is_the_one_that_came_whatever_was_done_to_it_here(stand: Stand) -> None:
    """The Worker changes the fetched copy, then hands back a copy of that. FALSIFIER: compare with the one it changed,
    and the two are the same."""
    fid = stand.seat.add_file("Theirs.docx", paper(CAPTION, BODY, LAST))

    def works() -> None:
        at = stand.fetch(fid)
        at.write_bytes(paper(CAPTION, LAST))
        path = Path(stand.work())
        path.write_bytes(at.read_bytes())
        stand.back("revision", "It is changed.", {"path": str(path), "file_id": fid})

    stand.does["worker"] = works
    assert stand.go() == "filed" and "beside the client's own copy (" in listed(stand)
    assert f"LEFT OUT, body 2: {BODY}" in listed(stand) and "What code lists for you" in stand.given("checker")


def test_the_copy_that_came_is_the_clients_newest_one(stand: Stand) -> None:
    fid = stand.seat.add_file("Theirs.docx", paper(CAPTION, BODY))
    stand.fetch(fid)
    stand.seat.matters[MATTER]["files"][fid]["data"] = paper(CAPTION, BODY, LAST)
    at = stand.fetch(fid)
    (kept,) = (stand.row_home / files.AS_FETCHED).iterdir()
    assert kept.name == at.name and kept.read_bytes() == at.read_bytes() == paper(CAPTION, BODY, LAST)


def test_an_earlier_try_of_the_same_run_is_not_said_to_be_missing(stand: Stand) -> None:
    stand.judged(0, "{}")
    visits = [f"Heron visit {v}." for v in range(9)]

    def works() -> None:
        for n, more in enumerate(([], ["A late visit."]), 1):
            made = stand.row_home / "recipe" / f"recipe-{n}" / "filed" / "Heron.docx"
            made.parent.mkdir(parents=True)
            made.write_bytes(paper(*visits, *more))
        hands_back(stand, *visits, "A late visit.")()

    stand.does["worker"] = works
    assert stand.go() == "filed" and "not handed back" not in listed(stand)


def test_a_new_paper_that_shares_only_a_caption_is_not_beside_the_short_one_it_came_from(stand: Stand) -> None:
    caption = [f"Caption line {n}" for n in range(8)]
    short = paper(*caption, "PROOF OF SERVICE", "I served it by mail.", "I am over 18.", "Signed")
    fid = stand.seat.add_file("Proof of Service.docx", short)
    makes = hands_back(stand, *caption, "MOTION", *(f"Argument {n}." for n in range(30)), name="Motion.docx")
    stand.does["worker"] = lambda: (stand.fetch(fid), makes())
    assert stand.go() == "filed" and "What code lists for you" not in stand.given("checker")


def test_of_two_runs_the_one_not_handed_back_is_said(stand: Stand) -> None:
    stand.judged(0, "{}")

    def works() -> None:
        for n, who in enumerate(("Heron", "Plover"), 1):
            made = stand.row_home / "recipe" / f"run-{n}" / "filed" / f"{who}.docx"
            made.parent.mkdir(parents=True)
            made.write_bytes(paper(*(f"{who} visit {v}." for v in range(9))))
        hands_back(stand, *(f"Heron visit {v}." for v in range(9)))()

    stand.does["worker"] = works
    assert stand.go() == "filed"
    assert "Plover.docx: made by a ready-made run, and not handed back" in listed(stand)
    assert "Heron.docx: made by" not in listed(stand)


# -- the totals --------------------------------------------------------------------------------------------------------


def total(said: Any, *parts: Any, where: str = "Work.docx") -> dict[str, Any]:
    return {"where": where, "total": said, "parts": [*parts]}


@pytest.mark.parametrize(
    ("prints", "given", "why"),
    [
        ("approximately $12,000", total("$11,950.25", "$11,000.25", "$950"), "does not find it printed"),
        ("$1,234.5", total("$1,234.5", "$1,000", "$234.5"), "does not find it printed"),
        ("$1.2 million", total("$1,200,000", "$1,200,000"), "does not find it printed"),
        ("One Hundred Thousand and 00/100 Dollars", total("$100,000", "$100,000"), "does not find it printed"),
        ("$50,000 to $75,000", total("$50,000 to $75,000", "$50,000"), "cannot read the total"),
        ("$1,500.00", total("$1,500.00", "$1,000.00"), "its parts come to $1,000.00"),
        ("$1,500.00", "$1,500.00", "cannot read the total"),
        ("$1,500.00", total("about two"), "cannot read the total"),
        ("$1,500.00", total("$1,500.00", "$1,500.00", where="Nowhere.docx"), "does not find it printed"),
        ("$1,500.00", total("$1,500.00", "$1,500.00", where="the reply"), "does not find it printed"),
    ],
)
def test_a_total_code_cannot_vouch_for_is_the_checkers_to_judge_and_stops_no_save(
    stand: Stand, prints: str, given: Any, why: str
) -> None:
    """FALSIFIER: refuse the save over any of them."""
    stand.does["worker"] = hands_back(stand, "Heron Clinic", f"Total: {prints}", totals=[given])
    assert stand.go() == "filed" and stand.steps() == ["lead", "worker", "checker"]
    assert listed(stand).startswith("TOTAL ") and why in listed(stand) and "changes.txt" in stand.given("checker")


@pytest.mark.parametrize("where", ["Work.docx", "Bills, March.docx", "Bills, March", "path"])
def test_totals_that_add_up_and_are_printed_are_not_listed(stand: Stand, where: str) -> None:
    """Subtotals, one taken off and one below zero; the document named as it is saved, or by its path."""
    where = str(stand.rec.work / "Work.docx") if where == "path" else where
    lines = ("Medical $1,500.00", "Wages $700", "Paid ($200.00)", "All $2,000.00", "Net ($300.00)", "Fee 1,250")
    given = [
        total("$1,500.00", "$1,000.00", "$500.00", where=where),
        total("$2,000.00", "$1,500.00", "$700", "-$200.00", where=where),
        total("-$300.00", "$200", "-$500", where=where),
        total("($300.00)", "$200", "($500)", where=where),
        total(1250, 1000, 250, where=where),
    ]
    file = {"path": str(stand.rec.work / "Work.docx"), "name": "Bills, March.docx", "folder_name": "Work"}
    stand.does["worker"] = lambda: (
        hands_back(stand, *lines)(),
        stand.back("new_document", "It is there.", file, totals=given),
    )
    assert stand.go() == "filed" and "What code lists for you" not in stand.given("checker")


def test_a_total_is_looked_for_in_the_file_handed_back_and_never_in_an_old_draft(stand: Stand) -> None:
    def works() -> None:
        old = Path(stand.work("Old.docx"))
        old.write_bytes(paper("Total $5.00"))
        hands_back(stand, "Total $9.00", totals=[total("$5.00", "$5.00", where=str(old))])()

    stand.does["worker"] = works
    assert stand.go() == "filed" and "Old.docx: code does not find it printed there" in listed(stand)


def test_a_document_whose_name_says_reply_is_not_the_reply(stand: Stand) -> None:
    given = [total("$5.00", "$5.00", where="Reply Brief.docx"), total("$7.00", "$7.00", where="the reply")]
    stand.does["worker"] = hands_back(
        stand, "Total $5.00", name="Reply Brief.docx", message="It is $7.00.", totals=given
    )
    assert stand.go() == "filed" and "What code lists for you" not in stand.given("checker")


# -- the line of an act that waits -------------------------------------------------------------------------------------


def noted(*lines: str) -> Row:
    raw = {"envelope": {"seat_notes": [{"request_ref": "r", "text": "\n".join(["Moved one file.", *lines])}]}}
    return Row(owed_id=ROW, request_ref="r", conversation_id="c", claimed_at="", raw=raw)


FIRST = f"Not done: this act waits. The act's line: {ACT} make the folder Drafts"
SECOND = "Not done: this act waits. The act's line: [act 3H8J5R6T] move Heron.pdf to Drafts"


def test_a_reply_that_puts_the_act_in_its_own_words_carries_its_line(stand: Stand) -> None:
    stand.seat.rows[ROW]["envelope"] = {"seat_notes": [{"request_ref": "r", "text": FIRST}]}
    stand.makes(message="The Drafts folder has not been made; reply to go ahead.")
    assert stand.go() == "filed"
    assert stand.replies() == [
        f"The Drafts folder has not been made; reply to go ahead.\n\n{ACT} make the folder Drafts"
    ]


def test_of_two_acts_only_the_one_not_copied_is_added_and_none_twice() -> None:
    said = f"Two wait.\n{ACT} make the folder Drafts"
    assert with_acts(said, noted(FIRST, SECOND)) == f"{said}\n\n[act 3H8J5R6T] move Heron.pdf to Drafts"
    twice = f"{said}\nAgain: {ACT}"
    assert with_acts(twice, noted(FIRST, FIRST)) == twice
    assert with_acts("One waits.", noted(FIRST, FIRST)).count(ACT) == 1
    assert with_acts("None.", noted()) == "None."


def test_an_act_seen_done_already_carries_no_line_and_the_other_does(stand: Stand) -> None:
    """FALSIFIER: put every act's line under the reply, and it asks for a go-ahead to what is there already."""
    stand.seat.rows[ROW]["envelope"] = {"seat_notes": [{"request_ref": "r", "text": f"{FIRST}\n{SECOND}"}]}
    stand.does["worker"] = lambda: stand.back("answer", "The Drafts folder is there now.", acts_done=[ACT])
    assert stand.go() == "filed"
    assert stand.replies() == ["The Drafts folder is there now.\n\n[act 3H8J5R6T] move Heron.pdf to Drafts"]


@pytest.mark.parametrize("first", [{"acts_done": [ACT]}, {}])
def test_an_act_marked_done_is_put_to_the_checker_at_both_checks(stand: Stand, first: dict[str, Any]) -> None:
    """Marked at first, or only by the fix. FALSIFIER: drop its line from the reply with nobody asked to look."""
    seen = dict[str, bool]()
    stand.seat.rows[ROW]["envelope"] = {"seat_notes": [{"request_ref": "r", "text": FIRST}]}

    def looks(step: str, said: str) -> Callable[[], str]:
        return lambda: seen.update({step: "changes.txt" in stand.given(step) and ACT in listed(stand)}) or said

    stand.does["worker"] = lambda: stand.back("answer", "The folder waits.", **first)
    stand.does["fix"] = lambda: stand.back("answer", "The folder is there now.", acts_done=[ACT])
    stand.does["checker"] = looks("checker", "WRONG: the words.\nVERDICT: WRONG")
    stand.does["confirm"] = looks("confirm", "VERDICT: RIGHT")
    assert stand.go() == "filed" and seen == {"checker": bool(first), "confirm": True}
    assert f"ACT marked done by the Worker, its line will not be sent: {ACT}" in listed(stand)


@pytest.mark.parametrize("mark", ["- ", "* ", "1. ", "  • "])
def test_an_act_in_a_list_is_an_act(mark: str) -> None:
    assert with_acts("It waits.", noted(f"{mark}{FIRST}")) == f"It waits.\n\n{ACT} make the folder Drafts"


# -- a lasting preference ----------------------------------------------------------------------------------------------


def prefers(stand: Stand, *quotes: Any) -> Callable[[], None]:
    said = [{"quote": q, "kind": "a_kind"} for q in quotes]
    return lambda: stand.back("answer", "It is noted.", preferences=said)


def recorded(stand: Stand) -> list[Any]:
    return [p["quote"] for p in stand.seat.preferences]


def dropped(stand: Stand) -> list[int]:
    """Which ones SMD is told of."""
    at = stand.row_home / "preferences-dropped.json"
    said = json.loads(at.read_text()) if at.exists() else []
    assert {p["code"] for p in said} <= {"not_kept"}
    return [p["answer"] for p in said]


GOOD, BAD = "Date first.", ["Use em dashes."]


def test_a_preference_goes_to_the_seat_in_its_pieces_and_a_plain_one_as_it_was(stand: Stand) -> None:
    stand.does["worker"] = prefers(stand, ["Never:", " Use  em dashes. "], GOOD, ["Short words."], [])
    stand.does["checker"] = lambda: "PREFERENCES RIGHT: 1, 2, 3, 4\nVERDICT: RIGHT"
    assert stand.go() == "filed" and recorded(stand) == [["Never:", "Use em dashes."], GOOD, "Short words."]
    assert dropped(stand) == [4]


@pytest.mark.parametrize(
    ("said", "kept"),
    [
        ("PREFERENCES RIGHT: 1", [1]),
        ("**PREFERENCES RIGHT:** 1", [1]),
        ("- PREFERENCES RIGHT: 1.", [1]),
        ("PREFERENCES RIGHT: 1, 7", [1]),
        ("PREFERENCES RIGHT: none", []),
        ("PREFERENCES RIGHT: all but 2", []),
        ("PREFERENCES RIGHT: 1 (2 says the opposite)", []),
        ("PREFERENCES RIGHT:", []),
        ("PREFERENCE 2 NOT KEPT", []),
        ("Preference 2 not kept", []),
        ("PREFERENCE 2: NOT KEPT", []),
        ("**PREFERENCE 2** NOT KEPT", []),
        ("PREFERENCE #2 NOT KEPT", []),
        ("PREFERENCES 1 AND 2 NOT KEPT", []),
        ("PREFERENCE 2 IS NOT KEPT", []),
        ("PREFERENCE  2 NOT KEPT", []),
        ("WRONG: preference 2 still says the opposite.", []),
        ("It is fine.", []),
    ],
)
def test_only_a_preference_the_checker_names_right_is_recorded(stand: Stand, said: str, kept: list[int]) -> None:
    """FALSIFIER: record each one that is not marked wrong. Whatever it says of them, the reply goes."""
    stand.does["worker"] = stand.does["fix"] = prefers(stand, GOOD, BAD)
    stand.does["checker"] = lambda: "WRONG: the words.\nVERDICT: WRONG"
    stand.does["confirm"] = lambda: f"{said}\nVERDICT: RIGHT"
    assert stand.go() == "filed" and stand.replies() == ["It is noted."]
    assert recorded(stand) == [GOOD][: len(kept)] and dropped(stand) == [n for n in (1, 2) if n not in kept]


def test_the_line_of_preferences_below_the_verdict_holds_nothing(stand: Stand) -> None:
    stand.does["worker"] = prefers(stand, GOOD, BAD)
    stand.does["checker"] = lambda: "VERDICT: RIGHT\nPREFERENCES RIGHT: 1"
    stand.does["verdict of checker"] = lambda: "VERDICT: RIGHT"
    assert stand.go() == "filed" and stand.replies() == ["It is noted."] and recorded(stand) == [GOOD]


def test_a_preference_put_right_by_the_fix_is_kept_as_the_confirm_names_it(stand: Stand) -> None:
    stand.does["worker"] = prefers(stand, GOOD, BAD)
    stand.does["checker"] = lambda: "WRONG: the words.\nPREFERENCES RIGHT: 1\nVERDICT: WRONG"
    stand.does["fix"] = prefers(stand, GOOD, ["Never:", *BAD])
    stand.does["confirm"] = lambda: "PREFERENCES RIGHT: 1, 2\nVERDICT: RIGHT"
    assert stand.go() == "filed" and recorded(stand) == [GOOD, ["Never:", *BAD]] and dropped(stand) == []


def test_only_the_last_checks_line_counts_since_the_list_can_change_between_them(stand: Stand) -> None:
    """The save refuses, the second fix takes the first one out, and the bad one is now number 1. FALSIFIER: read any
    earlier check's line."""

    def works(folder: dict[str, str], *quotes: Any) -> Callable[[], None]:
        said = [{"quote": q, "kind": "a_kind"} for q in quotes]
        return lambda: stand.back("new_document", "It is there.", {"path": stand.work()} | folder, preferences=said)

    stand.does["worker"] = stand.does["fix"] = works({}, GOOD, BAD)
    stand.does["checker"] = lambda: "WRONG: the words.\nPREFERENCES RIGHT: 1\nVERDICT: WRONG"
    stand.does["confirm"] = lambda: "PREFERENCES RIGHT: 1\nVERDICT: RIGHT"
    stand.does["fix refused"] = works({"folder_name": "Work"}, BAD)
    assert stand.go() == "filed" and stand.steps()[-1] == "confirm refused"
    assert recorded(stand) == [] and dropped(stand) == [1]


@pytest.mark.parametrize("odd", [[None], None, 7, "Always. " * 40, ["Always. " * 20] * 2, " "])
def test_one_that_cannot_be_kept_is_told_to_smd_and_stops_no_other(stand: Stand, odd: Any) -> None:
    stand.does["worker"] = prefers(stand, odd, GOOD)
    stand.does["checker"] = lambda: "PREFERENCES RIGHT: 1, 2\nVERDICT: RIGHT"
    assert stand.go() == "filed" and recorded(stand) == [GOOD] and dropped(stand) == [1]


@pytest.mark.parametrize("answer", [{"ok": True, "accepted": False}, {"ok": False, "error": "usage"}])
def test_one_the_seat_does_not_take_is_told_to_smd(
    stand: Stand, answer: dict[str, Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(stand.seat, "_op_handover_prefer", lambda **_: answer)
    stand.does["worker"] = prefers(stand, GOOD)
    stand.does["checker"] = lambda: "PREFERENCES RIGHT: 1\nVERDICT: RIGHT"
    assert stand.go() == "filed" and stand.replies() == ["It is noted."] and dropped(stand) == [1]
