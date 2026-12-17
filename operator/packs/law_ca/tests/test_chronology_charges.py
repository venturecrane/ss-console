"""A charge listed once, an amount however it is printed, and a review-notes lead that claims only what the bar
records. Every name, file, code, date and amount here is invented; none is the
spelling, code or amount the fixes were built from."""

from __future__ import annotations

from typing import Any

import pytest

from packs.law_ca.chronology import cites, paper, reading, values, whose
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


def _bill(file: str, page: int, cents: int, **more: Any) -> dict[str, Any]:
    return {"date": "2025-07-09", "code": "97140", "description": "Manual therapy", "amount_cents": cents,
            "file": file, "page": page, "unconfirmed": False, "provider": "Desert Spine Center", **more}  # fmt: skip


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


def test_the_same_charge_from_two_named_doctors_is_two_charges() -> None:
    lines = [
        _bill("Ortho_Visit.pdf", 1, 15_000, code="99213", date="2025-05-06", provider="Copper State Orthopedics"),
        _bill("PCP_Visit.pdf", 1, 15_000, code="99213", date="2025-05-06", provider="Saguaro Family Practice"),
    ]
    kept, _ = paper.charges(lines)
    assert len(kept) == 2
    assert "Total of the amounts listed: $300.00" in s.text_of(paper.worksheet(s.load_words(), lines))


@pytest.mark.parametrize(
    ("first", "second"),
    [
        (("Mesa_Statement.pdf", 1, None), ("Mesa_UB04.pdf", 1, None)),
        (("Mesa_Packet.pdf", 1, None), ("Mesa_Packet.pdf", 4, None)),
        (("Mesa_Statement.pdf", 2, "Banner Desert Medical Center"), ("Mesa_UB04.pdf", 1, "Banner Health")),
        (("Mesa_Bill.pdf", 3, None), ("Mesa_Visit_Notes.pdf", 1, "Lakeshore Imaging Center")),
    ],
)
def test_a_statement_and_a_claim_form_for_one_charge_are_one_row(first: tuple, second: tuple) -> None:
    lines = [
        _bill(first[0], first[1], 22_000, code="72148", provider=first[2], description="MRI lumbar w/o contrast"),
        _bill(second[0], second[1], 22_000, code="72148", provider=second[2], description="MRI SPINE LUMB"),
    ]
    kept, _ = paper.charges(lines)
    assert len(kept) == 1 and kept[0]["also"] == [(second[0], second[1])]
    assert "Total of the amounts listed: $220.00" in s.text_of(paper.worksheet(s.load_words(), lines))


def test_lines_of_one_statement_are_never_merged_and_a_claim_form_reprinting_them_matches_each() -> None:
    lines = [
        _bill("Sonoran_PT_Statement.pdf", 1, 4_500, code="97110"),
        _bill("Sonoran_PT_Statement.pdf", 2, 4_500, code="97110"),
        _bill("Sonoran_PT_UB04.pdf", 1, 4_500, code="97110", description="THER EXERCISE"),
        _bill("Sonoran_PT_UB04.pdf", 1, 4_500, code="97110", description="THER EXERCISE"),
    ]
    kept, _ = paper.charges(lines)
    assert [(b["page"], b["also"]) for b in kept] == [
        (1, [("Sonoran_PT_UB04.pdf", 1)]),
        (2, [("Sonoran_PT_UB04.pdf", 1)]),
    ]
    assert "Total of the amounts listed: $90.00" in s.text_of(paper.worksheet(s.load_words(), lines))


def _seen(charges: list[tuple[str, str | None]], others: list[tuple[str, str]]) -> dict[str, Any]:
    return {"charges": [{"amount": a, "date": d} for a, d in charges],
            "other_amounts": [{"amount": a, "kind": k} for a, k in others]}  # fmt: skip


@pytest.mark.parametrize(
    ("seen", "line_date"),
    [
        # One charge equal to the balance, the image read listing it under another date.
        (_seen([("150.00", "2025-02-01")], [("150.00", "balance")]), "2025-03-04"),
        # A two-charge statement whose second charge equals a payment, read under the first charge's date.
        (_seen([("80.00", "2025-04-02"), ("210.00", "2025-04-02")], [("80.00", "payment")]), "2025-04-09"),
    ],
)
def test_an_amount_the_image_lists_as_a_charge_at_any_date_stays_in_the_total(seen: dict, line_date: str) -> None:
    cents = values.cents_of(seen["other_amounts"][0]["amount"])
    judged = cites.judge_seen("amount", cents, False, set(), seen, line_date)
    assert judged["outcome"] == "unconfirmed" and judged.get("matched") and judged.get("charged") is True
    line = _bill("Gila_Urgent_Care.pdf", 1, cents, date=line_date, unconfirmed=True, matched=judged["matched"],
                 charged=True)  # fmt: skip
    kept, apart = paper.charges([line])
    assert len(kept) == 1 and apart == []
    assert f"Total of the amounts listed: {values.money(cents)}" in s.text_of(paper.worksheet(s.load_words(), [line]))


def test_an_amount_the_image_lists_as_no_charge_at_all_leaves_the_total() -> None:
    judged = cites.judge_seen("amount", 15_000, False, set(), _seen([], [("150.00", "balance")]), "2025-03-04")
    assert judged.get("matched") == "balance" and "charged" not in judged
    line = _bill("Gila_Urgent_Care.pdf", 1, 15_000, unconfirmed=True, matched="balance")
    kept, apart = paper.charges([line])
    assert kept == [] and len(apart) == 1
