"""A firm's medical chronology stocked in its library (``library_setup/chronology_make``):
one of its finished chronologies becomes a base with the firm's styles, page setup,
header and footer, its headings and its table's header row, and not one word of
the case; the root writer's check passes it; and a finished chronology is stocked
whole as an example. Every name, date and figure is made up."""

from __future__ import annotations

import argparse
import io
import json
import sys
import zipfile
from pathlib import Path

import docx
import pytest
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from docx.shared import Inches

from jobs.library_setup import chronology_make as CM, stock as ST
from jobs.library_setup.make import Unusable

FIRM = "Example & Example, LLP"
IDENTITY = [FIRM, "One Example Way", "Exampletown, California 90000", "(000) 000-0000"]
FOOTER = "Confidential Attorney Work Product"
HEADER_CELLS = ["Date of Service", "Provider / Facility", "Summary of Treatment", "Bates Page"]
CASE_WORDS = (
    "Rowan",
    "Examplar",
    "Widgetco",
    "03/04/2025",
    "March 3, 2025",
    "Northside",
    "lumbar strain",
    "EXM-000123",
    "$1,240",
    "Hollis",
)


def _chronology(*, title: str = "Medical Chronology - Rowan Examplar", footer: str = FOOTER, table: bool = True,
                marked_header: bool = False, header_cell: str | None = None) -> bytes:  # fmt: skip
    """A finished chronology as a firm delivers one: its case in every body line."""
    d = docx.Document()
    d.core_properties.author = d.core_properties.last_modified_by = "Firm Staff"
    d.core_properties.title = "Rowan Examplar chronology"
    sec = d.sections[0]
    sec.left_margin = sec.right_margin = Inches(0.7)
    sec.header.paragraphs[0].text = FIRM
    sec.footer.paragraphs[0].text = footer
    d.add_paragraph(title, style="Title")
    d.add_paragraph("Prepared for Hollis Examplar, Esq. on March 3, 2025.")
    d.add_paragraph("Summary of Treatment", style="Heading 1")
    d.add_paragraph("Rowan Examplar was struck by a Widgetco truck and treated at Northside for lumbar strain.")
    d.add_paragraph().add_run("Rowan Examplar").bold = True  # a bold line that names the client
    if table:
        cells = [*HEADER_CELLS[:3], header_cell or HEADER_CELLS[3]]
        t = d.add_table(rows=1, cols=4)
        t.style = "Table Grid"
        for cell, text in zip(t.rows[0].cells, cells):
            cell.text = text
        if marked_header:
            row0 = t.rows[0]._tr  # a row marked to repeat as the header
            pr = row0.get_or_add_trPr()
            pr.append(OxmlElement("w:tblHeader"))
        for row in (("03/04/2025", "Northside Clinic", "lumbar strain, EXM-000123", "12"),
                    ("March 3, 2025", "Widgetco Imaging", "MRI, billed $1,240", "14")):  # fmt: skip
            for cell, text in zip(t.add_row().cells, row):
                cell.text = text
    d.add_paragraph("Records reviewed through March 3, 2025 for Rowan Examplar.")
    buf = io.BytesIO()
    d.save(buf)
    return buf.getvalue()


def _xml(blob: bytes, name: str) -> str:
    with zipfile.ZipFile(io.BytesIO(blob)) as z:
        return z.read(name).decode("utf-8")


def _all_text(blob: bytes) -> str:
    with zipfile.ZipFile(io.BytesIO(blob)) as z:
        return "\n".join(z.read(n).decode("utf-8", "replace") for n in z.namelist() if n.endswith(".xml"))


def _body_lines(blob: bytes) -> list[str]:
    """Every paragraph of the body that holds text, tables' cells included."""
    d = docx.Document(io.BytesIO(blob))
    body = d.element.body
    return [
        "".join(t.text or "" for t in p.iter(qn("w:t")))
        for p in body.iter(qn("w:p"))
        if "".join(t.text or "" for t in p.iter(qn("w:t"))).strip()
    ]


def _blank_form():
    sys.path.insert(0, str(Path(__file__).resolve().parents[3] / "hermes-smd-overlay"))
    from establish_intake import blank_form

    return blank_form


def test_a_finished_chronology_becomes_a_base_with_the_firms_format_and_no_case_word():
    source = _chronology()
    made = CM.make_chronology_base(source, IDENTITY)
    text = _all_text(made.data)
    for word in CASE_WORDS:
        assert word not in text, word
    # Only the headings, the table's header cells and the header and footer hold words.
    assert _body_lines(made.data) == ["Medical Chronology", "Summary of Treatment", *HEADER_CELLS]
    assert set(made.fixed_strings) == {FIRM, FOOTER, "Medical Chronology", "Summary of Treatment", *HEADER_CELLS}
    assert made.counts["headings_cut"] == 1 and made.counts["headings_kept"] == 1
    assert made.counts["table_rows_removed"] == 2 and made.counts["paragraphs_removed"] == 4
    # The firm's look is kept: its styles, page setup, and the table's layout and header.
    assert _xml(made.data, "word/styles.xml") == _xml(source, "word/styles.xml")
    d = docx.Document(io.BytesIO(made.data))
    assert (
        d.sections[0].left_margin == Inches(0.7)
        and d.sections[0].page_width == docx.Document(io.BytesIO(source)).sections[0].page_width
    )
    (table,) = d.tables
    assert len(table.rows) == 1 and [c.text for c in table.rows[0].cells] == HEADER_CELLS
    assert table.style.name == "Table Grid" and len(table._tbl.tblGrid.findall(qn("w:gridCol"))) == 4
    assert d.paragraphs[0].style.name == "Title" and d.core_properties.title == ""
    checked = _blank_form().check(made.data, made.fixed_strings)
    assert checked.ok, checked.problems


def test_a_marked_header_row_is_the_one_kept():
    made = CM.make_chronology_base(_chronology(marked_header=True), IDENTITY)
    (table,) = docx.Document(io.BytesIO(made.data)).tables
    assert [c.text for c in table.rows[0].cells] == HEADER_CELLS and len(table.rows) == 1


@pytest.mark.parametrize(
    "title,kept",
    [
        ("MEDICAL CHRONOLOGY: ROWAN EXAMPLAR", "MEDICAL CHRONOLOGY"),
        ("medical chronology of rowan examplar", "medical chronology"),  # a name in lower case is still a name
        ("Rowan Examplar Medical Chronology", None),  # no firm-neutral part before the name: removed
        ("Chronology - 03/04/2025", "Chronology"),
    ],
)
def test_a_title_keeps_only_its_firm_neutral_part(title, kept):
    made = CM.make_chronology_base(_chronology(title=title), IDENTITY)
    lines = _body_lines(made.data)
    assert lines[0] == (kept or "Summary of Treatment")
    for word in ("Rowan", "rowan", "EXAMPLAR", "03/04"):
        assert word not in _all_text(made.data)


def test_a_header_cell_naming_the_client_is_emptied_not_kept():
    made = CM.make_chronology_base(_chronology(header_cell="Patient: Rowan Examplar"), IDENTITY)
    (table,) = docx.Document(io.BytesIO(made.data)).tables
    assert [c.text for c in table.rows[0].cells] == [*HEADER_CELLS[:3], ""]
    assert made.counts["header_cells_emptied"] == 1 and "Rowan" not in _all_text(made.data)


def test_a_footer_with_a_case_word_or_a_file_with_no_table_is_refused():
    with pytest.raises(Unusable) as footer:
        CM.make_chronology_base(_chronology(footer="Rowan Examplar v. Widgetco"), IDENTITY)
    assert footer.value.code == "case_words_remain"
    with pytest.raises(Unusable) as no_table:
        CM.make_chronology_base(_chronology(table=False), IDENTITY)
    assert no_table.value.code == "no_chronology_table"


def _args(tmp_path: Path, docx_path: Path, **over) -> argparse.Namespace:
    base = {"kind": "medical_chronology", "example": False, "set_type": None, "layout": "house",
            "docx": str(docx_path), "source_file_id": "file-0003", "source_version": "filed", "attorney": None,
            "out": str(tmp_path / "out"), "inputs": None, "allow_partial": False}  # fmt: skip
    return argparse.Namespace(**{**base, **over})


def test_the_stock_command_makes_a_styles_base_and_a_whole_example(tmp_path, monkeypatch):
    monkeypatch.setattr(ST.accept_mod, "attorney_blocks", lambda _inputs: [])
    monkeypatch.setattr(ST.accept_mod, "identity", lambda _inputs: IDENTITY)
    paper = tmp_path / "chronology.docx"
    paper.write_bytes(_chronology())
    parser = argparse.ArgumentParser()
    ST.add_parser(parser.add_subparsers())
    assert parser._subparsers._group_actions[0].choices["library-stock"]._actions[1].type("medical_chronology")

    assert ST.cmd(_args(tmp_path, paper)) == 0
    side = json.loads((tmp_path / "out" / ST.SIDECAR).read_text())
    assert (side["kind"], side["contract"], side["attorney"], side["set_type"]) == (
        "medical_chronology", "styles", None, None,
    )  # fmt: skip
    assert "Rowan" not in _all_text((tmp_path / "out" / ST.MADE).read_bytes())

    assert ST.cmd(_args(tmp_path, paper, example=True, out=str(tmp_path / "ex"))) == 0
    side = json.loads((tmp_path / "ex" / ST.SIDECAR).read_text())
    assert (side["kind"], side["contract"], side["set_type"]) == ("medical_chronology", ST.EXAMPLE, None)
    from jobs.firmbase import library_clean

    # An example is kept whole: its words and look, only hidden data of its matter gone (firmbase.library_clean).
    assert (tmp_path / "ex" / ST.MADE).read_bytes() == library_clean(paper.read_bytes())

    assert ST.cmd(_args(tmp_path, paper, set_type="requests_for_admission", out=str(tmp_path / "no"))) == 1
    assert not (tmp_path / "no").exists()


def test_an_example_names_no_set_type_and_a_paper_the_operator_wrote_is_refused():
    made, answer = ST.example_made("medical_chronology", _chronology(), None)
    assert made is not None and answer["contract"] == ST.EXAMPLE
    assert ST.example_made("medical_chronology", _chronology(), "requests_for_admission")[1]["code"] == (
        "set_type_not_for_kind"
    )
    d = docx.Document(io.BytesIO(_chronology()))
    d.core_properties.author = "SMD Operator"
    buf = io.BytesIO()
    d.save(buf)
    assert ST.chronology_made(buf.getvalue(), IDENTITY)[1]["code"] == "operator_authored"


def _short_form_chronology(*, numbered: bool, styled: bool) -> bytes:
    """A delivered short-form chronology: the six section headings (bold or heading-styled,
    numbered or not), each with the case's lines and tables under it."""
    d = docx.Document()
    d.add_paragraph("Medical Chronology - Rowan Examplar", style="Title")
    widths = {"Treatment Timeline": 4, "Past Treatment History": 3, "Diagnostic Highlights": 3, "Medical Summary": 2}
    for n, heading in enumerate(CM.SHORT_FORM_SECTIONS, 1):
        text = f"{n}.  {heading}" if numbered else heading
        if styled:
            d.add_paragraph(text, style="Heading 1")
        else:
            d.add_paragraph().add_run(text).bold = True
        d.add_paragraph("Rowan Examplar was seen at Northside on March 3, 2025 for lumbar strain.")
        cols = widths.get(heading)
        if cols:
            t = d.add_table(rows=1, cols=cols)
            t.style = "Table Grid"
            for cell, label in zip(
                t.rows[0].cells, ["Date of Service", "Provider / Facility", "Summary", "Bates Page"]
            ):
                cell.text = label
            for cell, value in zip(t.add_row().cells, ["03/04/2025", "Widgetco Imaging", "MRI EXM-000123", "14"]):
                cell.text = value
    buf = io.BytesIO()
    d.save(buf)
    return buf.getvalue()


def test_the_maker_copies_the_short_form_section_headings_the_pack_checks():
    from packs.law_ca.chronology import short_form

    assert CM.SHORT_FORM_SECTIONS == tuple(h for h, _ in short_form.SECTIONS)
    assert all(CM.section_key(h) == short_form._key(h) for h in (*CM.SHORT_FORM_SECTIONS, "1.  Exhibit List"))


@pytest.mark.parametrize("numbered", [False, True])
@pytest.mark.parametrize("styled", [False, True])
def test_a_short_form_chronology_becomes_a_base_the_short_form_check_passes(numbered, styled):
    from packs.law_ca.chronology import short_form

    made = CM.make_chronology_base(_short_form_chronology(numbered=numbered, styled=styled), IDENTITY)
    assert short_form.problems(made.data) == []
    text = _all_text(made.data)
    for word in CASE_WORDS:
        assert word not in text, word
    # Each heading is kept as the firm printed it, its number included.
    kept = [f"{n}.  {h}" if numbered else h for n, h in enumerate(CM.SHORT_FORM_SECTIONS, 1)]
    keys = {CM.section_key(h) for h in kept}
    assert [line for line in _body_lines(made.data) if CM.section_key(line) in keys] == kept
    checked = _blank_form().check(made.data, made.fixed_strings)
    assert checked.ok, checked.problems
