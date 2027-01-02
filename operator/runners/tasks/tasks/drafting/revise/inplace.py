"""The revision made IN the filed Word file: his bytes, only the asked-for
elements changed.

A revision never re-renders the brief. The filed .docx is opened and edited
in place, so everything the attorney accepted and no ask names (his styles
and their names, his chart's colours, widths, margins and alignment, his
caption, his paper, his numbering) is the same XML afterwards, byte for byte
in meaning:

* CONTENT: the filed body reads as markdown blocks in order (one
  block per non-empty paragraph or table). The edited markdown is diffed
  against those blocks; an unchanged block keeps its element untouched, a
  changed one has its runs replaced inside the SAME paragraph (its pPr and
  its first run's rPr kept), a new one is a clone of the paragraph it
  replaces or of the nearest sibling of its role (heading, body, list,
  table), and a removed one is removed.
* LAYOUT: each formatting key (``layout_keys.LAYOUT_KEYS``) edits only the
  elements it names (body or heading paragraphs, the charts, the caption,
  the first page, the signature lines, the lettered subparts), every element
  in its schema's order.

``Edit`` records each top-level element it touched with the leaves that edit
may change, so ``prove`` holds the result to them (``xmlproof``): inside a
touched element only those leaves, every other element and every other part of
the package (styles, numbering, section properties, headers, footers) the filed
XML, rsid noise aside; anything else is ``revise_layout_lost``.
"""

from __future__ import annotations

import copy
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from .. import briefpage, frontpage
from . import charts, filed as filed_mod, layout as lay, xmlproof
from .xmlproof import Allow

_W = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"


@dataclass
class Edit:
    """The filed document, open, and what this revision touched in it."""

    doc: Any
    #: Each changed top-level element and the leaves its edit may change. Held
    #: as elements, never as id()s: an lxml proxy lives only while referenced,
    #: so an id is reused.
    allowed: dict[Any, list[Any]] = field(default_factory=dict)
    #: The top-level elements an edit made.
    added: set[Any] = field(default_factory=set)
    removed: int = 0
    said: list[str] = field(default_factory=list)

    def top(self, el: Any) -> Any:
        body = self.doc.element.body
        while el.getparent() is not None and el.getparent() is not body:
            el = el.getparent()
        return el

    def mark(self, el: Any, may_change: Any) -> None:
        self.allowed.setdefault(self.top(el), []).append(may_change)


def open_filed(path: Path) -> Edit:
    import docx

    return Edit(docx.Document(str(path)))


# ---- layout ---------------------------------------------------------------------------
def _paras_for(ed: Edit, key: str) -> list[Any]:
    doc = ed.doc
    if key in ("line_spacing", "line_spacing_pt"):
        held = {id(p._p) for p in briefpage.signature_lines(doc)}
        return [p for p in filed_mod.body_paragraphs(doc) if id(p._p) not in held]
    return [p for p in doc.paragraphs if p.text.strip() and lay.heading_level(p)]


def _spacing(ed: Edit, key: str, v: Any) -> None:
    from docx.enum.text import WD_LINE_SPACING
    from docx.shared import Pt

    for p in _paras_for(ed, key):
        pf = p.paragraph_format
        if key.endswith("space_before_pt"):
            pf.space_before = Pt(float(v))
        elif key.endswith("space_after_pt"):
            pf.space_after = Pt(float(v))
        elif key.endswith("_pt"):
            pf.line_spacing_rule, pf.line_spacing = WD_LINE_SPACING.EXACTLY, Pt(float(v))
        else:
            pf.line_spacing = float(v)
        ed.mark(p._p, Allow.SPACING)


def _shade(cell: Any, fill: str) -> None:
    from docx.oxml import parse_xml

    ns = 'xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"'
    charts.put(
        cell._tc.get_or_add_tcPr(),
        "shd",
        parse_xml(f'<w:shd {ns} w:val="clear" w:color="auto" w:fill="{fill}"/>'),
        charts.TCPR,
    )


_TABLE_LEAVES = {
    "table_font_pt": Allow.CHART_FONT,
    "table_header_fill": Allow.CHART_FILL,
    "table_total_fill": Allow.CHART_FILL,
    "table_border_pt": Allow.CHART_BORDERS,
}


def _tables(ed: Edit, key: str, v: Any) -> None:
    from docx.oxml import parse_xml
    from docx.shared import Pt
    from smokeball_connector.docx_classes import is_total_row

    _cap, tables = charts.split(ed.doc)
    for t in tables:
        rows = list(t.rows)
        if key == "table_font_pt":
            for c in t._cells:
                for p in c.paragraphs:
                    for r in p.runs:
                        r.font.size = Pt(float(v))
        elif key == "table_header_fill" and rows:
            for c in rows[0].cells:
                _shade(c, str(v).upper())
        elif key == "table_total_fill":
            for row in rows[1:]:
                if is_total_row([row.cells[0].text]):
                    for c in row.cells:
                        _shade(c, str(v).upper())
        elif key == "table_border_pt":
            sz = round(float(v) * 8)
            ns = 'xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"'
            edges = "".join(f'<w:{e} w:val="single" w:sz="{sz}" w:space="0" w:color="auto"/>' for e in _EDGES)
            charts.put(
                t._tbl.tblPr, "tblBorders", parse_xml(f"<w:tblBorders {ns}>{edges}</w:tblBorders>"), charts.TBLPR
            )
        ed.mark(t._tbl, _TABLE_LEAVES[key])


_EDGES = ("top", "left", "bottom", "right", "insideH", "insideV")
_TCB = ("top", "start", "left", "bottom", "end", "right", "insideH", "insideV", "tl2br", "tr2bl")
_TBLB = ("top", "start", "left", "bottom", "end", "right", "insideH", "insideV")


def _bottom(parent: Any, order: tuple[str, ...], rule: Any) -> None:
    """``rule`` as ``parent``'s bottom edge, or none; a single rule it already
    has stays exactly as filed."""
    have = parent.find(f"{_W}bottom")
    if rule is not None and have is not None and have.get(f"{_W}val") == "single":
        return
    charts.put(parent, "bottom", rule, order)


def _rule_filed(tbl: Any) -> Any:
    """The rule the caption already carries, so an ask about where it ends
    keeps his weight and colour: its last row's, else the table's, else the
    renderer's own."""
    from docx.oxml import parse_xml

    last = tbl.findall(f"{_W}tr")[-1].findall(f"{_W}tc")
    pr = tbl.tblPr
    for parent in [*[tc.find(f"{_W}tcPr/{_W}tcBorders") for tc in last], pr.find(f"{_W}tblBorders")]:
        b = parent.find(f"{_W}bottom") if parent is not None else None
        if b is not None and b.get(f"{_W}val") == "single":
            return copy.deepcopy(b)
    ns = 'xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"'
    return parse_xml(f'<w:bottom {ns} w:val="single" w:sz="8" w:space="0" w:color="auto"/>')


def _caption_rule(ed: Edit, v: Any) -> None:
    """The rule under the caption: the whole width (``True``), the left cell
    only (``"left"``, ending at the vertical line), or none."""
    from docx.oxml import OxmlElement

    tbl = briefpage._caption_table(ed.doc)
    if tbl is None:
        return
    rule = _rule_filed(tbl)
    pr = tbl.tblPr
    borders = pr.find(f"{_W}tblBorders")
    if borders is None and v is True:
        charts.put(pr, "tblBorders", OxmlElement("w:tblBorders"), charts.TBLPR)
        borders = pr.find(f"{_W}tblBorders")
    if borders is not None:
        _bottom(borders, _TBLB, rule if v is True else None)
    rows = tbl.findall(f"{_W}tr")
    for n, tc in enumerate(rows[-1].findall(f"{_W}tc")):
        tc_pr = tc.find(f"{_W}tcPr")
        tcb = tc_pr.find(f"{_W}tcBorders") if tc_pr is not None else None
        if tcb is None and not (v == "left" and n == 0):
            continue
        if tc_pr is None:
            tc_pr = OxmlElement("w:tcPr")
            tc.insert(0, tc_pr)
        if tcb is None:
            charts.put(tc_pr, "tcBorders", OxmlElement("w:tcBorders"), charts.TCPR)
            tcb = tc_pr.find(f"{_W}tcBorders")
        _bottom(tcb, _TCB, rule if v == "left" and n == 0 else None)
    ed.mark(tbl, Allow.caption_rule(len(rows) - 1))


def _signature(ed: Edit, key: str, v: Any) -> None:
    doc = ed.doc
    blk = briefpage._block(doc)
    if key == "signature_single_spaced":
        if v:
            lines = briefpage.signature_lines(doc)
            briefpage._single(lines)
            for p in lines:
                ed.mark(p._p, Allow.SPACING)
        return
    was = list(doc.element.body)
    if blk is not None and key == "signature_date_beside" and v and blk[1] >= 0:
        for p in blk[0][blk[1] : blk[2] + 4]:
            ed.mark(p._p, Allow.ANYWHERE)
        briefpage._move_date(*blk)
    if blk is not None and key == "signature_gap_lines" and blk[1] == -1:
        briefpage._gap(blk[0], blk[2], int(v))
        ed.mark(blk[0][blk[2]]._p, Allow.ANYWHERE)
    now = list(doc.element.body)
    ed.added.update(set(now) - set(was))
    ed.removed += len(set(was) - set(now))


def _front(ed: Edit, key: str, v: Any) -> None:
    from docx.oxml import OxmlElement

    doc = ed.doc
    if key == "caption_rule_below":
        _caption_rule(ed, v)
        return
    if key == "front_single_spaced" and v:
        paras = briefpage.front_paragraphs(doc)
        briefpage._single(paras)
        for p in paras:
            ed.mark(p._p, Allow.SPACING)
        return
    if key.startswith("signature"):
        _signature(ed, key, v)
        return
    paras, table = frontpage._front(doc)
    at = {
        "front_attorney_gap_lines": next((i for i, p in enumerate(paras) if frontpage._FOR.match(p.text)), None),
        "front_court_gap_lines": frontpage._court_at(paras),
        "front_caption_gap_lines": len(paras) if table is not None else None,
    }.get(key)
    if at is None:
        return
    anchor: Any = paras[at]._p if at < len(paras) else table
    if anchor is None:
        return
    have = frontpage._blanks_before(paras, at)
    for _ in range(have - int(v)):
        gone = anchor.getprevious()
        gone.getparent().remove(gone)
        ed.removed += 1
    for _ in range(int(v) - have):
        blank = OxmlElement("w:p")
        prev = anchor.getprevious()
        ppr = prev.find(f"{_W}pPr") if prev is not None and prev.tag == f"{_W}p" else None
        if ppr is not None:
            blank.append(copy.deepcopy(ppr))
        anchor.addprevious(blank)
        ed.added.add(blank)


#: A lettered subpart's left indent and nothing else in its paragraph.
_INDENT = re.compile(r"^p/pPr\[0\](/ind\[0\]@?)?$")


def _subparts(ed: Edit, v: Any) -> None:
    from docx.shared import Inches

    from .. import subparts

    for p in subparts.lettered(ed.doc.paragraphs):
        p.paragraph_format.left_indent = Inches(float(v))
        ed.mark(p._p, _INDENT)


def edit_layout(ed: Edit, layout: dict[str, Any]) -> None:
    """Each asked layout key made on the filed elements it names."""
    for key, v in layout.items():
        if key == "subpart_indent_in":
            _subparts(ed, v)
        elif key in lay.FRONT_KEYS:
            _front(ed, key, v)
        elif key.startswith("table_"):
            _tables(ed, key, v)
        else:
            _spacing(ed, key, v)


# ---- the proof --------------------------------------------------------------------------
def snapshot(ed: Edit) -> dict[Any, str]:
    """Every top-level body element as filed, in order, before any edit."""
    return {el: xmlproof.canon(el).decode("utf-8") for el in ed.doc.element.body}
