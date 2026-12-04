"""A letter's letterhead: where it is, what it prints, and keeping it in place.

``find`` returns the letterhead of an open python-docx Document: the page-one
header's paragraphs and tables, then a table that opens the body or the
paragraphs above the date. ``print_of`` is what it prints as canonical bytes
(the ``fingerprint`` method: paragraph and run properties, text with runs of
one look joined, revision-session ids dropped; each image by the sha256 of
its bytes), with where it sits left out. ``anchor_in`` is its left edge
measured from the page edge, in twips: the left margin plus a paragraph's
left indent or a table's indent, a floating table's ``tblpX`` (from the page,
or from the margin), an anchored picture's offset.

``hold`` keeps it in place when a conformer changes the page margins: every
element is shifted by exactly minus the change (a paragraph's ``w:ind``, a
table's ``w:tblInd``, a floating table's ``tblpX``/``tblpY``), so
``anchor_in`` and ``print_of`` are unchanged. It never touches a table's or a
cell's width, a picture or a run, and never scales: a letterhead it cannot
hold that way (a centred table the change moves, a table sized as a share of
the page, a picture placed from the margin) raises ``Unplaced`` with a reason
code, before anything is changed.
"""

from __future__ import annotations

import copy
import hashlib
import json
from dataclasses import dataclass, field
from typing import Any

from . import blocks as blocks_mod, fingerprint, letter

_W = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
_WP = "{http://schemas.openxmlformats.org/drawingml/2006/wordprocessingDrawing}"
_R = "{http://schemas.openxmlformats.org/officeDocument/2006/relationships}"
#: Where a picture's horizontal position is measured from that a margin change does not move.
_FIXED_H = {"page", "leftMargin"}
_FIXED_V = {"page", "topMargin", "paragraph", "line"}
#: twips per inch.
TWIPS = 1440


class Unplaced(Exception):
    """The letterhead cannot be measured or held where it is: ``code`` says why."""

    def __init__(self, code: str) -> None:
        super().__init__(code)
        self.code = code


@dataclass(frozen=True)
class Margins:
    """A section's page margins, in twips."""

    top: int
    right: int
    bottom: int
    left: int


@dataclass
class Piece:
    """One top-level element of the letterhead and the package part holding it."""

    el: Any
    part: Any
    where: str


@dataclass
class Letterhead:
    """``place``: ``header``, ``body_table``, ``body_paragraphs`` or ``none``."""

    place: str
    pieces: list[Piece] = field(default_factory=list)
    page_width: int = 0


def _sect(doc: Any) -> Any:
    return doc.sections[0]._sectPr


def margins_of(doc: Any) -> Margins:
    m = _sect(doc).find(f"{_W}pgMar")
    get = (lambda k: 0) if m is None else (lambda k: int(m.get(f"{_W}{k}", "0")))
    return Margins(get("top"), get("right"), get("bottom"), get("left"))


def set_margins(doc: Any, m: Margins) -> None:
    """Write ``m`` as the first section's page margins (``hold`` does not)."""
    pg = _sect(doc).get_or_add_pgMar()
    for k in ("top", "right", "bottom", "left"):
        pg.set(f"{_W}{k}", str(getattr(m, k)))


def _has_content(el: Any) -> bool:
    if any((t.text or "").strip() for t in el.iter(f"{_W}t")):
        return True
    return next(el.iter(f"{_W}drawing", f"{_W}pict"), None) is not None


def _page_width(doc: Any) -> int:
    sz = _sect(doc).find(f"{_W}pgSz")
    return 12240 if sz is None else int(sz.get(f"{_W}w", "12240"))


def find(doc: Any, agreed: Any = None) -> Letterhead:
    """The letterhead of ``doc`` (module docstring); over the date, the
    lines ``letter.letterhead_lines`` names against what the firm's letters
    agree on (``agreed``, a ``letter_agreement.Agreed``)."""
    pieces: list[Piece] = []
    hdr = letter.page_one_header(doc.sections[0])
    if hdr is not None:
        pieces += [
            Piece(el, hdr.part, "header") for el in hdr._element.iterchildren() if _is_box(el) and _has_content(el)
        ]
    body = [el for el in doc.element.body.iterchildren() if _is_box(el) and _has_content(el)]
    place = "header" if pieces else "none"
    if body and body[0].tag == f"{_W}tbl":
        pieces.append(Piece(body[0], doc.part, "body"))
        place = "body_table" if place == "none" else place
    elif not pieces:
        # Only with no header letterhead are the lines over the date the
        # letterhead; delivery words and a legend there never are.
        above = _above_date(body, agreed)
        pieces += [Piece(el, doc.part, "body") for el in above]
        place = "body_paragraphs" if above else place
    return Letterhead(place, pieces, _page_width(doc))


def _is_box(el: Any) -> bool:
    return el.tag in (f"{_W}p", f"{_W}tbl")


def _above_date(body: list[Any], agreed: Any) -> list[Any]:
    for k, el in enumerate(body):
        if el.tag == f"{_W}p" and letter.is_date(blocks_mod._own_text(el)):
            paras = [x for x in body[:k] if x.tag == f"{_W}p"]
            return [paras[n] for n in letter.letterhead_lines([blocks_mod._own_text(x) for x in paras], agreed)]
    return []


# --- what it prints ------------------------------------------------------------------


def _images(piece: Piece) -> list[str]:
    out = []
    for el in piece.el.iter():
        tag = el.tag if isinstance(el.tag, str) else ""
        if tag.endswith("}blip") or tag.endswith("}imagedata"):
            rid = el.get(f"{_R}embed") or el.get(f"{_R}id")
            blob = piece.part.related_parts[rid].blob if rid in piece.part.rels else b""
            out.append(hashlib.sha256(blob).hexdigest())
    return out


def _unplaced_copy(el: Any) -> Any:
    """A copy of ``el`` with where it sits removed (what ``hold`` changes)."""
    c = copy.deepcopy(el)
    if c.tag == f"{_W}p":
        ind = c.find(f"{_W}pPr/{_W}ind")
        for k in ("left", "start", "right", "end"):
            if ind is not None and f"{_W}{k}" in ind.attrib:
                del ind.attrib[f"{_W}{k}"]
        if ind is not None and not ind.attrib:
            ind.getparent().remove(ind)
        return c
    pr = c.find(f"{_W}tblPr")
    if pr is not None:
        for gone in pr.findall(f"{_W}tblInd"):
            pr.remove(gone)
        fl = pr.find(f"{_W}tblpPr")
        for k in ("tblpX", "tblpY"):
            if fl is not None and f"{_W}{k}" in fl.attrib:
                del fl.attrib[f"{_W}{k}"]
    return c


def _print_piece(piece: Piece) -> list[Any]:
    c = _unplaced_copy(piece.el)
    if c.tag == f"{_W}p":
        shape: list[Any] = fingerprint.paragraph(c)
    else:
        rows = [fingerprint._row(tr) for tr in c.iterchildren(f"{_W}tr")]
        shape = [fingerprint._props(c.find(f"{_W}tblPr")), fingerprint._props(c.find(f"{_W}tblGrid")), rows]
    return [piece.where, shape, _images(piece)]


def print_of(lh: Letterhead) -> bytes:
    """What the letterhead prints, as canonical bytes; where it sits is left out."""
    return json.dumps([lh.place, [_print_piece(p) for p in lh.pieces]], sort_keys=True).encode()


# --- where it sits ---------------------------------------------------------------------


def _styles(doc: Any) -> blocks_mod._Styles:
    return blocks_mod._Styles.of(doc.styles.element)


def _attr(el: Any, names: tuple[str, ...]) -> tuple[str, int] | None:
    for n in names:
        v = None if el is None else el.get(f"{_W}{n}")
        if v is not None:
            return n, int(v)
    return None


def _ind(p: Any, st: blocks_mod._Styles, names: tuple[str, ...]) -> int:
    """A paragraph's effective indent on one side: direct, else its style chain."""
    got = _attr(p.find(f"{_W}pPr/{_W}ind"), names)
    if got is not None:
        return got[1]
    ps = p.find(f"{_W}pPr/{_W}pStyle")
    sid = st.default_para if ps is None else ps.get(f"{_W}val")
    for s in st.chain(sid):
        got = _attr(s.find(f"{_W}pPr/{_W}ind"), names)
        if got is not None:
            return got[1]
    return 0


_LEFT, _RIGHT = ("left", "start"), ("right", "end")


def _anchors(p: Any) -> list[Any]:
    return list(p.iter(f"{_WP}anchor"))


def _anchor_x(a: Any, m: Margins) -> int:
    ph = a.find(f"{_WP}positionH")
    off = None if ph is None else ph.find(f"{_WP}posOffset")
    if ph is None or off is None:
        raise Unplaced("picture_aligned")
    x = int(off.text or "0") // 635
    return x if ph.get("relativeFrom") in _FIXED_H else m.left + x


def _table_x(tbl: Any, m: Margins, width: int, st: blocks_mod._Styles) -> int:
    pr = tbl.find(f"{_W}tblPr")
    fl = None if pr is None else pr.find(f"{_W}tblpPr")
    if fl is not None:
        if fl.get(f"{_W}tblpXSpec"):
            raise Unplaced("table_aligned")
        x = int(fl.get(f"{_W}tblpX", "0"))
        return x if fl.get(f"{_W}horzAnchor") == "page" else m.left + x
    jc = _table_jc(pr)
    if jc in ("center", "right", "end"):
        w = _tbl_w(pr)
        free = width - m.left - m.right - w
        return m.left + (free // 2 if jc == "center" else free)
    return m.left + _tbl_ind(tbl, st)


def _table_jc(pr: Any) -> str:
    jc = None if pr is None else pr.find(f"{_W}jc")
    return "left" if jc is None else jc.get(f"{_W}val", "left")


def _tbl_w(pr: Any) -> int:
    w = None if pr is None else pr.find(f"{_W}tblW")
    if w is None or w.get(f"{_W}type", "dxa") != "dxa":
        raise Unplaced("table_width_share")
    return int(w.get(f"{_W}w", "0"))


def _tbl_ind(tbl: Any, st: blocks_mod._Styles) -> int:
    pr = tbl.find(f"{_W}tblPr")
    ind = None if pr is None else pr.find(f"{_W}tblInd")
    if ind is None:
        ts = None if pr is None else pr.find(f"{_W}tblStyle")
        for s in st.chain(None if ts is None else ts.get(f"{_W}val")):
            ind = s.find(f"{_W}tblPr/{_W}tblInd")
            if ind is not None:
                break
    if ind is None:
        return 0
    if ind.get(f"{_W}type", "dxa") not in ("dxa", "nil"):
        raise Unplaced("table_indent_share")
    return int(ind.get(f"{_W}w", "0"))


def _para_edges(p: Any, m: Margins, st: blocks_mod._Styles) -> list[int]:
    fr = p.find(f"{_W}pPr/{_W}framePr")
    if fr is not None:
        x = int(fr.get(f"{_W}x", "0"))
        return [x if fr.get(f"{_W}hAnchor") == "page" else m.left + x]
    edges = [_anchor_x(a, m) for a in _anchors(p)]
    text = any((t.text or "").strip() for t in p.iter(f"{_W}t")) or next(p.iter(f"{_WP}inline"), None) is not None
    return edges + ([m.left + _ind(p, st, _LEFT)] if text else [])


def edges(doc: Any, lh: Letterhead) -> list[int]:
    """Each letterhead element's left edge from the page edge, in twips."""
    m, st = margins_of(doc), _styles(doc)
    out: list[int] = []
    for piece in lh.pieces:
        el = piece.el
        out += _para_edges(el, m, st) if el.tag == f"{_W}p" else [_table_x(el, m, lh.page_width, st)]
    return out


def anchor_in(doc: Any, lh: Letterhead) -> int | None:
    """The letterhead's left edge from the page edge in twips; None when there is none."""
    found = edges(doc, lh)
    return min(found) if found else None


# --- holding it in place ---------------------------------------------------------------


def _set_ind(p: Any, names: tuple[str, ...], value: int) -> None:
    ind = p.get_or_add_pPr().get_or_add_ind()
    got = _attr(ind, names)
    ind.set(f"{_W}{got[0] if got else names[0]}", str(value))


def _para_plan(p: Any, d: Margins, st: blocks_mod._Styles) -> list[Any]:
    fr = p.find(f"{_W}pPr/{_W}framePr")
    if fr is not None:
        if fr.get(f"{_W}hAnchor") != "page" and d.left:
            raise Unplaced("frame_from_margin")
        return []
    if p.find(f"{_W}pPr/{_W}numPr") is not None:
        raise Unplaced("numbered_paragraph")
    for a in _anchors(p):
        ph, pv = a.find(f"{_WP}positionH"), a.find(f"{_WP}positionV")
        if d.left and (ph is None or ph.get("relativeFrom") not in _FIXED_H):
            raise Unplaced("picture_from_margin")
        if d.top and (pv is None or pv.get("relativeFrom") not in _FIXED_V):
            raise Unplaced("picture_from_margin")
    out = []
    if d.left:
        out.append(lambda v=_ind(p, st, _LEFT) - d.left: _set_ind(p, _LEFT, v))
    if d.right:
        out.append(lambda v=_ind(p, st, _RIGHT) - d.right: _set_ind(p, _RIGHT, v))
    return out


def _floating_plan(fl: Any, d: Margins) -> list[Any]:
    out = []
    for axis, delta, anchor in (("X", d.left, "horzAnchor"), ("Y", d.top, "vertAnchor")):
        if not delta or fl.get(f"{_W}{anchor}") == "page":
            continue
        if fl.get(f"{_W}tblp{axis}Spec"):
            raise Unplaced("table_aligned")
        v = int(fl.get(f"{_W}tblp{axis}", "0")) - delta
        out.append(lambda k=f"{_W}tblp{axis}", v=v: fl.set(k, str(v)))
    return out


def _table_plan(tbl: Any, d: Margins, st: blocks_mod._Styles) -> list[Any]:
    pr = tbl.tblPr
    fl = pr.find(f"{_W}tblpPr")
    if fl is not None:
        return _floating_plan(fl, d)
    jc = _table_jc(pr)
    if (jc == "center" and d.left != d.right) or (jc in ("right", "end") and d.right):
        raise Unplaced("table_centred")
    if jc != "left" or not d.left:
        return []
    w = pr.find(f"{_W}tblW")
    if w is not None and w.get(f"{_W}type") == "pct":
        raise Unplaced("table_width_share")
    v = _tbl_ind(tbl, st) - d.left
    return [lambda: _set_tbl_ind(pr, v)]


def _set_tbl_ind(pr: Any, v: int) -> None:
    ind = pr.find(f"{_W}tblInd")
    if ind is None:
        ind = pr.makeelement(f"{_W}tblInd", {})
        after = [pr.find(f"{_W}{k}") for k in ("tblStyle", "tblpPr", "tblOverlap", "bidiVisual", "tblStyleRowBandSize")]
        after += [pr.find(f"{_W}{k}") for k in ("tblStyleColBandSize", "tblW", "jc", "tblCellSpacing")]
        last = [a for a in after if a is not None]
        if last:
            last[-1].addnext(ind)
        else:
            pr.insert(0, ind)
    ind.set(f"{_W}w", str(v))
    ind.set(f"{_W}type", "dxa")


def hold(doc: Any, before: Margins, after: Margins) -> Letterhead:
    """Shift the letterhead by minus the margin change so ``anchor_in`` stays
    put; ``Unplaced`` (nothing changed) when it cannot be held that way."""
    lh = find(doc)
    d = Margins(after.top - before.top, after.right - before.right, 0, after.left - before.left)
    if not (d.top or d.right or d.left):
        return lh
    st = _styles(doc)
    plan: list[Any] = []
    for piece in lh.pieces:
        el = piece.el
        plan += _para_plan(el, d, st) if el.tag == f"{_W}p" else _table_plan(el, d, st)
    for step in plan:
        step()
    return lh


__all__ = ["Letterhead", "Margins", "Unplaced", "anchor_in", "edges", "find", "hold", "margins_of", "print_of"]
