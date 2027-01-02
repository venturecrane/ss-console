"""The chronology's Word-file reader on marks a real Word file carries, and the proof an update moved nothing.

``table.spans`` once skipped past a closing tag when the next tag starting with the same name came after it
(found 2026-12-07 by the revisions builder): the body's last paragraph before ``<w:pgMar>`` was lost, and a
cell's two paragraphs with a proofing mark between them read as one run-together line. A firm chronology
whose two-line header cell carries such a mark then had no header code could find, and its update was
refused. ``update._prove`` also compared its output with two slices of the very text the output was built
from, a check that could never fail; it now compares everything outside the rows, found again."""

from __future__ import annotations


from packs.law_ca.chronology import table

SIGNED = '<w:p><w:r><w:t xml:space="preserve">/s/ Jane Roe, paralegal</w:t></w:r></w:p>'
SECTION = '<w:sectPr><w:pgSz w:w="12240" w:h="15840"/><w:pgMar w:top="1440" w:right="1440"/></w:sectPr>'


def _cell(*lines: str) -> str:
    """A cell of one paragraph per line, with Word's proofing mark between them as Word writes it."""
    paras = [f"<w:p><w:r><w:t>{line}</w:t></w:r></w:p>" for line in lines]
    return "<w:tc><w:tcPr/>" + '<w:proofErr w:type="spellEnd"/>'.join(paras) + "</w:tc>"


def test_the_last_paragraph_before_the_page_settings_is_an_element() -> None:
    assert len(table.spans(SIGNED + SECTION, "w:p")) == 1


def test_a_cell_of_two_lines_with_a_proofing_mark_reads_as_two_lines() -> None:
    assert table.text_of(_cell("Date of", "Service")) == "Date of\nService"
