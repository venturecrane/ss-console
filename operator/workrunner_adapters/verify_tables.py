"""What a table cell says with its labels (for the independent read, result_verify.py).

A table's cell often holds a bare value: the amount alone, with its meaning in the column's heading and its subject in
the row's first cell. Read alone, "$1,200.00" is stated by any page that prints the number; read as its row and column
say it, "Valley Imaging | Billed: $1,200.00" is not stated by a page that shows $1,200.00 as paid. ``labels`` gives
each body paragraph that sits in a table cell those words, so a statement made from it carries them.

A column's heading is its cell in the table's first row, and only when that cell holds no digit (a first row of
values is no heading). The row's label is its first cell that says a word (a leading
number column is no label), which has its column's heading alone. A cell in the first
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


_BEFORE = re.compile(r'<w:gridBefore\s+w:val="(\d+)"')


def _words(xml: str) -> str:
    """A cell's label: the words of its first paragraph (a table nested in it is not its label)."""
    first = wordxml.spans(xml, "w:p")[:1]
    return " ".join(wordxml.runs_text(xml[first[0].start : first[0].end]).split())[:LABEL_MAX] if first else ""


_CONTENT = re.compile(r"<w:(?:p|tbl|sdt)[ >/]")


def _own(xml: str) -> str:
    """A cell's own properties: what comes before its first paragraph, table or content control, so a nested
    table's properties are never read as the cell's (a cell's ``w:tcPr`` may be empty or missing)."""
    first = _CONTENT.search(xml)
    return xml[: first.start() if first else len(xml)]


def labels(data: bytes) -> dict[int, tuple[str, str]]:
    """Each table-cell body paragraph's number (as result_sweep ``paragraphs`` counts the body) to (its row's label,
    its column's heading), either empty; nothing for a paragraph outside a table, in a cell that holds a table of its
    own, or in a file that is no Word file."""
    try:
        with zipfile.ZipFile(BytesIO(data)) as z:
            xml = z.read(BODY).decode("utf-8", errors="replace")
    except (zipfile.BadZipFile, KeyError):
        return {}
    starts = [p.start for p in wordxml.spans(xml, "w:p")]  # a table's paragraphs are outermost ones too
    out: dict[int, tuple[str, str]] = {}
    for tbl in wordxml.spans(xml, "w:tbl"):
        rows: list[list[tuple[int, wordxml.Span]]] = []
        for tr in wordxml.spans(xml, "w:tr", tbl.start, tbl.end):
            cells: list[tuple[int, wordxml.Span]] = []
            tcs = wordxml.spans(xml, "w:tc", tr.start, tr.end)
            skipped = _BEFORE.search(xml, tr.start, tcs[0].start if tcs else tr.end)  # columns left empty before
            at = int(skipped.group(1)) if skipped else 0
            for tc in tcs:
                wide = _SPAN.search(_own(xml[tc.start : tc.end]))
                cells.append((at, tc))
                at += int(wide.group(1)) if wide else 1
            rows.append(cells)
        if len(rows) < 2 or not rows[0]:
            continue
        head = {at: w for at, tc in rows[0] if (w := _words(xml[tc.start : tc.end])) and not re.search(r"\d", w)}
        for cells in rows[1:]:
            first = ""  # the row's label: its first cell that says a word, and only in a row that starts at column 0
            for _at, tc in cells if cells and cells[0][0] == 0 else []:
                first = _words(xml[tc.start : tc.end])
                if re.search(r"[A-Za-z]{3}", first):
                    break
            lead = next((i for i, (_a, tc) in enumerate(cells) if _words(xml[tc.start : tc.end]) == first), 0)
            for i, (at, tc) in enumerate(cells):
                label = ((first if i != lead else ""), head.get(at, ""))
                if not any(label) or "<w:tbl" in xml[tc.start : tc.end]:
                    continue
                for n in range(bisect.bisect_left(starts, tc.start), bisect.bisect_left(starts, tc.end)):
                    out[n + 1] = label
    return out


__all__ = ["labels"]
