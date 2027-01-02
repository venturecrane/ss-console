"""The chronology's table in a Word file, read and written by code with the standard library only.

The pack may not import python-docx, and code owns what the table says: every row's citation, its marks,
and on an update every row the firm already has. So the table is handled as the Word file's own text:
``word/document.xml`` is cut into tables, rows and cells by their tags, a row code writes is a copy of a
row the document already has (its properties and its first run's formatting kept, its words replaced),
and every other byte of the file stays as it was. A row the document already has is never rewritten: its
bytes are carried over whole, which is what lets update.py prove it unchanged.
"""

from __future__ import annotations

import html

from records_contract.wordxml import DOCUMENT, Span, WordError, first, outside_unchanged, spans, text_of, with_xml
from records_contract.wordxml import read_xml as _read_xml

#: The Word reader's own names, read through here by the chronology's update and checks (wordxml.py is their
#: one home, shared with a revision of a delivered document).
__all__ = [
    "DOCUMENT",
    "Span",
    "TableError",
    "cell_with",
    "cells_of",
    "make_row",
    "outside_unchanged",
    "read_xml",
    "spans",
    "text_of",
    "with_xml",
]


class TableError(WordError):
    """The Word file has no table code can write into, or a row it cannot copy."""


def cells_of(row_xml: str) -> list[str]:
    return [text_of(row_xml[c.start : c.end]) for c in spans(row_xml, "w:tc")]


def cell_with(cell_xml: str, text: str) -> str:
    """A copy of a cell with ``text`` as its words: its properties, its first paragraph's and run's kept."""
    open_end = cell_xml.index(">") + 1
    tc_pr = first(cell_xml, "w:tcPr")
    para = first(cell_xml, "w:p")
    p_pr = first(para, "w:pPr")
    r_pr = first(first(para, "w:r"), "w:rPr")
    body = []
    for line in text.split("\n") if text else [""]:
        run = f'<w:r>{r_pr}<w:t xml:space="preserve">{html.escape(line, quote=False)}</w:t></w:r>' if line else ""
        body.append(f"<w:p>{p_pr}{run}</w:p>")
    return cell_xml[:open_end] + tc_pr + "".join(body) + "</w:tc>"


def make_row(template: str, cells: list[str]) -> str:
    """A new row shaped as ``template`` (a row of the same table) holding ``cells``."""
    found = spans(template, "w:tc")
    if len(found) != len(cells):
        raise TableError(f"the row to copy has {len(found)} cells, the new row {len(cells)}")
    head = template[: found[0].start]
    tail = template[found[-1].end :]
    middle = "".join(cell_with(template[c.start : c.end], text) for c, text in zip(found, cells, strict=True))
    return head + middle + tail


def read_xml(docx: bytes) -> str:
    """The Word file's document.xml; TableError when it is not a readable Word file, as the chronology catches."""
    try:
        return _read_xml(docx)
    except WordError as exc:
        raise TableError(str(exc)) from exc
