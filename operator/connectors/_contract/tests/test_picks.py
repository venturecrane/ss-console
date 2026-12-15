"""Each item's one outcome, settled by code from independent reads (records_contract.picks).

One test row for every risk the design names for the finding (section 9) and every rule the critique added.
Each row fails when its rule is taken out. Every name, number and file here is made up.
"""

from __future__ import annotations

from typing import Any

import pytest

from records_contract import pages as pages_mod
from records_contract import picks
from records_contract.internal import Marks
from records_contract.limits import MAX_EXTRACT_PAGES, MAX_FILE_BYTES, MAX_FILES

MIB = 1024 * 1024


def row(fid: str, name: str, folder: str = "", *, size: int = MIB, pages: int = 10, sha: str = "") -> dict[str, Any]:
    ext = name.rsplit(".", 1)[-1].lower() if "." in name else ""
    return {"id": fid, "name": name, "folder": folder, "type": ext, "size": size, "sha256": sha or f"sha-{fid}",
            "page_count": pages}  # fmt: skip


def settle(
    request: str, asked: list[str], index: list[dict[str, Any]], *reads: list[list[str]], **kw: Any
) -> dict[str, Any]:
    items = [{"n": n, "asked": a} for n, a in enumerate(asked, start=1)]
    runs = [{n: files for n, files in enumerate(read, start=1)} for read in reads]
    return picks.settle(request, items, index, runs, **kw)


def one(request: str, asked: str, index: list[dict[str, Any]], *reads: list[str], **kw: Any) -> dict[str, Any]:
    return settle(request, [asked], index, *([r] for r in reads), **kw)["items"][0]


def ids(rows: list[dict[str, Any]]) -> list[str]:
    return [r["id"] for r in rows]


# -- naming ------------------------------------------------------------------------------------------------


def test_a_loose_name_both_reads_pick_is_sent_whole() -> None:
    index = [row("a", "Jordan Vale Declaration with exhibits.pdf"), row("b", "Police Report.pdf")]
    got = one("Please send the Vale declaration.", "the Vale declaration", index, ["a"], ["a"])
    assert got["outcome"] == "attached" and ids(got["files"]) == ["a"] and got["files"][0]["pages"] == ""


def test_two_exact_name_files_with_different_bytes_are_ambiguous() -> None:
    """Critique 4. FALSIFIER: drop the two-whole-names rule in ``decide`` and one of them is sent."""
    index = [row("a", "Police Report.pdf", "Investigation"), row("b", "Police Report.pdf", "Old")]
    got = one("Send the police report", "the police report", index, ["a"], ["a"])
    assert got["outcome"] == "ambiguous" and ids(got["candidates"]) == ["a", "b"]


def test_an_exact_name_file_goes_whole_and_others_carrying_its_words_are_said_unattached() -> None:
    """Critique 4: the whole-name file goes even when the reads chose another; the rest are named, unattached."""
    index = [row("a", "Police Report.pdf"), row("b", "Police Report supplemental.pdf"), row("c", "Intake.pdf")]
    got = one("Send the police report", "the police report", index, ["b"], ["b"])
    assert got["outcome"] == "attached" and ids(got["files"]) == ["a"]
    assert ids(got["also"]) == ["b"]


def test_the_same_bytes_under_two_names_are_one_document() -> None:
    """FALSIFIER: take ``_one_per_bytes`` out of ``_from_reads`` and the item is ambiguous between copies."""
    index = [row("a", "Scene photos log.pdf", sha="same"), row("b", "Scene photos log (2).pdf", sha="same")]
    got = one("send the photo log", "the photo log", index, ["a", "b"], ["b", "a"])
    assert got["outcome"] == "attached" and ids(got["files"]) == ["a"]


def test_seven_files_for_a_singular_item_are_too_many() -> None:
    index = [row(f"f{n}", f"Billing statement {n}.pdf") for n in range(7)]
    every = [r["id"] for r in index]
    got = one("send the billing statement", "the billing statement", index, every, every)
    assert got["outcome"] == "too_many" and got["count"] == 7


def test_three_files_for_a_singular_item_are_ambiguous() -> None:
    index = [row(f"f{n}", f"Billing statement {n}.pdf") for n in range(3)]
    every = [r["id"] for r in index]
    got = one("send the billing statement", "the billing statement", index, every, every)
    assert got["outcome"] == "ambiguous" and len(got["candidates"]) == 3


def test_nothing_named_and_nothing_related_is_not_found() -> None:
    index = [row("a", "Police Report.pdf"), row("b", "Intake.pdf")]
    assert one("send the dashcam video", "the dashcam video", index, [], [])["outcome"] == "not_found"


def test_nothing_named_but_a_related_file_listed_is_unclear_never_not_found() -> None:
    """Critique 7. FALSIFIER: answer ``not_found`` without asking ``relates`` and this row fails."""
    index = [row("a", "Vale Statement.pdf", "Witnesses"), row("b", "Intake.pdf")]
    got = one("send the Vale interview", "the Vale interview", index, [], [])
    assert got["outcome"] == "unclear" and ids(got["related"]) == ["a"]


def test_an_internal_paper_that_relates_never_makes_an_item_unclear() -> None:
    index = [row("a", "Attorney Notes re Vale.pdf")]
    assert one("send the Vale interview", "the Vale interview", index, [], [])["outcome"] == "not_found"


def test_reads_that_still_disagree_after_the_third_are_ambiguous_among_all_they_named() -> None:
    index = [row("a", "MRI Lumbar.pdf"), row("b", "MRI Cervical.pdf"), row("c", "MRI Knee.pdf")]
    got = one("send the MRI", "the MRI", index, ["a"], ["b"], ["c"])
    assert got["outcome"] == "ambiguous" and got["agree"] == "none" and ids(got["candidates"]) == ["a", "b", "c"]


def test_a_third_read_settles_two_of_three() -> None:
    index = [row("a", "MRI Lumbar.pdf"), row("b", "MRI Cervical.pdf")]
    got = one("send the lumbar MRI", "the lumbar MRI", index, ["a"], ["b"], ["a"])
    assert got["outcome"] == "attached" and got["agree"] == "third" and ids(got["files"]) == ["a"]


def test_twelve_matches_for_a_plural_item_are_over_the_limit() -> None:
    index = [row(f"f{n:02}", f"Example Clinic records {n}.pdf") for n in range(12)]
    every = [r["id"] for r in index]
    out = settle("send all Example Clinic records", ["all Example Clinic records"], index, [every], [every])
    (item,) = out["items"]
    assert item["outcome"] == "over_limit" and item["over"] == "count" and out["attach"] == []
    assert len(item["files"]) == 12 > MAX_FILES


# -- plurals (critique 8) ----------------------------------------------------------------------------------


def test_a_plural_item_sends_every_file_that_carries_every_asked_word() -> None:
    """FALSIFIER: drop the plural branch in ``_from_reads`` and the two are ambiguous."""
    index = [row("a", "Example Clinic records 2024.pdf"), row("b", "Example Clinic records 2025.pdf")]
    got = one("send the Example Clinic records", "the Example Clinic records", index, ["a", "b"], ["a", "b"])
    assert got["outcome"] == "attached" and ids(got["files"]) == ["a", "b"]


def test_a_plural_item_whose_picks_do_not_all_carry_its_words_lists_them_instead() -> None:
    index = [row("a", "Example Clinic records 2024.pdf"), row("b", "Lab results.pdf")]
    got = one("send the Example Clinic records", "the Example Clinic records", index, ["a", "b"], ["a", "b"])
    assert got["outcome"] == "ambiguous"


@pytest.mark.parametrize(
    ("asked", "is_plural"),
    [("the Example Clinic records", True), ("all bills from Example Hospital", True), ("both declarations", True),
     ("the reports from Dr. Jones", True), ("the report from Dr. Jones", False), ("the Williams declaration", False),
     ("the police report", False), ("the bills", True),
     # Bug review 3: singular words ending in s, and "all" that is not at the head's front.
     ("the MRI analysis", False), ("the discharge diagnosis", False), ("the prognosis", False),
     ("the claim status", False), ("the policy limits", False), ("the letter summarizing all treatment", False),
     ("the summary of every visit", False), ("all police reports", True), ("every invoice", True)],
)  # fmt: skip
def test_plural_reads_the_head_noun_and_all_every_each_both(asked: str, is_plural: bool) -> None:
    """FALSIFIER: read "all" anywhere, or any word ending in s, and the review-3 rows fail."""
    assert picks.plural(asked) is is_plural


def test_a_singular_word_ending_in_s_with_two_files_is_ambiguous_never_both_sent() -> None:
    index = [row("a", "MRI analysis 2024.pdf"), row("b", "MRI analysis 2025.pdf")]
    got = one("send the MRI analysis", "the MRI analysis", index, ["a", "b"], ["a", "b"])
    assert got["outcome"] == "ambiguous"


def test_a_plural_ask_never_takes_the_whole_name_shortcut() -> None:
    """Bug review 4. FALSIFIER: let a plural item take the whole-name branch and only one report goes."""
    index = [row("a", "Police Report.pdf"), row("b", "Police Report supplemental.pdf")]
    got = one("send all police reports", "all police reports", index, ["a", "b"], ["a", "b"])
    assert got["outcome"] == "attached" and ids(got["files"]) == ["a", "b"]


def test_reads_that_disagree_over_byte_identical_copies_are_unclear_never_more_than_one() -> None:
    """Bug review 5. FALSIFIER: answer ambiguous with one candidate and this fails."""
    index = [row("a", "Scene log.pdf", sha="same"), row("b", "Scene log copy.pdf", sha="same")]
    got = one("send the incident log", "the incident log", index, ["a"], [], ["b"])
    assert got["outcome"] == "unclear" and ids(got["related"]) == ["a"]


# -- internal papers --------------------------------------------------------------------------------------


def test_the_mri_report_never_pulls_the_attorney_notes() -> None:
    index = [row("a", "Attorney Notes re MRI.pdf"), row("b", "Intake.pdf")]
    got = one("send the MRI report", "the MRI report", index, ["a"], ["a"])
    assert got["outcome"] == "internal" and got["files"] == []


def test_the_attorney_notes_named_in_the_request_may_go() -> None:
    index = [row("a", "Attorney Notes re MRI.pdf")]
    got = one("send the attorney notes re the MRI", "the attorney notes re the MRI", index, ["a"], ["a"])
    assert got["outcome"] == "attached" and ids(got["files"]) == ["a"]


def test_a_file_in_a_firm_internal_folder_is_refused_unless_named() -> None:
    marks = Marks(folders=("Case Strategy",))
    index = [row("a", "Vale timeline.pdf", "Case Strategy")]
    got = one("send the Vale timeline", "the Vale timeline", index, ["a"], ["a"], marks=marks)
    assert got["outcome"] == "internal"


def test_an_internal_whole_name_never_goes_and_the_reads_decide() -> None:
    index = [row("a", "Draft demand.pdf"), row("b", "Demand letter.pdf")]
    got = one("send the demand", "the demand", index, ["b"], ["b"])
    assert ids(got["files"]) == ["b"]


# -- size, type and pages ---------------------------------------------------------------------------------


def test_a_40_mib_pdf_is_too_large_with_its_page_count() -> None:
    index = [row("a", "Hospital chart.pdf", size=40 * MIB, pages=812)]
    got = one("send the hospital chart", "the hospital chart", index, ["a"], ["a"])
    assert got["outcome"] == "not_attached" and got["refused"][0]["why"] == "too_large"
    assert got["refused"][0]["page_count"] == 812 and 40 * MIB > MAX_FILE_BYTES


def test_four_20_mib_files_are_over_the_size_limit_together() -> None:
    index = [row(f"f{n}", f"Example Imaging films {n}.pdf", size=20 * MIB) for n in range(4)]
    every = [r["id"] for r in index]
    out = settle("send all Example Imaging films", ["all Example Imaging films"], index, [every], [every])
    assert out["items"][0]["outcome"] == "over_limit" and out["items"][0]["over"] == "size"


def test_a_word_file_is_not_attached() -> None:
    index = [row("a", "Retainer agreement.docx")]
    got = one("send the retainer agreement", "the retainer agreement", index, ["a"], ["a"])
    assert got["outcome"] == "not_attached" and got["refused"][0]["why"] == "not_pdf"


def test_an_outlook_email_goes_for_the_seat_to_render() -> None:
    index = [row("a", "Adjuster email.msg")]
    assert one("send the adjuster email", "the adjuster email", index, ["a"], ["a"])["outcome"] == "attached"


def test_pages_the_request_states_are_cut_from_the_one_file() -> None:
    """Critique 2. FALSIFIER: ignore ``pages.stated`` in ``_send`` and the whole file goes."""
    index = [row("a", "Discovery Responses.pdf", pages=40)]
    got = one("send pages 3-11 of the discovery responses", "pages 3-11 of the discovery responses", index,
              ["a"], ["a"])  # fmt: skip
    assert got["outcome"] == "attached" and got["files"][0]["pages"] == "3-11"


def test_pages_3_to_5_of_a_4_page_file_are_refused() -> None:
    index = [row("a", "Discovery Responses.pdf", pages=4)]
    asked = "pages 3-5 of the discovery responses"
    got = one(f"send {asked}", asked, index, ["a"], ["a"])
    assert got["outcome"] == "not_attached" and got["refused"][0]["why"] == "pages_outside"


def test_a_cut_past_the_page_limit_is_refused() -> None:
    index = [row("a", "Deposition transcript.pdf", pages=400)]
    asked = f"pages 1-{MAX_EXTRACT_PAGES + 1} of the deposition transcript"
    got = one(f"send {asked}", asked, index, ["a"], ["a"])
    assert got["refused"][0]["why"] == "cut_too_long"


def test_no_page_range_a_read_writes_is_ever_used() -> None:
    """Critique 2: a visit inside a combined scan goes as the whole file; a run's pages are not read."""
    index = [row("a", "Example Hospital records.pdf", pages=400, size=20 * MIB)]
    items = [{"n": 1, "asked": "the ER visit of 3/2 from the Example Hospital records"}]
    raw = {"items": [{"n": 1, "files": ["a"], "pages": "12-14"}]}
    run = picks.parse_picks(raw, items, index)
    got = picks.settle("send the ER visit of 3/2 from the Example Hospital records", items, index, [run, run])
    assert got["items"][0]["files"][0]["pages"] == ""


@pytest.mark.parametrize(
    ("asked", "pages"),
    [("pages 3-11 of X", "3-11"), ("page 4 of X", "4"), ("pp. 2 to 5 of X", "2-5"),
     ("the 17-page declaration", ""), ("pages 3-5 and page 9 of X", "3-5,9"), ("the X", ""),
     # Bug review 1: the whole page phrase is read.
     ("pages 3-11 and 15 of X", "3-11,15"), ("pages 3, 5 and 9 of X", "3,5,9"), ("pp. 3-5, 9-10 of X", "3-5,9-10"),
     ("pages 12 through the end of X", "12-end"), ("pages 3-5 and the X-rays", "3-5"), ("all pages of X", ""),
     # Bug review 2: a bare "p." is a name's, never a page word.
     ("Exhibit P.3 to the Vale deposition", ""), ("p.7 of X", "")],
)  # fmt: skip
def test_stated_pages_reads_the_whole_page_phrase(asked: str, pages: str) -> None:
    assert pages_mod.stated(asked) == pages


@pytest.mark.parametrize(
    ("asked", "pages"),
    [("pp 3-4 of the Police Report", "3-4"), ("pp. 3-4 of X", "3-4"), ("p. 3-11 of X", "3-11"),
     ("p 3-11 of X", "3-11"), ("pg 4 of X", "4"), ("pg. 4 of X", "4"), ("pgs 3-11 of X", "3-11"),
     ("pgs. 3-11 of X", "3-11"), ("page 4 of X", "4"), ("pages 3-11 of X", "3-11"), ("PP 3-4 of X", "3-4"),
     # A matter number is never a page range; a name's initial is never a page word.
     ("the police report on 24-0417", ""), ("the police report for matter 23-1111", ""),
     ("the letter from Dr. P Smith", ""), ("the 3-11-2024 visit notes", ""), ("the 2019-2020 tax returns", "")],
)  # fmt: skip
def test_every_page_abbreviation_is_read(asked: str, pages: str) -> None:
    """Review of #4493, fault 2: "pp 3-4" (no period), "pgs 3-11" and "p. 3-11" read as no pages, so the whole
    file went. FALSIFIER: read only "page", "pages" and "pp."."""
    assert pages_mod.stated(asked) == pages


@pytest.mark.parametrize("asked", ["12 through the end of X", "the Police Report 3-4", "X 2 to 5"])
def test_a_digit_range_not_read_as_pages_asks_which_pages(asked: str) -> None:
    """Review of #4493, fault 2: a range beside the item's words that is not read as pages answers "tell me
    which pages", never the whole file. FALSIFIER: ignore a range with no page word."""
    assert pages_mod.stated(asked) is None


@pytest.mark.parametrize("asked", ["page twelve of X", "the cover page of X", "pages 3 to the X", "pages 3-"])
def test_a_page_word_not_read_whole_is_none(asked: str) -> None:
    assert pages_mod.stated(asked) is None


def test_every_page_of_a_listed_phrase_is_cut_never_only_the_first() -> None:
    """Bug review 1. FALSIFIER: read only the first number after the page word and "15" is lost."""
    index = [row("a", "Discovery Responses.pdf", pages=40)]
    asked = "pages 3-11 and 15 of the discovery responses"
    got = one(f"send {asked}", asked, index, ["a"], ["a"])
    assert got["files"][0]["pages"] == "3-11,15" and got["files"][0]["page_count"] == 10


def test_through_the_end_cuts_to_the_files_last_page() -> None:
    index = [row("a", "Discovery Responses.pdf", pages=40)]
    asked = "pages 12 through the end of the discovery responses"
    got = one(f"send {asked}", asked, index, ["a"], ["a"])
    assert got["files"][0]["pages"] == "12-40"


def test_page_words_not_read_whole_send_nothing_and_ask_which_pages() -> None:
    """Bug review 1. FALSIFIER: treat unreadable page words as none and the whole file goes."""
    index = [row("a", "Discovery Responses.pdf", pages=40)]
    asked = "page twelve of the discovery responses"
    got = one(f"send {asked}", asked, index, ["a"], ["a"])
    assert got["outcome"] == "not_attached" and got["refused"][0]["why"] == "pages_unclear"


def test_a_file_named_whole_goes_whole_whatever_page_like_words_its_name_has() -> None:
    """Bug review 2. FALSIFIER: cut the whole-name file by stated pages and page 3 alone goes."""
    index = [row("a", "Exhibit P.3 to the Vale deposition.pdf", pages=30)]
    asked = "Exhibit P.3 to the Vale deposition"
    got = one(f"send {asked}", asked, index, ["a"], ["a"])
    assert got["outcome"] == "attached" and got["files"][0]["pages"] == ""


def test_a_whole_name_branch_never_cuts_even_when_pages_are_read() -> None:
    """Bug review 2, the branch itself: a page phrase inside a file's whole name is the name's."""
    index = [row("a", "Responses pp. 2-3.pdf", pages=30)]
    asked = "the Responses pp. 2-3"
    got = one(f"send {asked}", asked, index, ["a"], ["a"])
    assert got["files"][0]["pages"] == "" and got["files"][0]["page_count"] == 30


def test_a_cut_says_the_pages_cut_and_keeps_the_files_own_count_apart() -> None:
    """Bug review 7. FALSIFIER: carry the source page count onto the cut and this reads 40."""
    index = [row("a", "Discovery Responses.pdf", pages=40)]
    asked = "pages 3-11 of the discovery responses"
    (f,) = one(f"send {asked}", asked, index, ["a"], ["a"])["files"]
    assert (f["page_count"], f["source_pages"]) == (9, 40)


# -- the request as a whole -------------------------------------------------------------------------------


def test_a_file_two_items_name_is_attached_once() -> None:
    index = [row("a", "Police Report.pdf")]
    out = settle("send the police report and the police report pdf", ["the police report", "the police report pdf"],
                 index, [["a"], ["a"]], [["a"], ["a"]])  # fmt: skip
    assert ids(out["attach"]) == ["a"] and [i["outcome"] for i in out["items"]] == ["attached", "attached"]


def test_every_item_gets_exactly_one_outcome() -> None:
    index = [row("a", "Police Report.pdf"), row("b", "Intake.pdf")]
    out = settle("send the police report and the dashcam video", ["the police report", "the dashcam video"], index,
                 [["a"], []], [["a"], []])  # fmt: skip
    assert [(i["n"], i["outcome"]) for i in out["items"]] == [(1, "attached"), (2, "not_found")]


def test_an_item_not_in_the_requests_own_words_is_never_settled() -> None:
    with pytest.raises(picks.Unusable):
        settle("send the police report", ["the crash report"], [row("a", "Police Report.pdf")], [["a"]], [["a"]])


# -- what a run left (critique 6) -------------------------------------------------------------------------


def test_the_split_is_held_to_the_requests_own_words() -> None:
    request = "Hi, please send the police report and the Example Clinic records for matter 24-0417."
    got = picks.check_items({"items": [{"asked": "the police report"}, {"asked": "the  Example Clinic records"},
                                       {"asked": "The police report"}]}, request)  # fmt: skip
    assert got == [{"n": 1, "asked": "the police report"}, {"n": 2, "asked": "the Example Clinic records"}]
    with pytest.raises(picks.Unusable):
        picks.check_items({"items": [{"asked": "the crash report"}]}, request)
    with pytest.raises(picks.Unusable):
        picks.check_items({"items": [{"asked": "the"}]}, request)
    assert picks.check_items({"items": []}, request) == []


def test_a_split_past_the_item_limit_is_unusable() -> None:
    request = " ".join(f"item{n} papers" for n in range(25))
    with pytest.raises(picks.Unusable):
        picks.check_items({"items": [{"asked": f"item{n} papers"} for n in range(25)]}, request)


@pytest.mark.parametrize(
    "raw",
    [None, {"items": "x"}, {"items": [{"n": 1, "files": ["a"]}]}, {"items": [{"n": 1, "files": ["zz"]}, {"n": 2, "files": []}]},
     {"items": [{"n": 1, "files": []}, {"n": 1, "files": []}, {"n": 2, "files": []}]},
     {"items": [{"n": 1, "files": []}, {"n": 2, "files": "a"}]}, {"items": [{"n": "1", "files": []}, {"n": 2, "files": []}]}],
    ids=["none", "not_list", "item_missing", "unlisted_file", "item_twice", "files_not_list", "n_not_int"],
)  # fmt: skip
def test_a_find_run_without_exactly_one_entry_per_item_or_with_an_unlisted_file_is_unusable(raw: Any) -> None:
    items = [{"n": 1, "asked": "x"}, {"n": 2, "asked": "y"}]
    with pytest.raises(picks.Unusable):
        picks.parse_picks(raw, items, [row("a", "A.pdf")])


def test_only_the_items_two_reads_differ_on_go_to_a_third() -> None:
    assert picks.disagreed({1: ["a"], 2: ["b", "c"]}, {1: ["a"], 2: ["c"]}) == [2]
    assert picks.disagreed({1: ["a", "b"]}, {1: ["b", "a"]}) == []


def test_hashes_and_page_counts_are_read_only_for_files_an_item_could_be() -> None:
    """Critique 9: the listing carries no hash; code asks for the facts of picked and candidate files only."""
    index = [row("a", "Police Report.pdf"), row("b", "Police Report supplemental.pdf"), row("c", "Intake.pdf"),
             row("d", "Lab results.pdf")]  # fmt: skip
    items = [{"n": 1, "asked": "the police report"}, {"n": 2, "asked": "the labs"}]
    need = picks.facts_needed(items, [{1: [], 2: ["d"]}, {1: [], 2: []}], index)
    assert need == ["d", "a", "b"]
