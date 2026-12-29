"""A discovery response on plain paper laid as the firm's filed form
(``tasks/drafting/response_page.py``, through ``base_lay.lay_out``).

2026-12-02, 8 of 8 renders: every paragraph double spaced (line 480 auto), the
caption a markdown table with an empty header row, the identification block a
bordered grid. The firm's filed form single-spaces the head, centres the court
lines and sets only the body at exactly 24 point, justified. Every value is
invented.
"""

from __future__ import annotations

from pathlib import Path

import docx
import pytest
from docx.enum.text import WD_ALIGN_PARAGRAPH, WD_LINE_SPACING
from docx.oxml.ns import qn
from docx.shared import Pt

from drafting_testkit import firm_data
from tasks.drafting import base_lay, format_check, response_page

MD = "\n".join(
    [
        "Jordan Sample (SBN 287654)",
        "Sample Law Group",
        "Attorneys for Plaintiff ALPHA EXAMPLE",
        "",
        "**SUPERIOR COURT OF THE STATE OF CALIFORNIA**",
        "",
        "**FOR THE COUNTY OF EXAMPLE**",
        "",
        "| | |",
        "| --- | --- |",
        "| ALPHA EXAMPLE, Plaintiff, v. BETA EXAMPLE INC., Defendant. | Case No. EX-0000-0001 |",
        "| | **PLAINTIFF'S RESPONSES TO DEFENDANT'S FIRST SET OF REQUESTS FOR PRODUCTION** |",
        "",
        "| | |",
        "| --- | --- |",
        "| PROPOUNDING PARTY: | Defendant BETA EXAMPLE INC. |",
        "| RESPONDING PARTY: | Plaintiff ALPHA EXAMPLE |",
        "| SET NO.: | One |",
        "",
        "# PRELIMINARY STATEMENT",
        "",
        "Responding party responds to each request as follows, without waiving any objection it may have.",
        "",
        "**REQUEST FOR PRODUCTION NO. 1:**",
        "",
        "All documents about the shipment.",
        "",
        "**RESPONSE TO REQUEST FOR PRODUCTION NO. 1:**",
        "",
        "Responding party will produce the documents in its possession, custody or control.",
        "",
        "Dated: {{ATTORNEY: date}}",
        "",
        "Sample Law Group",
        "",
        "# PROOF OF SERVICE",
        "",
        "I served the foregoing document on the date below.",
        "",
    ]
)


def _laid(tmp_path: Path, paper: str = "plain", cls: str = "discovery_response", md: str = MD):
    fmt = firm_data()["format"]
    path, report, _laid_notes, checked = base_lay.lay_out(md, tmp_path / "r.docx", cls, fmt, paper, None)
    return docx.Document(str(path)), checked, path, report


def _para(doc, starts: str):
    return next(p for p in doc.paragraphs if p.text.startswith(starts))


def test_the_body_is_exactly_24_point_and_justified_the_head_and_closing_single(tmp_path):
    doc, checked, _path, _r = _laid(tmp_path)
    for starts in ("Responding party responds", "All documents", "Responding party will produce"):
        pf = _para(doc, starts).paragraph_format
        assert pf.line_spacing == Pt(24) and pf.line_spacing_rule == WD_LINE_SPACING.EXACTLY
        assert _para(doc, starts).alignment == WD_ALIGN_PARAGRAPH.JUSTIFY
        assert (pf.space_after or Pt(0)) == Pt(0)
    assert _para(doc, "REQUEST FOR PRODUCTION NO. 1").paragraph_format.line_spacing == Pt(24)
    for starts in ("Jordan Sample", "Attorneys for", "SUPERIOR COURT", "Dated:", "I served"):
        assert _para(doc, starts).paragraph_format.line_spacing in (None, 1.0), starts
    assert checked[response_page.KEY] is True


def test_the_court_lines_are_centred(tmp_path):
    doc, _c, _p, _r = _laid(tmp_path)
    for starts in ("SUPERIOR COURT", "FOR THE COUNTY"):
        assert _para(doc, starts).alignment == WD_ALIGN_PARAGRAPH.CENTER


def test_the_caption_is_one_row_the_case_number_and_title_stacked_right_the_left_ruled_bottom_and_right(tmp_path):
    doc, _c, _p, _r = _laid(tmp_path)
    cap = doc.tables[0]
    assert len(cap.rows) == 1 and len(cap.columns) == 2
    left, right = cap.rows[0].cells
    assert left.text.startswith("ALPHA EXAMPLE, Plaintiff")
    assert [p.text for p in right.paragraphs if p.text] == [
        "Case No. EX-0000-0001",
        "PLAINTIFF'S RESPONSES TO DEFENDANT'S FIRST SET OF REQUESTS FOR PRODUCTION",
    ]
    tcb = left._tc.tcPr.find(qn("w:tcBorders"))
    assert {e.tag.rsplit("}", 1)[1] for e in tcb if e.get(qn("w:val")) == "single"} == {"bottom", "right"}
    table_edges = cap._tbl.tblPr.find(qn("w:tblBorders"))
    assert all(e.get(qn("w:val")) == "nil" for e in table_edges)


def test_the_identification_block_is_tab_aligned_lines_with_a_blank_line_between_never_a_table(tmp_path):
    doc, _c, _p, _r = _laid(tmp_path)
    assert len(doc.tables) == 1
    texts = [p.text for p in doc.paragraphs]
    at = texts.index("PROPOUNDING PARTY:\tDefendant BETA EXAMPLE INC.")
    assert texts[at + 1 : at + 5] == ["", "RESPONDING PARTY:\tPlaintiff ALPHA EXAMPLE", "", "SET NO.:\tOne"]


def test_the_laid_response_passes_its_format_check_and_a_double_spaced_one_does_not(tmp_path):
    _doc, checked, path, _r = _laid(tmp_path)
    assert format_check.check(path, "discovery_response", checked, "", None, "plain").ok
    d = docx.Document(str(path))
    _para(d, "All documents").paragraph_format.line_spacing = 2.0
    d.save(str(path))
    res = format_check.check(path, "discovery_response", checked, "", None, "plain")
    assert any("not exactly 24 point" in f for f in res.fails)


def test_a_response_whose_caption_prints_no_title_fails_its_format_check(tmp_path):
    title = "| | **PLAINTIFF'S RESPONSES TO DEFENDANT'S FIRST SET OF REQUESTS FOR PRODUCTION** |\n"
    assert title in MD
    _doc, checked, path, _r = _laid(tmp_path, md=MD.replace(title, ""))
    res = format_check.check(path, "discovery_response", checked, "", None, "plain")
    assert "response page: the caption prints no title" in res.fails


def test_pleading_paper_and_a_propounded_set_are_not_laid_here(tmp_path):
    _doc, checked, _p, _r = _laid(tmp_path / "p", paper="pleading")
    assert response_page.KEY not in checked
    doc, checked, _p, _r = _laid(tmp_path / "s", cls="discovery_set")
    assert response_page.KEY not in checked and len(doc.tables) == 2


def test_a_response_with_no_caption_table_is_left_as_rendered(tmp_path):
    fmt = firm_data()["format"]
    md = "# RESPONSES\n\n**RESPONSE TO REQUEST FOR PRODUCTION NO. 1:**\n\nResponding party will produce.\n"
    _path, _r, _l, checked = base_lay.lay_out(md, tmp_path / "n.docx", "discovery_response", fmt, "plain", None)
    assert response_page.KEY not in checked


def test_an_answer_that_begins_with_verification_is_body_the_closing_starts_after_the_last_item(tmp_path):
    answer = "Responding party will produce the documents in its possession, custody or control."
    assert answer in MD
    md = MD.replace(
        answer,
        "Verification of the account was requested. Responding party will produce documents.\n\n"
        "**REQUEST FOR PRODUCTION NO. 2:**\n\nAll photographs.\n\n"
        "**RESPONSE TO REQUEST FOR PRODUCTION NO. 2:**\n\nResponding party will comply.",
    )
    doc, _checked, _path, _r = _laid(tmp_path, md=md)
    for starts in ("Verification of the account", "All photographs", "Responding party will comply"):
        assert _para(doc, starts).paragraph_format.line_spacing == Pt(24), starts
    assert _para(doc, "Dated:").paragraph_format.line_spacing in (None, 1.0)
    assert response_page.check(doc) == []


def test_a_last_answer_that_begins_with_verification_stays_in_the_body(tmp_path):
    answer = "Responding party will produce the documents in its possession, custody or control."
    md = MD.replace(
        answer,
        "Verification of the account was requested; responding party will produce the ledger.\n\n"
        "Responding party will also produce the invoices.",
    )
    doc, _checked, _path, _r = _laid(tmp_path, md=md)
    for starts in ("Verification of the account", "Responding party will also"):
        assert _para(doc, starts).paragraph_format.line_spacing == Pt(24), starts
    assert response_page.check(doc) == []


@pytest.mark.parametrize(
    "dated", ["Dated December 2, 2026", "DATED this 2nd day of December, 2026", "Date: December 2, 2026"]
)
def test_each_way_of_writing_the_dated_line_opens_the_single_spaced_closing(tmp_path, dated):
    assert "Dated: {{ATTORNEY: date}}" in MD
    doc, _checked, _path, _r = _laid(tmp_path, md=MD.replace("Dated: {{ATTORNEY: date}}", dated))
    assert _para(doc, dated).paragraph_format.line_spacing in (None, 1.0)
    assert [p for p in doc.paragraphs if p.text == "Sample Law Group"][-1].paragraph_format.line_spacing in (None, 1.0)
    assert response_page.check(doc) == []


def test_with_no_dated_line_the_first_line_not_in_the_answer_style_opens_the_closing(tmp_path):
    md = MD.replace("Dated: {{ATTORNEY: date}}\n\nSample Law Group\n\n", "")
    assert md != MD
    doc, _checked, _path, _r = _laid(tmp_path, md=md)
    assert _para(doc, "Responding party will produce").paragraph_format.line_spacing == Pt(24)
    assert _para(doc, "I served the foregoing").paragraph_format.line_spacing in (None, 1.0)
    assert response_page.check(doc) == []


_ANSWER = "Responding party will produce the documents in its possession, custody or control."


@pytest.mark.parametrize(
    "inside",
    [
        "- the invoices;\n- the ledger.",
        "| Document | Bates |\n| --- | --- |\n| Ledger | 001 |",
    ],
)
def test_a_list_or_a_table_inside_the_last_answer_never_ends_the_body(tmp_path, inside):
    assert _ANSWER in MD
    md = MD.replace(_ANSWER, f"{_ANSWER}\n\n{inside}\n\nResponding party will also produce the receipts.")
    doc, _checked, _path, _r = _laid(tmp_path, md=md)
    for starts in (_ANSWER, "Responding party will also produce the receipts."):
        assert _para(doc, starts).paragraph_format.line_spacing == Pt(24), starts
    assert _para(doc, "Dated:").paragraph_format.line_spacing in (None, 1.0)
    assert response_page.check(doc) == []
