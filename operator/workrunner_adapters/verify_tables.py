"""What a table cell says with its labels (for the independent read, result_verify.py).

A table's cell often holds a bare value: the amount alone, with its meaning in the column's heading and its subject in
the row's first cell. Read alone, "$1,200.00" is stated by any page that prints the number; read as its row and column
say it, "Valley Imaging | Billed: $1,200.00" is not stated by a page that shows $1,200.00 as paid. ``labels`` gives
each body paragraph that sits in a table cell those words, so a statement made from it carries them.

A column's heading is its cell in the table's first row, and only when that cell holds no digit (a first row of
values is no heading). The row's label is its first cell, which has its column's heading alone. A cell in the first
row is its own words. No name, heading or kind of table is typed in.
"""

from __future__ import annotations

import bisect
import re
import zipfile
from io import BytesIO

from packs.law_ca import wordxml

#: The longest label kept of one cell: a label is a few words, never a paragraph.
LABEL_MAX = 120
_SPAN = re.compile(r'<w:gridSpan\s+w:val="(\d+)"')
BODY = "word/document.xml"


def _words(xml: str) -> str:
    return " ".join(wordxml.text_of(xml).split())[:LABEL_MAX]


def labels(data: bytes) -> dict[int, str]:
    """Each table-cell body paragraph's number (as result_sweep ``paragraphs`` counts the body) to its row label and
    column heading, joined ``row | column``; nothing for a paragraph outside a table or a file that is no Word file."""
    try:
        with zipfile.ZipFile(BytesIO(data)) as z:
            xml = z.read(BODY).decode("utf-8", errors="replace")
    except (zipfile.BadZipFile, KeyError):
        return {}
    starts = [p.start for p in wordxml.spans(xml, "w:p")]  # a table's paragraphs are outermost ones too
    out: dict[int, str] = {}
    for tbl in wordxml.spans(xml, "w:tbl"):
        rows: list[list[tuple[int, wordxml.Span]]] = []
        for tr in wordxml.spans(xml, "w:tr", tbl.start, tbl.end):
            at, cells = 0, []
            for tc in wordxml.spans(xml, "w:tc", tr.start, tr.end):
                wide = _SPAN.search(xml, tc.start, tc.end)
                cells.append((at, tc))
                at += int(wide.group(1)) if wide else 1
            rows.append(cells)
        if len(rows) < 2 or not rows[0]:
            continue
        head = {at: w for at, tc in rows[0] if (w := _words(xml[tc.start : tc.end])) and not re.search(r"\d", w)}
        for cells in rows[1:]:
            first = _words(xml[cells[0][1].start : cells[0][1].end]) if cells else ""
            for i, (at, tc) in enumerate(cells):
                label = " | ".join(x for x in ((first if i else ""), head.get(at, "")) if x)
                if not label:
                    continue
                for n in range(bisect.bisect_left(starts, tc.start), bisect.bisect_left(starts, tc.end)):
                    out[n + 1] = label
    return out


__all__ = ["labels"]
