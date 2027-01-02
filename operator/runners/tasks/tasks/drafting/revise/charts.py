"""A brief's tables: the caption apart from the charts, a chart's whole look
as comparable data, and schema-ordered writes.

A chart's look is more than its fill: the box and inner rules, the column
widths (the firm's 2:1, not equal), the cell margins, each cell's fill and
edges, its paragraphs' alignment (an amount column right-aligned) and
keep-with-next, and its text colour (white on a dark header). ``look`` reads
all of it. The CAPTION table (the first table, above the first heading) is
not a chart (``split``).

``put`` writes an element in its schema's order (CT_TblPr, CT_TcPr, CT_RPr):
Word refuses, or silently repairs, a ``tblBorders`` placed after ``tblLook``.
"""

from __future__ import annotations

import copy
from typing import Any

from .. import briefpage

_W = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
TBLPR = (
    "tblStyle", "tblpPr", "tblOverlap", "bidiVisual", "tblStyleRowBandSize", "tblStyleColBandSize", "tblW", "jc",
    "tblCellSpacing", "tblInd", "tblBorders", "shd", "tblLayout", "tblCellMar", "tblLook", "tblCaption",
    "tblDescription", "tblPrChange",
)  # fmt: skip
TCPR = (
    "cnfStyle", "tcW", "gridSpan", "hMerge", "vMerge", "tcBorders", "shd", "noWrap", "tcMar", "textDirection",
    "tcFitText", "vAlign", "hideMark", "headers", "cellIns", "cellDel", "cellMerge", "tcPrChange",
)  # fmt: skip


def put(parent: Any, tag: str, src: Any, order: tuple[str, ...]) -> None:
    """``src`` (a copy) as ``parent``'s ``tag`` child, in schema order; None removes it."""
    for old in parent.findall(f"{_W}{tag}"):
        parent.remove(old)
    if src is None:
        return
    later = {f"{_W}{t}" for t in order[order.index(tag) + 1 :]}
    el = copy.deepcopy(src)
    for child in parent:
        if child.tag in later:
            child.addprevious(el)
            return
    parent.append(el)


def split(doc: Any) -> tuple[Any | None, list[Any]]:
    """(the caption table, the charts) of a document."""
    cap = briefpage._caption_table(doc)
    charts = [t for t in doc.tables if cap is None or t._tbl is not cap]
    caption = next((t for t in doc.tables if cap is not None and t._tbl is cap), None)
    return caption, charts
