"""What code reads of the agents' words, lists of the work and adds up in it: the verdict, the name a file is saved
under, what changed, the totals, and the line of an act that waits. Every value is invented."""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest

from eight import coordinator
from eight.plumbing import Row
from eight.reply import with_acts
from eight.tests.plumbing.fake_seat import ROW, Killed
from eight.tests.stand import Stand, stand
from eight.tests.test_strip import word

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


@pytest.mark.parametrize(
    ("said", "bad"),
    [
        ("VERDICT: RIGHT", False),
        ("VERDICT: RIGHT - no findings", False),
        ("Good.\n**VERDICT: RIGHT.**\nNOTE: the second page prints well.", False),
        ("Nothing here is WRONG.\nVERDICT: RIGHT", False),
        ("VERDICT: RIGHT\nWRONG: the date on page 2.", True),
        ("- **WRONG** no.\nWRONG: the date.\nVERDICT: RIGHT", True),
        ("VERDICT: WRONG", True),
        ("VERDICT: RIGHT\nOn a second look:\nVERDICT: WRONG", True),
        ("VERDICT: RIGHTLY WRONG", True),
        ("It is all in order.", True),
    ],
)
def test_the_last_verdict_counts_unless_a_line_says_wrong(said: str, bad: bool) -> None:
    assert coordinator.wrong(said) is bad


def test_a_verdict_with_words_after_it_costs_no_second_round(stand: Stand) -> None:
    stand.makes()
    stand.does["checker"] = lambda: "VERDICT: RIGHT - no findings\nNOTE: it reads well."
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
    stand.does["confirm"] = lambda: seen.append(listed(stand)) or "WRONG: a ground is gone.\nVERDICT: WRONG"
    assert stand.smds() == "still_wrong" and not stand.seat.files()
    assert "beside the copy the Checker read:" in seen[0] and f"LEFT OUT, body 2: {BODY}" in seen[0]
    assert f"NOW: {CAPTION}" in seen[0] and LAST not in seen[0]
    assert "What changed, listed by code" in stand.given("confirm")
    assert "What changed, listed by code" not in stand.given("checker")  # a first draft: there is nothing beside it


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
    assert stand.go() == "filed" and "beside the client's own copy:\nADDED, body 3: A new ground." in listed(stand)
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
    assert "beside what the ready-made run made:" in listed(stand) and listed(stand).count("LEFT OUT") == 3


# -- the totals --------------------------------------------------------------------------------------------------------


def total(said: str, *parts: str, where: str = "") -> dict[str, Any]:
    return {"where": where, "total": said, "parts": [*parts]}


def specials(stand: Stand, *totals: dict[str, Any], says: str = "Total $1,500.00") -> Callable[[], None]:
    at = str(stand.rec.work / "Work.docx")
    return hands_back(stand, "Heron Clinic $1,000.00", "Wren Imaging $500.00", says,
                      totals=[{**t, "where": t["where"] or at} for t in totals])  # fmt: skip


def test_a_table_one_bill_short_goes_back_once_and_is_then_smds(stand: Stand) -> None:
    short = total("$1,500.00", "$1,000.00")
    stand.does["worker"] = stand.does["fix refused"] = specials(stand, short)
    assert stand.smds() == "not_ready_to_save" and not stand.seat.files()
    assert stand.steps() == ["lead", "worker", "checker", "fix refused", "confirm refused"]
    assert "the total $1,500.00 in Work.docx: its parts come to $1,000.00." in stand.given("fix refused")


def test_a_total_put_right_is_saved(stand: Stand) -> None:
    stand.does["worker"] = specials(stand, total("$1,500.00", "$1,000.00"))
    stand.does["fix refused"] = specials(stand, total("$1,500.00", "$1,000.00", "$500.00"))
    assert stand.go() == "filed" and stand.sent() == ["send_file"]


@pytest.mark.parametrize("where", ["reply", "the reply"])
def test_a_total_said_again_with_another_figure_is_wrong(stand: Stand, where: str) -> None:
    right = total("$1,500.00", "$1,000.00", "$500.00")
    stand.does["worker"] = lambda: (
        specials(stand, right)(),
        stand.back("new_document", "The bills come to $1,450.00.", {"path": str(stand.rec.work / "Work.docx"),
                   "folder_name": "Work"}, totals=[{**right, "where": where}]),
    )  # fmt: skip
    stand.does["fix refused"] = specials(stand, right)
    assert stand.go() == "filed" and "it is not printed there" in stand.given("fix refused")


def test_a_subtotal_of_subtotals_with_an_amount_taken_off_is_saved(stand: Stand) -> None:
    lines = (
        "Clinic $1,000.00",
        "Imaging $500.00",
        "Medical $1,500.00",
        "Wages $700",
        "Paid ($200.00)",
        "All $2,000.00",
    )
    at = str(stand.rec.work / "Work.docx")
    stand.does["worker"] = hands_back(stand, *lines, totals=[
        total("$1,500.00", "$1,000.00", "$500.00", where=at),
        total("$2,000.00", "$1,500.00", "$700", "-$200.00", where=at),
    ])  # fmt: skip
    assert stand.go() == "filed" and "fix refused" not in stand.steps()


@pytest.mark.parametrize("bad", ["$1,500.00", {"where": "Nowhere.docx", "total": "$2.00", "parts": ["$2.00"]},
                                 {"where": "reply", "total": "about two", "parts": []}])  # fmt: skip
def test_an_entry_that_cannot_be_added_up_goes_back(stand: Stand, bad: Any) -> None:
    stand.does["worker"] = lambda: stand.back("answer", "It is $2.00.", totals=[bad])
    stand.does["fix refused"] = lambda: stand.back(
        "answer", "It is $2.00.", totals=[total("$2.00", "$2.00", where="reply")]
    )
    assert stand.go() == "filed" and "WRONG: not saved: the total" in stand.given("fix refused")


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
