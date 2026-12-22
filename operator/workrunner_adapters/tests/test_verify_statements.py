"""The statements the independent reader checks, and the pages each is placed on (verify_statements.py).

Every name, amount, date and file here is invented.
"""

from __future__ import annotations

from workrunner_adapters import verify_statements as vs
from workrunner_adapters.result_sweep import Paragraph


def _st(text: str, valued: bool = True) -> vs.Statement:
    return vs.Statement("Letter.docx", "body", 1, 1, text, "", valued)


def test_headers_footers_and_the_firms_own_paragraphs_are_no_statements() -> None:
    paras = [
        ("Letter.docx", Paragraph("header", 1, "Quillfeather Law, invented on May 2, 2025.")),
        ("Letter.docx", Paragraph("footer", 1, "Page 2 of 7, case 4471.")),
        ("Letter.docx", Paragraph("body", 1, "Our office opened on June 3, 2019.")),
        ("Letter.docx", Paragraph("body", 2, "Ms. Tarrow was seen on March 3, 2025. She was in pain.")),
    ]
    got = vs.statements(paras, ["Our office opened on June 3, 2019."])
    assert [(s.paragraph, s.sentence, s.valued) for s in got] == [(2, 1, True), (2, 2, False)]
    assert got[1].before == got[0].text  # the sentence before, as context only


def test_legal_authority_is_taken_out_and_cite_numbers_are_no_value() -> None:
    paras = [("Brief.docx", Paragraph("body", 1, "See Doe v. Roe (2001) 90 Cal.App.4th 12. Id. at p. 14."))]
    assert all(not s.valued for s in vs.statements(paras, []))
    cites = [("Chron.docx", Paragraph("body", 1, "The patient reported pain (Ex. 4 at 12; 3:4-9)."))]
    assert [s.valued for s in vs.statements(cites, [])] == [False]  # it can still ride along


def test_a_bill_whose_amount_is_in_the_sentence_gives_its_claimed_page() -> None:
    bill = {"amount": "$4,210.00", "file": "bills.pdf", "page": 3, "quote": "Paid $4,210.00"}
    got = vs.place(_st("Valley Imaging billed $4,210.00."), [bill])
    assert got == [vs.Place("bills.pdf", 3, "claimed")]


def test_a_sentence_no_claim_covers_is_read_nowhere() -> None:
    """FALSIFIER: place it on a page found by search and a true sentence is refused on a page that prints the
    same name in another role."""
    claim = {"text": "April 9, 2025", "file": "r.pdf", "page": 2, "quote": "Seen April 9, 2025."}
    assert vs.place(_st("Dr. Okafor recommended surgery on March 4, 2025."), [claim]) == []
    assert vs.place(_st("Medical expenses total $18,655.40."), []) == []
    assert vs.place(_st("Dr. Ines Calloway performed the surgery."), [claim]) == []


def test_a_claim_in_another_format_still_gives_its_page() -> None:
    claim = {"text": "3/4/25", "file": "r.pdf", "page": 1, "quote": "Paid 1200.00 on 3/4/25."}
    assert vs.place(_st("She paid $1,200 on March 4, 2025."), [claim]) == [vs.Place("r.pdf", 1, "claimed")]


def test_the_control_holds_a_value_the_page_does_not_print() -> None:
    """FALSIFIER: swap in a value the page prints and the control can be true (the billed amount for the paid)."""
    from workrunner_adapters import result_sweep as rs

    page = "Charges $2,000.00. Paid $1,284.50. Seen 3/4/2025. Report 3/9/2025."
    for seed in range(40):
        for text in ("Valley Imaging billed $1,284.50.", "She was seen on March 4, 2025."):
            made = vs.plants(_st(text), page, seed)
            assert len(made) >= 2 and text not in made
            for m in made:
                assert (rs.cents(m) - rs.cents(page)) or (rs.dates(m) - rs.dates(page))
    assert vs.plant(_st("Dr. Okafor recommended surgery."), page, "seed") is None
