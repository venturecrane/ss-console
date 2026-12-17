"""An amount however it is printed, an unreadable one named in the notes, and a review-notes lead that claims only
what the bar records. Every name, file, code, date and amount here is invented; none is the
spelling, code or amount the fixes were built from."""

from __future__ import annotations

from typing import Any

import pytest

from packs.law_ca.chronology import paper, reading, values, whose
from packs.law_ca.tests import chron_support as s


@pytest.mark.parametrize(
    ("given", "cents"),
    [("$1,200", 120_000), ("75", 7_500), ("$1,200.50", 120_050), (" 64.5 ", 6_450), (385, 38_500), (12.25, 1_225)],
)
def test_an_amount_with_or_without_cents_and_a_json_number_of_dollars_are_read(given: Any, cents: int) -> None:
    assert values.cents_of(given) == cents


@pytest.mark.parametrize("given", [True, -40, 12.345, float("nan"), "$40 and $60", "see total", None])
def test_anything_not_one_amount_is_refused(given: Any) -> None:
    assert values.cents_of(given) is None


PLANNED = [{"file": "Mesa_Ortho_Bills.pdf", "page": n} for n in range(1, 5)]


def _line(amount: Any, page: int = 1) -> dict[str, Any]:
    return {"date": "2025-07-09", "code": "97140", "description": "Manual therapy", "amount": amount,
            "file": "Mesa_Ortho_Bills.pdf", "page": page}  # fmt: skip


def test_a_json_number_is_dollars_and_an_unreadable_amount_is_kept_apart_for_the_notes() -> None:
    got = reading.parse(0, {"pages": [], "billing": [_line(140, 1), _line("see total", 2)]}, PLANNED)
    assert [b["amount_cents"] for b in got["billing"]] == [14_000]
    assert got["unread_billing"] == [{"file": "Mesa_Ortho_Bills.pdf", "page": 2, "unread": "see total"}]
    verdicts = {f"Mesa_Ortho_Bills.pdf#{n}": {"verdict": whose.CLIENT} for n in (1, 2)}
    kept = whose.keep([got], verdicts)
    assert len(kept["billing"]) == 1 and len(kept["unread_billing"]) == 1
    notes = s.text_of(paper.review_notes(s.load_words(), {"unread_billing": [
        {"file": "Mesa_Ortho_Bills.pdf", "page": 2, "written": "see total"}]}))  # fmt: skip
    assert "Mesa_Ortho_Bills.pdf p. 2" in notes and "see total" in notes


def test_a_bar_of_one_reading_claims_no_second_reader_and_names_how_many_visits_were_read() -> None:
    reading_1 = {"visits": 14, "partial": 0, "pages": 90, "rows": 410, "missing": 2, "sentences": 300, "wrong": 1}
    bar = {"basis": "rate", "met": True, "readings": [reading_1], "visits_all": 61,
           "judged": {**reading_1, "missing_rate": 0.0049, "wrong_rate": 0.0033}}  # fmt: skip
    lines = " ".join(paper.bar_lines(s.load_words(), bar))
    assert "two" not in lines.lower() and "every visit" not in lines.lower() and "every entry" not in lines.lower()
    assert "Readings made: 1" in lines and "Visits read: 14 of the chronology's 61" in lines
    whole = " ".join(paper.bar_lines(s.load_words(), {**bar, "basis": "whole"}))
    assert "every visit" not in whole.lower()


def test_a_page_with_no_picture_says_why_and_whether_its_text_was_checked() -> None:
    unshown = [
        {"file": "Cactus_Imaging.pdf", "page": 4, "reason": "unrenderable", "text_checked": True},
        {"file": "Cactus_Imaging.pdf", "page": 9, "reason": "other", "text_checked": False},
        {"file": "Cactus_Imaging.pdf", "page": 11},
    ]
    notes = s.text_of(paper.review_notes(s.load_words(), {"unshown": unshown}))
    assert (
        "Cactus_Imaging.pdf p. 4 could not be opened as a picture (the page could not be rendered); its text was checked, but its visit date and amounts were not confirmed."
        in notes
    )
    assert (
        "Cactus_Imaging.pdf p. 9 could not be opened as a picture (the page could not be made into a picture); it was not read."
        in notes
    )
    assert "Cactus_Imaging.pdf p. 11 could not be opened as a picture, so its entries were not checked" in notes
