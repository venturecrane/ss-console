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
    got = vs.place(_st("Valley Imaging billed $4,210.00."), [bill], {"bills.pdf": ["", "", "x"]}, [])
    assert got == [vs.Place("bills.pdf", 3, "claimed")]


def test_with_no_claim_the_three_pages_sharing_most_values_are_searched() -> None:
    pages = {
        "a.pdf": ["Dr. Okafor saw her.", "March 4, 2025: Dr. Okafor discussed surgery.", "nothing here"],
        "b.pdf": ["Okafor", "March 4, 2025", "Okafor on March 4, 2025, surgery"],
    }
    got = vs.place(_st("Dr. Okafor recommended surgery on March 4, 2025."), [], pages, ["a request"])
    assert got == [vs.Place("a.pdf", 2, "searched"), vs.Place("b.pdf", 3, "searched"),
                   vs.Place("a.pdf", 1, "searched")]  # fmt: skip


def test_a_total_no_page_prints_is_placed_nowhere() -> None:
    pages = {"bills.pdf": ["Charges $1,200.00", "Charges $310.00"]}
    assert vs.place(_st("Medical expenses total $18,655.40."), [], pages, []) == []


def test_the_request_text_is_a_source_too() -> None:
    got = vs.place(_st("The claim number is QX-55120."), [], {}, ["Please note claim QX-55120."])
    assert got == [vs.Place(vs.REQUEST, 1, "searched")]


def test_a_formatted_value_still_finds_its_page() -> None:
    pages = {"r.pdf": ["Paid 1200.00 on 3/4/25."]}
    got = vs.place(_st("She paid $1,200 on March 4, 2025."), [], pages, [])
    assert got == [vs.Place("r.pdf", 1, "searched")]


def test_the_control_swaps_one_value_for_another_the_page_prints() -> None:
    made = vs.plant(_st("Valley Imaging billed $4,210.00."), "Charges $6,900.00. Paid $4,210.00.", "seed")
    assert made == "Valley Imaging billed $6,900.00."
    dated = vs.plant(_st("She was seen on March 4, 2025."), "Seen 3/4/2025. Report 3/9/2025.", "seed")
    assert dated == "She was seen on March 9, 2025."
    assert vs.plant(_st("She was seen on March 4, 2025."), "Seen 3/4/2025.", "seed") is None
