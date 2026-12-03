"""A discovery response's page on plain paper, laid as the firm's filed form.

WHY (2026-12-02, a $0 diagnosis of every first draft). The renderer gave every
paragraph the class's double spacing (``format.layout.discovery_response``
``line_spacing: 2.0``, line 480 auto), the caption was a markdown table with an
empty header row, and the identification block a bordered grid: 8 of 8 renders.
The firm's filed responses are laid otherwise, and this module lays the
rendered file so, in code, with no firm-file key:

* the HEAD (the attorney block, the court lines, the caption, the
  identification block) single spaced, the court lines centred
  (``pleading._court_and_attachments``, the one centring routine);
* the CAPTION one row of two cells: the parties in the left cell, ruled at its
  bottom and right, the case number and the title stacked in the right;
* the IDENTIFICATION BLOCK as lines, "PROPOUNDING PARTY:<tab>value", one per
  line with a blank line between, never a table;
* the BODY (from below the identification block to the closing) at exactly 24
  point, nothing before or after, its prose justified;
* the CLOSING (the Dated line on: the signature, the verification, the proof
  of service) single spaced.

Runs only on plain paper (pleading paper sets every line to its own pitch,
``pleading.py``). ``check`` reads the same regions back; ``format_check`` runs
it in place of the class's spacing rules when the laid format says so (``KEY``).
"""

from __future__ import annotations

import copy
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from . import firm_frame

#: Set in the format the check reads (``base_lay.lay_out``): the page was laid here.
KEY = "response_page_by_code"
CLASS = "discovery_response"
BODY_PT = 24
#: Where the identification block's values start: 2.5 inches, in twips.
TAB_TWIPS = 3600
_LABEL_STYLE = "SMD Item Label"


def _is(el: Any, tag: str) -> bool:
    return isinstance(el.tag, str) and el.tag.endswith("}" + tag)


def _cells(tr: Any) -> list[Any]:
    from docx.oxml.ns import qn

    return tr.findall(qn("w:tc"))


def _paras(tc: Any) -> list[Any]:
    from docx.oxml.ns import qn

    return [p for p in tc.findall(qn("w:p")) if "".join(t.text or "" for t in p.iter(qn("w:t"))).strip()]


def _text(el: Any) -> str:
    from docx.oxml.ns import qn

    return "".join(t.text or "" for t in el.iter(qn("w:t")))


def _id_table(tbl: Any) -> bool:
    """A table whose every non-empty row is an identification line."""
    from docx.oxml.ns import qn

    rows = [" ".join(_text(tc) for tc in _cells(tr)).strip() for tr in tbl.findall(qn("w:tr"))]
    rows = [r for r in rows if r]
    return bool(rows) and all(firm_frame.ID_LINE.search(r) or firm_frame.SERVED_LINE.match(r) for r in rows)


def _edge(parent: Any, edge: str, val: str) -> None:
    from docx.oxml import OxmlElement
    from docx.oxml.ns import qn

    for old in parent.findall(qn(f"w:{edge}")):
        parent.remove(old)
    el = OxmlElement(f"w:{edge}")
    el.set(qn("w:val"), val)
    if val != "nil":
        for k, v in (("w:sz", "8"), ("w:space", "0"), ("w:color", "auto")):
            el.set(qn(k), v)
    parent.append(el)


def _caption(tbl: Any) -> bool:
    """The caption table as one row of two cells; False when it is not two columns."""
    from docx.oxml import OxmlElement
    from docx.oxml.ns import qn

    rows = tbl.findall(qn("w:tr"))
    if not rows or any(len(_cells(tr)) != 2 for tr in rows):
        return False
    left = [copy.deepcopy(p) for tr in rows for p in _paras(_cells(tr)[0])]
    right = [copy.deepcopy(p) for tr in rows for p in _paras(_cells(tr)[1])]
    keep = rows[0]
    for tr in rows[1:]:
        tbl.remove(tr)
    for tc, paras in zip(_cells(keep), (left, right)):
        for p in tc.findall(qn("w:p")):
            tc.remove(p)
        for k, p in enumerate(paras or [OxmlElement("w:p")]):
            if k:
                tc.append(OxmlElement("w:p"))  # a blank line between the case number and the title
            tc.append(p)
    pr = tbl.tblPr
    borders = pr.find(qn("w:tblBorders"))
    if borders is None:
        borders = OxmlElement("w:tblBorders")
        pr.append(borders)
    for edge in ("top", "left", "bottom", "right", "insideH", "insideV"):
        _edge(borders, edge, "nil")
    tc_pr = _cells(keep)[0].get_or_add_tcPr()
    tcb = tc_pr.find(qn("w:tcBorders"))
    if tcb is None:
        tcb = OxmlElement("w:tcBorders")
        tc_pr.append(tcb)
    for edge in ("bottom", "right"):
        _edge(tcb, edge, "single")
    return True


def _lines(tbl: Any) -> None:
    """The identification table as lines, "LABEL:<tab>value", a blank line between."""
    from docx.oxml import OxmlElement
    from docx.oxml.ns import qn

    first = True
    for tr in tbl.findall(qn("w:tr")):
        if not " ".join(_text(tc) for tc in _cells(tr)).strip():
            continue
        if not first:
            tbl.addprevious(OxmlElement("w:p"))
        first = False
        p = OxmlElement("w:p")
        ppr = p.get_or_add_pPr()
        tabs, tab = OxmlElement("w:tabs"), OxmlElement("w:tab")
        tab.set(qn("w:val"), "left")
        tab.set(qn("w:pos"), str(TAB_TWIPS))
        tabs.append(tab)
        ppr.append(tabs)
        for k, tc in enumerate(_cells(tr)):
            if k:
                r = OxmlElement("w:r")
                r.append(OxmlElement("w:tab"))
                p.append(r)
            for cp in _paras(tc):
                for r in cp.findall(qn("w:r")):
                    p.append(copy.deepcopy(r))
        tbl.addprevious(p)
    tbl.getparent().remove(tbl)


@dataclass
class Regions:
    head: list[Any] = field(default_factory=list)
    body: list[Any] = field(default_factory=list)
    closing: list[Any] = field(default_factory=list)


def regions(doc: Any) -> Regions | None:
    """The laid page's paragraphs by region; None with no caption table above
    the first heading (nothing here lays such a paper). The closing starts at
    the first "DATED"/"Respectfully"/"VERIFICATION"/service line after the last
    item label, never earlier: an answer that begins "Verification of the
    account was requested." is body."""
    from docx.table import Table
    from docx.text.paragraph import Paragraph

    out, where, caption = Regions(), "head", False
    for el in doc.element.body.iterchildren():
        if _is(el, "tbl"):
            if where == "head" and not caption:
                caption = True
                out.head += [p for c in Table(el, doc)._cells for p in c.paragraphs]
                continue
            (out.head if where == "head" else out.body).extend(p for c in Table(el, doc)._cells for p in c.paragraphs)
            continue
        if not _is(el, "p"):
            continue
        p = Paragraph(el, doc)
        text = p.text.strip().strip("*_ ")
        if where == "head":
            heading = p.style is not None and "Heading" in p.style.name
            if heading and not caption:
                return None
            ids = firm_frame.ID_LINE.search(text) or firm_frame.SERVED_LINE.match(text)
            if caption and text and not ids:
                where = "body"
        (out.head if where == "head" else out.body).append(p)
    if not caption:
        return None
    last = max((k for k, p in enumerate(out.body) if p.style is not None and p.style.name == _LABEL_STYLE), default=-1)
    cut = next((k for k, p in enumerate(out.body) if k > last and _closes(p)), len(out.body))
    out.body, out.closing = out.body[:cut], out.body[cut:]
    return out


#: A line that opens the closing: a whole-line "VERIFICATION", a dated line
#: ("Dated:", "DATED"), "Respectfully submitted". An answer that merely begins
#: with one of those words ("Verification of the account was requested.") is body.
_CLOSING_LINE = re.compile(r"(?i)^(?:verification:?|dated\s*(?:[:,].*)?|respectfully\s+submitted\b.*)$")


def _closes(p: Any) -> bool:
    """The closing's first line: ``_CLOSING_LINE``, or a service heading in a Heading style."""
    text = p.text.strip().strip("*_ ")
    heading = p.style is not None and "Heading" in p.style.name
    return bool(_CLOSING_LINE.match(text) or (heading and firm_frame.SERVICE.match(text)))


def _single(paras: list[Any]) -> None:
    from docx.enum.text import WD_LINE_SPACING
    from docx.shared import Pt

    for p in paras:
        pf = p.paragraph_format
        pf.space_before, pf.space_after = Pt(0), Pt(0)
        pf.line_spacing, pf.line_spacing_rule = 1.0, WD_LINE_SPACING.SINGLE


def _prose(p: Any) -> bool:
    """A paragraph of the body that is justified: not a heading, an item's
    label, a centred line or a line all in bold."""
    from docx.enum.text import WD_ALIGN_PARAGRAPH

    name = p.style.name if p.style is not None else ""
    runs = [r for r in p.runs if r.text.strip()]
    return (
        bool(runs)
        and "Heading" not in name
        and name != _LABEL_STYLE
        and p.alignment != WD_ALIGN_PARAGRAPH.CENTER
        and not all(r.bold for r in runs)
    )


def apply(path: Path) -> list[str]:
    """Lay the rendered response at ``path`` as the firm's filed form, in place;
    what was laid, or [] when the paper has no caption table to lay from."""
    import docx
    from docx.enum.text import WD_ALIGN_PARAGRAPH
    from docx.shared import Pt

    from .pleading import _court_and_attachments

    doc = docx.Document(str(path))
    tables = [el for el in doc.element.body.iterchildren() if _is(el, "tbl")]
    if not tables or regions(doc) is None:
        return []
    said = ["the caption laid as one row"] if _caption(tables[0]) else []
    after = tables[1] if len(tables) > 1 else None
    if after is not None and _id_table(after):
        between = []
        el = tables[0].getnext()
        while el is not None and el is not after:
            between.append(el)
            el = el.getnext()
        if all(_is(e, "p") and not _text(e).strip() for e in between):
            _lines(after)
            said.append("the identification block laid as lines")
    _court_and_attachments(doc)
    got = regions(doc)
    if got is None:
        return []
    _single(got.head + got.closing)
    for p in got.body:
        pf = p.paragraph_format
        pf.space_before, pf.space_after = Pt(0), Pt(0)
        pf.line_spacing = Pt(BODY_PT)
        if _prose(p):
            p.alignment = WD_ALIGN_PARAGRAPH.JUSTIFY
    doc.save(str(path))
    return [*said, f"the head and closing single spaced, the body at exactly {BODY_PT} point"]


def check(doc: Any) -> list[str]:
    """The laid page read back (a render defect, never a repair)."""
    from docx.enum.text import WD_ALIGN_PARAGRAPH, WD_LINE_SPACING
    from docx.shared import Pt

    got = regions(doc)
    if got is None:
        return ["response page: no caption table above the first heading"]
    out: list[str] = []

    def single(p: Any) -> bool:
        pf = p.paragraph_format
        return pf.line_spacing in (None, 1.0) and (pf.space_after or Pt(0)) == Pt(0)

    bad = [p for p in got.head + got.closing if p.text.strip() and not single(p)]
    if bad:
        out.append(f"response page: {len(bad)} head or closing line(s) not single spaced: {bad[0].text[:30]!r}")
    pf_of = [p.paragraph_format for p in got.body if p.text.strip()]
    if any(pf.line_spacing != Pt(BODY_PT) or pf.line_spacing_rule != WD_LINE_SPACING.EXACTLY for pf in pf_of):
        out.append(f"response page: body paragraph(s) not exactly {BODY_PT} point")
    if [p for p in got.body if _prose(p) and p.alignment != WD_ALIGN_PARAGRAPH.JUSTIFY]:
        out.append("response page: body paragraph(s) not justified")
    tables = [el for el in doc.element.body.iterchildren() if _is(el, "tbl")]
    if any(_id_table(t) for t in tables[1:2]):
        out.append("response page: the identification block is a table")
    from . import pleading

    if not pleading.title_of(doc):
        out.append("response page: the caption prints no title")
    return out


__all__ = ["BODY_PT", "CLASS", "KEY", "Regions", "apply", "check", "regions"]
