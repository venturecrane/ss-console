"""A firm's own chart as a base (``firmbase``): the pleadings and parties chart's plan.

A firm's chart is tables, not prose: a title, perhaps a notice and a line or two, then
one or more tables, often with no heading and no plain paragraph at all (the firm's
"chart of representation" is a title over one table). The memo plan reads roles from
headings and refuses a file with no plain paragraph, so a chart gets its own adoption;
the draft is then laid by the memo plan's fill (``memo_base.fill``), whose slots this
plan makes:

* the front, everything above the first table or styled heading: its first line the
  title, the rest the chart's lines; a bold notice line is taken out, never
  filled with SMD's words (``NOTICE_LEFT_EMPTY``);
* one chart per column count (``body.chart<n>``): the header row, a body row and the
  last row, each cell's look kept, as the memo and brief plans keep a chart;
* the lines between and under the tables by role: a styled or all-bold short line a
  heading, a list line an item, the rest a paragraph. A chart with no heading of its
  own takes its title line's look for one, and one with no plain line takes the look
  of its first chart's first body cell; the notes say which (``heading_source``,
  ``paragraph_source``);
* every word of the firm's becomes a marked place, a picture goes, and the words in
  the headers and footers go, because those name the matter (``clean_package``).

A file with Operator lineage is refused unless an accepted save of exactly these bytes
is recorded, as every plan refuses one (``firmbase.may_adopt``).

The format check reads the font from the file: one family throughout, the attorney's;
the chart's sizes are the firm's own, so no size is checked (``font_fails``).
"""

from __future__ import annotations

import copy
import io
import re
from typing import Any

from lxml import etree

from .. import firmbase
from ..firmbase import FirmBase
from ..firmbase.base import W, is_blank
from .brief_base import _chart_slots, _flags, _to_slot, unfit
from .brief_base import checked_format as _brief_checked_format
from .memo_base import _TYPED_BULLET, _library, _resolved, _defaults
from .revise import layout as lay

CLS = "pleadings_chart"
HEADING_MAX = 120
#: The notes saying where a role the firm's chart lacks took its look from.
HEADING_FROM_TITLE = "heading_source: the chart's title line"
PARAGRAPH_FROM_CELL = "paragraph_source: the chart's first body cell"
NOTICE_LEFT_EMPTY = "notice_left_empty: the firm's notice line is not printed"


def _role(doc: Any, el: Any) -> str:
    """A body line's role: ``h<n>``, ``item``, ``p``, or "" for a typed bullet."""
    from docx.text.paragraph import Paragraph

    p = Paragraph(el, doc)
    level = lay.heading_level(p)
    if level:
        return f"h{level}"
    if len(p.text.strip()) <= HEADING_MAX and _flags(p, "bold") and not _flags(p, "italic"):
        return "h1"
    if el.find(f"{W}pPr/{W}numPr") is not None or (p.style is not None and p.style.name.startswith("List")):
        return "item"
    return "" if _TYPED_BULLET.match(p.text) else "p"


def _columns(tbl: Any) -> int:
    grid = tbl.find(f"{W}tblGrid")
    return len(grid.findall(f"{W}gridCol")) if grid is not None else 0


def _split(doc: Any, kids: list[Any]) -> int:
    """Where the front ends: the first table, or the first line a style calls a heading."""
    from docx.text.paragraph import Paragraph

    for i, el in enumerate(kids):
        if el.tag == f"{W}tbl" or (el.tag == f"{W}p" and lay.heading_level(Paragraph(el, doc))):
            return i
    raise unfit("the firm's chart has no table")


def _front(doc: Any, front: list[Any], notes: list[str]) -> Any:
    """Marks the front; returns its title paragraph. A bold line under the title
    (a notice) is taken out: the chart prints no notice of SMD's, and the firm's
    own words are not kept in a base (every word becomes a marked place), so that
    place is left empty (:data:`NOTICE_LEFT_EMPTY`)."""
    from docx.text.paragraph import Paragraph

    title = None
    for el in front:
        if el.tag != f"{W}p":
            continue
        if is_blank(el):
            for run in [r for r in el.findall(f"{W}r") if r.find(f"{W}drawing") is not None]:
                el.remove(run)
            continue
        if title is not None and _flags(Paragraph(el, doc), "bold"):
            el.getparent().remove(el)
            if NOTICE_LEFT_EMPTY not in notes:
                notes.append(NOTICE_LEFT_EMPTY)
            continue
        slot = "front.title" if title is None else "front.meta"
        if title is None:
            title = copy.deepcopy(el)
        _to_slot(el, slot)
    if title is None:
        raise unfit("the firm's chart has no title above its first table")
    return title


def _read_zone(doc: Any, zone: list[Any]) -> tuple[list[tuple[str, Any]], dict[int, tuple[Any, Any]]]:
    """(each body line with its role, one (chart, blank under it) per column count)."""
    paras: list[tuple[str, Any]] = []
    charts: dict[int, tuple[Any, Any]] = {}
    for i, el in enumerate(zone):
        if el.tag == f"{W}tbl":
            n = _columns(el)
            if n and n not in charts and len(el.findall(f"{W}tr")) >= 2:
                charts[n] = (el, zone[i + 1] if i + 1 < len(zone) and is_blank(zone[i + 1]) else None)
        elif el.tag == f"{W}p" and not is_blank(el) and el.find(f"{W}pPr/{W}sectPr") is None:
            role = _role(doc, el)
            if role:
                paras.append((role, el))
    if not charts:
        raise unfit("the firm's chart has no table of a header row and a body row")
    return paras, charts


def _first_body_cell(tbl: Any) -> Any:
    rows = tbl.findall(f"{W}tr")
    cell = rows[1].find(f"{W}tc") if len(rows) > 1 else None
    p = cell.find(f"{W}p") if cell is not None else None
    if p is None:
        raise unfit("the firm's chart has no body cell to take a paragraph's look from")
    return copy.deepcopy(p)


def _missing_roles(
    paras: list[tuple[str, Any]], title: Any, charts: dict[int, tuple[Any, Any]]
) -> tuple[list[tuple[str, Any]], list[str]]:
    """The heading and the paragraph the draft needs, borrowed when the chart has none."""
    roles = {r for r, _ in paras}
    out, notes = list(paras), []
    if not any(r.startswith("h") for r in roles):
        out.append(("h1", title))
        notes.append(HEADING_FROM_TITLE)
    if "p" not in roles:
        first = charts[min(charts)][0]
        out.append(("p", _first_body_cell(first)))
        notes.append(PARAGRAPH_FROM_CELL)
    return out, notes


def adopt(blob: bytes, source: firmbase.Source) -> tuple[bytes, list[str]]:
    """(the firm's chart as a base, notes)."""
    import docx

    if not firmbase.may_adopt(blob, source):
        raise unfit("the file is the Operator's own and no accepted save is recorded for it")
    doc = docx.Document(io.BytesIO(blob))
    body = doc.element.body
    kids = list(body)
    if not kids or kids[-1].tag != f"{W}sectPr":
        raise unfit("the firm's chart has no section properties at its end")
    first = _split(doc, kids[:-1])
    zone = kids[first:-1]
    paras, charts = _read_zone(doc, zone)
    front_notes: list[str] = []
    title = _front(doc, kids[:first], front_notes)
    paras, notes = _missing_roles(paras, title, charts)
    notes = [*front_notes, *notes]
    keep, more = _library(paras)
    for n, (tbl, _blank) in charts.items():
        _chart_slots(tbl, n)
    placed = [x for t, sp in charts.values() for x in (t, sp) if x is not None]
    for el in zone:
        if el.tag in (f"{W}p", f"{W}tbl") and el not in {*keep, *placed}:
            body.remove(el)
    # The charts first, then one line of each role, all before the section properties.
    end = kids[-1]
    for el in [*placed, *keep]:
        end.addprevious(el)
    _require_blank(body)
    data = etree.tostring(doc.element, xml_declaration=True, encoding="UTF-8", standalone=True)
    return firmbase.clean_package(blob, data, stories=True), [*notes, *more]


def _require_blank(body: Any) -> None:
    for t in body.iter(f"{W}t"):
        if (t.text or "").strip() and not re.fullmatch(r"\[\[[a-z0-9.]+\]\]", t.text or ""):
            raise unfit("a word of the firm's chart survived the blanking")
    if next(body.iter(f"{W}drawing", f"{W}pict", f"{W}instrText"), None) is not None:
        raise unfit("a picture or a field of the firm's chart survived the blanking")


# ---- the format check -------------------------------------------------------------------
def font_fails(doc: Any, font: str) -> list[str]:
    """Every run, the tables' too, in the one family; the sizes are the firm's chart's."""
    defaults = _defaults(doc)
    paras = [*doc.paragraphs, *(p for t in doc.tables for c in t._cells for p in c.paragraphs)]
    bad = sum(1 for p in paras for r in p.runs if r.text.strip() and _resolved(r, p, defaults)[0] != font)
    return [f"font: {bad} run(s) are not {font}"] if bad else []


def checked_format(fmt: dict[str, Any], cls: str, base: FirmBase) -> dict[str, Any]:
    """``fmt`` as the format check reads a chart on its base: the family from the file."""
    out = _brief_checked_format(fmt, cls, base)
    out["font_from_base"] = lambda doc: font_fails(doc, str(fmt["font"]))
    return out


__all__ = ["CLS", "HEADING_FROM_TITLE", "PARAGRAPH_FROM_CELL", "adopt", "checked_format", "font_fails"]
