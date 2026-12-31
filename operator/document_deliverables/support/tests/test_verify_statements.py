"""The statements the independent reader checks, and the pages each is placed on (verify_statements.py).

Every name, amount, date and file here is invented.
"""

from __future__ import annotations

from document_deliverables.support import verify_statements as vs
from document_deliverables.support.result_sweep import Paragraph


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
    from document_deliverables.support import result_sweep as rs

    page = "Charges $2,000.00. Paid $1,284.50. Seen 3/4/2025. Report 3/9/2025."
    for seed in range(40):
        for text in ("Valley Imaging billed $1,284.50.", "She was seen on March 4, 2025."):
            made = vs.plants(_st(text), page, seed)
            assert len(made) >= 2 and text not in made
            for m in made:
                assert (rs.cents(m) - rs.cents(page)) or (rs.dates(m) - rs.dates(page))
    assert vs.plant(_st("Dr. Okafor recommended surgery."), page, "seed") is None


def test_a_table_cell_is_labelled_by_its_row_and_its_columns_heading() -> None:
    from packs.law_ca.tests import revise_support as docs
    from document_deliverables.support import verify_tables

    def cells(*words: str) -> list[str]:
        return [docs.cell(docs.para(docs.run(w))) for w in words]

    data = docs.docx(
        docs.para(docs.run("Before the table."))
        + docs.table(cells("Provider", "Billed", "Paid"), cells("Valley Imaging", "$6,900.00", "$4,210.00"))
        + docs.table(cells("March 3, 2025", "$50.00"), cells("April 9, 2025", "$75.00"))
    )
    got = verify_tables.labels(data)
    assert got == {5: ("", "Provider"), 6: ("Valley Imaging", "Billed"), 7: ("Valley Imaging", "Paid"),
                   11: ("April 9, 2025", "")}  # fmt: skip
    # a row's first cell has its column's heading alone; the first rows are their own words; a first row of
    # values is no heading
    assert verify_tables.labels(b"not a word file") == {}


def test_a_bare_value_in_a_cell_is_said_with_its_labels_and_a_sentence_is_not() -> None:
    paras = [
        ("L.docx", Paragraph("body", 6, "$6,900.00")),
        ("L.docx", Paragraph("body", 7, "She was seen and paid $40.00.")),
    ]
    labels = {("L.docx", 6): ("Valley Imaging", "Billed"), ("L.docx", 7): ("Valley Imaging", "Notes")}
    got = [s.text for s in vs.statements(paras, [], labels)]
    assert got == ["Valley Imaging | Billed: $6,900.00", "She was seen and paid $40.00."]
    assert vs.statements(paras[:1], []) == []  # with no label a bare figure is no statement at all


def test_only_a_plain_row_is_labelled() -> None:
    """FALSIFIER: work out a column from cell widths and each odd layout (a nested table's span, a row that starts
    late, an empty cell property, a tracked change that keeps the old layout) reads a figure under Billed as Paid:
    a correct document refused. A row that is not plain gets no label at all."""
    from packs.law_ca.tests import revise_support as docs
    from document_deliverables.support import verify_tables

    def said(w: str) -> str:
        return docs.para(docs.run(w))

    head = [docs.cell(said(w)) for w in ("Provider", "Billed", "Paid")]
    figures = [docs.cell(said("$6,900.00")), docs.cell(said("$4,210.00"))]
    good = [docs.cell(said("Desert Ortho")), docs.cell(said("$500.00")), docs.cell(said("$100.00"))]
    want = [("", "Provider"), ("Desert Ortho", "Billed"), ("Desert Ortho", "Paid")]  # the plain row alone
    wide = '<w:tc><w:tcPr><w:gridSpan w:val="2"/></w:tcPr>' + said("Imaging center") + "</w:tc>"
    was = '<w:tcPrChange w:id="1" w:author="A"><w:tcPr><w:gridSpan w:val="2"/></w:tcPr></w:tcPrChange>'
    row_was = (
        '<w:trPr><w:trPrChange w:id="2" w:author="A"><w:trPr><w:gridBefore w:val="1"/></w:trPr></w:trPrChange></w:trPr>'
    )
    odd_rows = {
        "nested, full properties": "<w:tr>"
        + docs.cell(said("Valley Imaging"), docs.table([wide]), said(""))
        + "".join(figures)
        + "</w:tr>",
        "nested, empty properties": "<w:tr><w:tc><w:tcPr/>"
        + said("Valley Imaging")
        + docs.table([wide])
        + said("")
        + "</w:tc>"
        + "".join(figures)
        + "</w:tr>",
        "nested, no properties": "<w:tr><w:tc>"
        + said("Valley Imaging")
        + docs.table([wide])
        + said("")
        + "</w:tc>"
        + "".join(figures)
        + "</w:tr>",
        "starts late": '<w:tr><w:trPr><w:gridBefore w:val="1"/></w:trPr>' + "".join(figures) + "</w:tr>",
        "merged": "<w:tr>" + wide + figures[0] + "</w:tr>",
        "short": "<w:tr>" + "".join(figures) + "</w:tr>",
        "tracked cell": f"<w:tr><w:tc><w:tcPr>{was}</w:tcPr>"
        + said("Valley Imaging")
        + "</w:tc>"
        + "".join(figures)
        + "</w:tr>",
        "tracked row": "<w:tr>" + row_was + docs.cell(said("Valley Imaging")) + "".join(figures) + "</w:tr>",
        "row taken out": '<w:tr><w:trPr><w:del w:id="3" w:author="A"/></w:trPr>'
        + docs.cell(said("Valley Imaging"))
        + "".join(figures)
        + "</w:tr>",
    }
    for name, odd in odd_rows.items():
        xml = docs.table(head, good).replace("</w:tbl>", odd + "</w:tbl>")
        assert sorted(verify_tables.labels(docs.docx(xml)).values()) == want, name
    plain = docs.table(head, good).replace(
        "</w:tbl>", "<w:tr>" + docs.cell(said("Valley Imaging")) + "".join(figures) + "</w:tr></w:tbl>"
    )
    assert len(verify_tables.labels(docs.docx(plain))) == 6  # the same row, plain, is labelled
    odd_head = docs.table([wide, head[2]], good)
    assert verify_tables.labels(docs.docx(odd_head)) == {}  # a first row that is not plain heads nothing


def test_a_leading_number_column_is_no_row_label() -> None:
    from packs.law_ca.tests import revise_support as docs
    from document_deliverables.support import verify_tables

    def said(w: str) -> str:
        return docs.para(docs.run(w))

    numbered = docs.table([docs.cell(said(w)) for w in ("No.", "Provider", "Billed")],
                          [docs.cell(said(w)) for w in ("1", "Valley Imaging", "$500.00")])  # fmt: skip
    assert sorted(verify_tables.labels(docs.docx(numbered)).values()) == [
        ("", "Provider"), ("Valley Imaging", "Billed"), ("Valley Imaging", "No.")]  # fmt: skip
    wordless = docs.table(
        [docs.cell(said(w)) for w in ("No.", "Billed")], [docs.cell(said(w)) for w in ("1", "$500.00")]
    )
    assert verify_tables.labels(docs.docx(wordless)) == {}  # a row with no word is read as before: not at all
