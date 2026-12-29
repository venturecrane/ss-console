"""The footer's running title on a firm's base (``tasks/drafting/pleading.py``
``retitle_footer``, ``title_of``).

2026-12-02, measured on the accepted base: its footer is the page number and
two empty lines, so no line matched and 5 of 5 renders printed no title; and a
caption whose title cell was still a slot made ``title_of`` pick the first
item's label or the "RESPONSES TO" heading (3 of 3). Every value is invented.
"""

from __future__ import annotations

from pathlib import Path

import docx
import pytest
from docx.shared import Pt
from smokeball_connector.docx_base import add_page_field

from tasks.drafting import pleading

TITLE = "PLAINTIFF'S RESPONSES TO DEFENDANT'S FIRST SET OF SPECIAL INTERROGATORIES"


def _bold(para, text: str) -> None:
    para.add_run(text).bold = True


def _paper(path: Path, title_cell: str = TITLE, empty_footer: bool = True) -> Path:
    d = docx.Document()
    footer = d.sections[0].footer
    add_page_field(footer.paragraphs[0])
    for _ in range(2):
        p = footer.add_paragraph()
        p.paragraph_format.alignment = 1
        if not empty_footer:
            p.add_run("Special Interrogatories, Set One")
    mark = footer.paragraphs[1]._p.get_or_add_pPr()
    from docx.oxml import OxmlElement
    from docx.oxml.ns import qn

    rpr, sz = OxmlElement("w:rPr"), OxmlElement("w:sz")
    sz.set(qn("w:val"), "20")
    rpr.append(sz)
    mark.append(rpr)
    d.add_paragraph("Attorney 1, Esq.")
    t = d.add_table(rows=1, cols=2)
    t.cell(0, 0).paragraphs[0].add_run("SAMPLE, Plaintiff, v. OTHERCO, Defendant.")
    t.cell(0, 1).paragraphs[0].add_run("Case No. EX-0001")
    _bold(t.cell(0, 1).add_paragraph(), title_cell)
    _bold(d.add_paragraph(), "RESPONSES TO SPECIAL INTERROGATORIES")
    _bold(d.add_paragraph(), "RESPONSE TO FORM INTERROGATORY NO. 2.1:")
    d.add_paragraph("Responding party answers.")
    out = path / "draft.docx"
    d.save(str(out))
    return out


def _footer(path: Path) -> list[str]:
    return [p.text for p in docx.Document(str(path)).sections[0].footer.paragraphs]


def test_a_footer_of_a_page_number_and_empty_lines_gets_the_title_below_the_number(tmp_path):
    path = _paper(tmp_path)
    notes = pleading.retitle_footer(path, {}, "discovery_response")
    lines = _footer(path)
    assert lines[1] == TITLE and lines[2] == "" and notes
    run = docx.Document(str(path)).sections[0].footer.paragraphs[1].runs[0]
    assert run.font.size == Pt(10)  # the empty line's own font


def test_a_footer_that_already_names_the_kind_is_retitled_once_and_no_line_added(tmp_path):
    path = _paper(tmp_path, empty_footer=False)
    pleading.retitle_footer(path, {}, "discovery_response")
    assert _footer(path)[1:] == [TITLE, TITLE]


def test_a_placeholder_title_cell_gives_no_title_never_an_item_label_or_the_section_heading(tmp_path):
    slot = "{{FILL: the response title in the firm's filed form: <OUR PARTY ROLE>'S RESPONSES TO ...}}"
    path = _paper(tmp_path, title_cell=slot)
    assert pleading.title_of(docx.Document(str(path))) == ""
    pleading.retitle_footer(path, {}, "discovery_response")
    assert all("NO. 2.1" not in x and "RESPONSES TO SPECIAL" not in x for x in _footer(path))


def test_the_caption_cells_title_is_read():
    d = docx.Document()
    t = d.add_table(rows=1, cols=2)
    _bold(t.cell(0, 1).paragraphs[0], "RESPONSE TO SPECIAL INTERROGATORY NO. 3:")
    _bold(t.cell(0, 1).add_paragraph(), TITLE)
    assert pleading.title_of(d) == TITLE


def test_a_title_alone_above_the_caption_table_is_still_read():
    d = docx.Document()
    _bold(d.add_paragraph(), TITLE)
    d.add_table(rows=1, cols=2)
    assert pleading.title_of(d) == TITLE


def test_a_page_number_with_one_trailing_empty_line_is_a_footer_without_a_title_and_left_alone(tmp_path):
    d = docx.Document()
    _bold(d.add_table(rows=1, cols=2).cell(0, 1).paragraphs[0], TITLE)
    footer = d.sections[0].footer
    add_page_field(footer.paragraphs[0])
    footer.add_paragraph()  # Word's ordinary end of a footer
    path = tmp_path / "one.docx"
    d.save(str(path))
    assert pleading.retitle_footer(path, {}, "discovery_response") == []
    assert _footer(path)[1:] == [""]


@pytest.mark.parametrize(
    "title",
    [
        "PLAINTIFF'S RESPONSES TO FORM INTERROGATORIES, SET NO. 1",
        "PLAINTIFF'S RESPONSES TO SPECIAL INTERROGATORIES, SET NO. 2.",
        "DEFENDANT'S RESPONSES TO REQUESTS FOR ADMISSION, SET NO. 1",
    ],
)
def test_a_title_ending_in_its_set_number_is_a_title(title):
    d = docx.Document()
    _bold(d.add_table(rows=1, cols=2).cell(0, 1).paragraphs[0], title)
    assert pleading.title_of(d) == title


@pytest.mark.parametrize(
    "label",
    ["SPECIAL INTERROGATORY NO. 3:", "RESPONSE TO REQUEST FOR ADMISSION NO. 4:", "REQUEST FOR PRODUCTION NO. 12."],
)
def test_an_items_label_is_never_a_title(label):
    d = docx.Document()
    _bold(d.add_table(rows=1, cols=2).cell(0, 1).paragraphs[0], label)
    assert pleading.title_of(d) == ""


@pytest.mark.parametrize(
    "heading", ["RESPONSES TO SPECIAL INTERROGATORIES, SET ONE", "SPECIAL INTERROGATORIES, SET ONE"]
)
def test_a_bold_heading_below_the_caption_table_is_not_the_title(heading):
    d = docx.Document()
    t = d.add_table(rows=1, cols=2)
    t.cell(0, 1).paragraphs[0].add_run("Case No. EX-0001")
    _bold(d.add_paragraph(), heading)
    assert pleading.title_of(d) == ""
