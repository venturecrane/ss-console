"""A served request restated by code (documents/fill.py [[SERVED n]], prepared.py served.txt) is the request's
own words: never the page footer and page number where it runs over a page, never the set's "Dated:",
signature, verification or proof of service after the last one. Every value is invented; no model is called."""

from __future__ import annotations

from pathlib import Path

from packs.law_ca.documents import code_checks, fill, prepared
from packs.law_ca.tests.test_drafting_prepared import MatterCtx
from packs.law_ca.tests.test_propounded_set import _docx

#: A set of admissions whose footer (the title and "- n -") is on every page, request 2 running over page 1,
#: and the last request followed by the date, a signature and a proof of service.
RFA = [
    "PLAINTIFF'S REQUESTS FOR ADMISSION, SET ONE\nREQUEST FOR ADMISSION NO. 1:\nAdmit that you were driving.\n"
    "REQUEST FOR ADMISSION NO. 2:\nAdmit that you were\n\nPLAINTIFF'S REQUESTS FOR ADMISSION, SET ONE\n- 1 -",
    "on the phone.\nREQUEST FOR ADMISSION NO. 3:\nAdmit that you ran the light.\n\nDated: January 2, 2026   "
    "LAW OFFICES OF TESS MARLOW\nBy: ________ Attorney for Plaintiff\n\nPLAINTIFF'S REQUESTS FOR ADMISSION, "
    "SET ONE\n- 2 -",
    "PROOF OF SERVICE\nI served the foregoing on all parties.\n\nPLAINTIFF'S REQUESTS FOR ADMISSION, SET ONE\n- 3 -",
]
#: Unseen: another footer wording with "Page n of 3" over it, a running head, bare pleading line numbers,
#: and a set that ends in a VERIFICATION with no date first.
ROGS = [
    "Brenn v. Coastal Hauling | Case No. 24CV0101\n1\nSPECIAL INTERROGATORY NO. 7:\n2\nState each\n3\n"
    "address where the trailer was parked\nDefendant's Special Interrogatories to Plaintiff\nPage 1 of 3",
    "Brenn v. Coastal Hauling | Case No. 24CV0101\n1\nduring May.\n2\nSPECIAL INTERROGATORY NO. 8:\n"
    "Identify who loaded the trailer.\nDefendant's Special Interrogatories to Plaintiff\nPage 2 of 3",
    "Brenn v. Coastal Hauling | Case No. 24CV0101\nVERIFICATION\nI have read the foregoing.\n"
    "Defendant's Special Interrogatories to Plaintiff\nPage 3 of 3",
]


def _both(tmp: Path, file: str, pages: list[str]) -> tuple[dict[str, str], str]:
    """What a filled [[SERVED n]] shows (citing every page) and what served.txt says, for one served set."""
    ctx = MatterCtx(matter={file: pages}, runs={}, tmp=tmp)
    built = prepared.build(ctx)
    served = ctx.text(next(r for r in built["refs"] if r["name"] == prepared.SERVED))
    filled = fill.served_requests(ctx, built, {"file": file, "pages": list(range(1, len(pages) + 1))})
    return filled, served


def test_a_request_over_a_page_and_the_last_request_carry_only_their_own_words(tmp_path: Path) -> None:
    filled, served = _both(tmp_path, "Served RFA.pdf", RFA)
    assert filled == {
        "1": "Admit that you were driving.",
        "2": "Admit that you were on the phone.",
        "3": "Admit that you ran the light.",
    }
    for n, words in filled.items():  # served.txt shows the same words the mark is filled with
        assert f"REQUEST FOR ADMISSION NO. {n}: {words}\n" in served
    assert "Served RFA.pdf | page 1 | REQUEST FOR ADMISSION NO. 2:" in served  # named where its label is


def test_another_footer_line_numbers_and_a_verification_close(tmp_path: Path) -> None:
    filled, served = _both(tmp_path, "Special Rogs.pdf", ROGS)
    assert filled == {
        "7": "State each address where the trailer was parked during May.",
        "8": "Identify who loaded the trailer.",
    }
    assert "Special Rogs.pdf | page 2 | SPECIAL INTERROGATORY NO. 8: Identify who loaded the trailer.\n" in served


def test_a_mark_written_in_any_case_or_spacing_is_held_as_markup() -> None:
    for mark in ("[[SERVED 4]]", "[[ SERVED 4 ]]", "[[served 4]]", "[[ Copy Prior.docx | 2 ]]"):
        assert fill.MARK.search(mark), mark
        assert code_checks.markup_in(_docx(["RESPONSE TO REQUEST NO. 4:", mark])), mark
    assert not code_checks.markup_in(_docx(["Responding party served [4] documents."]))
