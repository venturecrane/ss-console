"""What a table cell says with its labels (for the independent read, result_verify.py).

A table's cell often holds a bare value: the amount alone, with its meaning in the column's heading and its subject in
the row's first cell. Read alone, "$1,200.00" is stated by any page that prints the number; read as its row and column
say it, "Valley Imaging | Billed: $1,200.00" is not stated by a page that shows $1,200.00 as paid. ``labels`` gives
each body paragraph that sits in a table cell those words, so a statement made from it carries them.

Only a PLAIN row is labelled: one with as many cells as the table's first row, where neither row holds a merged or
skipped column, a table of its own, or a tracked change to its layout. In a plain row a cell's column is its position,
so no width is ever worked out; any other row gets no label and is read as before (a figure missed, never a figure
under the wrong heading). A column's heading is its cell in the first row, and only when that cell holds no digit (a
first row of values is no heading). The row's label is its first cell that says a word (a leading number column is no
label), which has its column's heading alone; a row where no cell says a word gets no label. No name, heading or kind of table is typed in.

``rows`` gives each table row whole, as one text with its labels, for the checking agent (facts_tables.py): a cell's
value is judged with its row and columns.
"""

from __future__ import annotations

import bisect
import re
import zipfile
from dataclasses import dataclass
from io import BytesIO

from records_contract import wordxml

#: The longest label kept of one cell: a label is a few words, never a paragraph.
LABEL_MAX = 120
BODY = "word/document.xml"
#: What makes a row's columns something other than its cells in order: a merged or skipped column, a tracked change
#: to the layout (it keeps the old properties beside the new, or marks a cell or row as put in or taken out), a
#: table inside a cell, or a content control around cells.
_ODD = re.compile(r"<w:(?:gridSpan|gridBefore|gridAfter|hMerge|\w+Change|cellIns|cellDel|cellMerge|tbl|sdt)\b")
_ROW_MARK = re.compile(r"<w:trPr\b.*?<w:(?:ins|del)\b.*?</w:trPr>", re.S)  # a row put in or taken out, tracked


def _words(xml: str) -> str:
    return " ".join(wordxml.text_of(xml).split())[:LABEL_MAX]


def _plain(xml: str) -> bool:
    return not _ODD.search(xml) and not _ROW_MARK.search(xml)


def labels(data: bytes) -> dict[int, tuple[str, str]]:
    """Each table-cell body paragraph's number (as result_sweep ``paragraphs`` counts the body) to (its row's label,
    its column's heading), either empty; nothing for a paragraph outside a table, in a row that is not plain, or in
    a file that is no Word file."""
    try:
        with zipfile.ZipFile(BytesIO(data)) as z:
            xml = z.read(BODY).decode("utf-8", errors="replace")
    except (zipfile.BadZipFile, KeyError):
        return {}
    starts = [p.start for p in wordxml.spans(xml, "w:p")]  # a table's paragraphs are outermost ones too
    out: dict[int, tuple[str, str]] = {}
    for tbl in wordxml.spans(xml, "w:tbl"):
        rows = wordxml.spans(xml, "w:tr", tbl.start, tbl.end)
        if len(rows) < 2 or not _plain(xml[rows[0].start : rows[0].end]):
            continue
        top = [_words(xml[tc.start : tc.end]) for tc in wordxml.spans(xml, "w:tc", rows[0].start, rows[0].end)]
        head = ["" if re.search(r"\d", w) else w for w in top]
        for tr in rows[1:]:
            cells = wordxml.spans(xml, "w:tc", tr.start, tr.end)
            if len(cells) != len(head) or not _plain(xml[tr.start : tr.end]):
                continue
            said = [_words(xml[tc.start : tc.end]) for tc in cells]
            lead = next((i for i, w in enumerate(said) if re.search(r"[A-Za-z]{3}", w)), None)
            if lead is None:  # no cell of the row says a word: nothing to find on a page, so no label
                continue
            for i, tc in enumerate(cells):
                label = (said[lead] if i != lead else "", head[i])
                if not any(label):
                    continue
                for n in range(bisect.bisect_left(starts, tc.start), bisect.bisect_left(starts, tc.end)):
                    out[n + 1] = label
    return out


@dataclass(frozen=True)
class Row:
    """One body row of a table (numbered from 1, the heading row 1): the body paragraph numbers in it, and its text
    with its labels (:func:`rows`)."""

    table: int
    row: int
    paragraphs: tuple[int, ...]
    text: str
    #: The table's heading row: its words are the labels of the others, never a statement.
    heading: bool = False
    #: Each cell in order: its column's heading ("" where there is none or the row is not plain) and its body
    #: paragraph numbers.
    cells: tuple[tuple[str, tuple[int, ...]], ...] = ()
    #: The table's column headings, whole ("" for none).
    heads: tuple[str, ...] = ()
    #: The row is plain (:func:`labels`): its cells are its columns in order.
    plain: bool = False


def _full(xml: str) -> str:
    return " ".join(wordxml.text_of(xml).split())


def rows(data: bytes) -> list[Row]:
    """Every table row (a heading row marked ``heading``), as one text that carries its labels: in a plain row (as :func:`labels`
    reads it) each cell said under its column's heading, ``heading: value; ...``; in any other row its cells in
    order, ``a | b | c``, with the table's headings after it as ``(columns: ...)`` so no value is put under a
    heading by guess. A first row with a digit is no heading and is a row like the rest. Nothing for a file that is
    no Word file; a table inside a cell is read as its outer cell's text. A cell's text is whole (never cut at
    :data:`LABEL_MAX`, which bounds a label only)."""
    try:
        with zipfile.ZipFile(BytesIO(data)) as z:
            xml = z.read(BODY).decode("utf-8", errors="replace")
    except (zipfile.BadZipFile, KeyError):
        return []
    starts = [p.start for p in wordxml.spans(xml, "w:p")]
    out: list[Row] = []
    for t, tbl in enumerate(wordxml.spans(xml, "w:tbl"), 1):
        trs = wordxml.spans(xml, "w:tr", tbl.start, tbl.end)
        if not trs:
            continue
        top = [_full(xml[tc.start : tc.end]) for tc in wordxml.spans(xml, "w:tc", trs[0].start, trs[0].end)]
        heads = not any(re.search(r"\d", w) for w in top) and len(trs) > 1
        for r, tr in enumerate(trs, 1):
            cells = wordxml.spans(xml, "w:tc", tr.start, tr.end)
            said = [_full(xml[tc.start : tc.end]) for tc in cells]
            if not any(said):
                continue
            plain = (
                heads
                and len(said) == len(top)
                and _plain(xml[tr.start : tr.end])
                and _plain(xml[trs[0].start : trs[0].end])
            )
            if plain:
                text = "; ".join(f"{h}: {w}" if h else w for h, w in zip(top, said, strict=True) if w)
            else:
                text = " | ".join(w for w in said if w) + (
                    f" (columns: {' | '.join(w for w in top if w)})" if heads else ""
                )
            if heads and r == 1:
                text = " | ".join(w for w in said if w)

            def nums(a: int, b: int) -> tuple[int, ...]:
                return tuple(n + 1 for n in range(bisect.bisect_left(starts, a), bisect.bisect_left(starts, b)))

            own = tuple((top[i] if plain else "", nums(tc.start, tc.end)) for i, tc in enumerate(cells))
            out.append(Row(t, r, nums(tr.start, tr.end), text, heads and r == 1, own,
                           tuple(top) if heads else (), bool(plain)))  # fmt: skip
    return out


__all__ = ["Row", "labels", "rows"]
