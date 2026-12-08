"""The chronology's Word-file reader on marks a real Word file carries, and the proof an update moved nothing.

``table.spans`` once skipped past a closing tag when the next tag starting with the same name came after it
(found 2026-12-07 by the revisions builder): the body's last paragraph before ``<w:pgMar>`` was lost, and a
cell's two paragraphs with a proofing mark between them read as one run-together line. A firm chronology
whose two-line header cell carries such a mark then had no header code could find, and its update was
refused. ``update._prove`` also compared its output with two slices of the very text the output was built
from, a check that could never fail; it now compares everything outside the rows, found again."""

from __future__ import annotations

from typing import Any

import pytest

from packs.law_ca.chronology import paper, table, update

COLUMNS = ["Date of Service", "Provider", "Summary", "Source"]
SIGNED = '<w:p><w:r><w:t xml:space="preserve">/s/ Jane Roe, paralegal</w:t></w:r></w:p>'
SECTION = '<w:sectPr><w:pgSz w:w="12240" w:h="15840"/><w:pgMar w:top="1440" w:right="1440"/></w:sectPr>'


def _cell(*lines: str) -> str:
    """A cell of one paragraph per line, with Word's proofing mark between them as Word writes it."""
    paras = [f"<w:p><w:r><w:t>{line}</w:t></w:r></w:p>" for line in lines]
    return "<w:tc><w:tcPr/>" + '<w:proofErr w:type="spellEnd"/>'.join(paras) + "</w:tc>"


def _row(*cells: str) -> str:
    return "<w:tr>" + "".join(cells) + "</w:tr>"


def _firm_chronology() -> tuple[bytes, str]:
    """A chronology as a firm's Word file holds it: a header whose first cell is two lines, two rows, then
    the signature paragraph and the section's page settings."""
    header = _row(_cell("Date of", "Service"), _cell("Provider"), _cell("Summary"), _cell("Source"))
    rows = [
        _row(_cell("01/02/2024"), _cell("Dr. A"), _cell("first visit"), _cell("Ex. 1 p. 1")),
        _row(_cell("03/04/2024"), _cell("Dr. B"), _cell("second visit"), _cell("Ex. 1 p. 2")),
    ]
    tbl = "<w:tbl><w:tblPr/><w:tblGrid/>" + header + "".join(rows) + "</w:tbl>"
    xml = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"><w:body>'
        f"<w:p><w:r><w:t>Medical Chronology</w:t></w:r></w:p>{tbl}{SIGNED}{SECTION}</w:body></w:document>"
    )
    return table.with_xml(paper.docx([("title", "x")]), xml), xml


NEW: list[dict[str, Any]] = [
    {"date": "2024-02-01", "cells": ["02/01/2024", "Dr. C", "between", ""]},
    {"date": "2024-05-01", "cells": ["05/01/2024", "Dr. D", "after", ""]},
]


def test_the_last_paragraph_before_the_page_settings_is_an_element() -> None:
    assert len(table.spans(SIGNED + SECTION, "w:p")) == 1


def test_a_cell_of_two_lines_with_a_proofing_mark_reads_as_two_lines() -> None:
    assert table.text_of(_cell("Date of", "Service")) == "Date of\nService"


def test_an_update_of_a_firm_file_with_such_marks_inserts_in_date_order_and_keeps_the_rest() -> None:
    docx, xml = _firm_chronology()
    out = table.read_xml(update.insert(docx, COLUMNS, 0, NEW))
    dates = [table.cells_of(r)[0] for r in table.find(out, COLUMNS).data()]
    assert dates == ["01/02/2024", "02/01/2024", "03/04/2024", "05/01/2024"]
    end = xml.index("</w:tbl>")
    assert out.endswith(xml[end:])  # the signature paragraph and the page settings, byte for byte
    assert out.startswith(xml[: xml.index("<w:tr>", xml.index("<w:tr>") + 1)])  # all before the old rows


def test_a_change_outside_the_rows_fails_the_proof() -> None:
    """Bytes that land after the rows (here, a paragraph inside the table after its last row) are outside
    what an update may change; the old check passed them, because the old text still ended the output."""
    docx, xml = _firm_chronology()
    found = table.find(xml, COLUMNS)
    before = found.data()
    made = [table.make_row(before[-1], r["cells"]) for r in NEW]
    out = table.replace_data(found, [*before, *made])
    stray = out.replace("</w:tbl>", "<w:p><w:r><w:t>added</w:t></w:r></w:p></w:tbl>", 1)
    with pytest.raises(update.Unchanged):
        update._prove(xml, found, stray, COLUMNS, before, before)
    update._prove(xml, found, out, COLUMNS, before, before)  # the untouched output passes
