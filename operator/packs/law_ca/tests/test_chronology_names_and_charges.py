"""A printed name in any order, a charge listed once, an amount however it is printed, and a review-notes lead
that claims only what the bar records. Every name, file, code, date and amount here is invented; none is the
spelling, code or amount the fixes were built from."""

from __future__ import annotations

from datetime import date
from typing import Any

import pytest

from packs.law_ca.chronology import paper, person, reading, values, whose
from packs.law_ca.tests import chron_support as s

CLIENT = [person.name_of("Maria Garcia-Lopez")]
TODAY = date(2026, 6, 1)


@pytest.mark.parametrize(
    "printed",
    [
        "GARCIA-LOPEZ MARIA E III",
        "Garcia Lopez, Maria",
        "MARIA GARCIA LOPEZ (F) 4521",
        "Ms. Maria Garcia-Lopez Sr",
        "GARCIA-LOPEZ, MARIA ELENA  ACCT 88-1290",
    ],
)
def test_the_clients_name_in_any_order_with_titles_suffixes_initials_and_numbers_is_hers(printed: str) -> None:
    assert person.name_match(printed, CLIENT) == "full"
    # With no birth date printed, the page is hers on her name alone: never left out as "too partial".
    assert whose.verdict({"patient": printed, "birth_date": None}, CLIENT, None, TODAY) == whose.CLIENT


@pytest.mark.parametrize(
    "printed",
    ["ROSA GARCIA", "JUAN GARCIA-LOPEZ", "Maria Garcia", "Maria Garcia-Lopez-Reyes", "GARCIA-LOPEZ, ROSA M"],
)
def test_someone_sharing_her_surname_is_never_hers_by_name(printed: str) -> None:
    assert person.name_match(printed, CLIENT) == "surname"


def test_two_people_in_one_name_field_are_never_hers() -> None:
    assert person.name_match("Maria Garcia-Lopez and Juan Garcia-Lopez", CLIENT) == "several"


def test_a_client_record_with_a_suffix_keeps_its_surname() -> None:
    assert person.name_of("Tomas Okafor Jr.") == person.Name("tomas", ("okafor",))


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


def _bill(file: str, page: int, cents: int, **more: Any) -> dict[str, Any]:
    return {"date": "2025-07-09", "code": "97140", "description": "Manual therapy", "amount_cents": cents,
            "file": file, "page": page, "unconfirmed": False, **more}  # fmt: skip


def test_one_charge_on_a_statement_a_later_statement_and_a_claim_form_is_one_row_and_counted_once() -> None:
    lines = [
        _bill("Desert_Spine_Statement_Aug.pdf", 2, 21_000),
        _bill("Desert_Spine_Statement_Aug.pdf", 2, 8_800, code="97110", description="Therapeutic exercise"),
        _bill("Desert_Spine_Statement_Oct.pdf", 1, 21_000),
        _bill("Desert_Spine_UB04.pdf", 1, 21_000, code=" 97140 ", description="MANUAL THER"),
        _bill("Desert_Spine_Statement_Oct.pdf", 1, 3_500, matched="payment", unconfirmed=True),
    ]
    kept, apart = paper.charges(lines)
    assert [(b["code"], b["amount_cents"], b["file"]) for b in kept] == [
        ("97140", 21_000, "Desert_Spine_Statement_Aug.pdf"),
        ("97110", 8_800, "Desert_Spine_Statement_Aug.pdf"),
    ]
    assert kept[0]["also"] == [("Desert_Spine_Statement_Oct.pdf", 1), ("Desert_Spine_UB04.pdf", 1)]
    assert [b["amount_cents"] for b in apart] == [3_500]
    sheet = s.text_of(paper.worksheet(s.load_words(), lines))
    assert "Total of the amounts listed: $298.00" in sheet
    assert "also printed on Desert_Spine_Statement_Oct.pdf p. 1, Desert_Spine_UB04.pdf p. 1" in sheet
    assert "$35.00" in sheet and "(payment): not counted in the total" in sheet


def test_one_page_printing_a_charge_twice_holds_two_charges() -> None:
    lines = [_bill("Valley_ER.pdf", 3, 6_000), _bill("Valley_ER.pdf", 3, 6_000), _bill("Valley_ER_Copy.pdf", 1, 6_000)]
    kept, _ = paper.charges(lines)
    assert len(kept) == 2 and kept[0]["also"] == [("Valley_ER_Copy.pdf", 1)] and kept[1]["also"] == []


def test_a_line_with_no_date_or_no_code_is_never_taken_for_another() -> None:
    lines = [
        _bill("A.pdf", 1, 2_500, date=None),
        _bill("B.pdf", 1, 2_500, date=None),
        _bill("C.pdf", 1, 2_500, code=""),
    ]
    lines.append(_bill("D.pdf", 1, 2_500, code=""))
    assert len(paper.charges(lines)[0]) == 4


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
        {"file": "Cactus_Imaging.pdf", "page": 4, "reason": "the page is damaged", "text_checked": True},
        {"file": "Cactus_Imaging.pdf", "page": 9, "reason": "the file is locked", "text_checked": False},
        {"file": "Cactus_Imaging.pdf", "page": 11},
    ]
    notes = s.text_of(paper.review_notes(s.load_words(), {"unshown": unshown}))
    assert (
        "Cactus_Imaging.pdf p. 4 could not be opened as a picture (the page is damaged); its text was checked." in notes
    )
    assert "Cactus_Imaging.pdf p. 9 could not be opened as a picture (the file is locked); it was not read." in notes
    assert "Cactus_Imaging.pdf p. 11 could not be opened as a picture, so its entries were not checked" in notes
