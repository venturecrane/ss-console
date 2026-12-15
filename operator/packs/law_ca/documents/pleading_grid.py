"""Pleading paper's frame comes from the firm's own finished papers, so every line of text sits on its number.

WHY (2026-12-14). A served discovery set on pleading paper showed about 25 lines of text a page beside 28 margin
numbers, the last numbers under the footer. Measured, numbers only: the frame it was made on numbered its margin
in a header text box at 455 exact then 480 auto, its body inherited Normal at 480 auto (Word lays that at 27.6
point for 12 point type), document defaults 276 auto, margins top 720, bottom 994, footer 432. The firm's own
finished pleadings: body 480 exact, defaults 240 exact, numbers 480 exact throughout, margins top 1440, bottom
720, footer 180, the first body paragraph 200 before with the number box offset to match. The law pack's writer
(format_apply.py) brings the firm's paragraph formatting and styles across, so the body follows the firm's, but
it never touched the frame: the section's margins, the header's numbers and where the box sits. Every kind laid
on pleading paper had it.

DESIGN, ON WHAT RENDERS (third pass, after two reviews of #4650). A first version rewrote each paragraph by
rule (auto to exact, single to half a pitch) and invented formatting the firm never uses; a second copied the
firm's document defaults and Normal style and judged "the firm's format" from every paragraph of every example,
so an unheld kind came out single spaced and a 480 auto body passed beside a plain-paper brief. Both inferred the
firm's format from style settings and pooled examples instead of measuring what renders. Now every spacing here
is a paragraph's EFFECTIVE line (its own, then its style chain, then the defaults: format_check.layout_of):

- THE GRID comes only from examples that give one. Its number pitch and count come from the numbered header box
  (or, for Word's own line numbering, which numbers each text line where it falls and never drifts, from the
  body). The BODY PITCH is the dominant effective spacing of the example's non-empty text paragraphs, and it must
  equal the number pitch, exact (the measured firm: 480 exact). Examples that give different grids: the most of
  them, a tie the first in the job's order. ``firm_spacing``: every (style, line, rule) a non-empty text paragraph
  takes in a grid-giving example, nothing from any other example and nothing from an empty paragraph.
- ``lay`` copies the section frame from that example: every section's page size and margins (the example's
  section of the same place, else its last) and each numbered box's numbers, height and anchor (DrawingML
  position and extent, a VML fallback's style), the anchor moved by however much the draft's first text line
  starts lower or higher than the example's (its space before), so the box keeps the firm's relation to it. It never touches the document defaults or any style. On each
  non-empty body text paragraph with no picture, whose effective spacing is not the body pitch and is not what a
  non-empty paragraph of the same style takes in a grid example (a firm's single spaced quotation stays single),
  it writes the body pitch as the paragraph's own line, exact, its space before and after kept.
- ``check``, per section and on effective spacing: every non-empty body text paragraph is at the body pitch or as
  a non-empty paragraph of its style is in a grid example; the box's first number sits on the first text line
  (its top against the top margin plus that paragraph's space before, where the anchor says where it is); the
  box carries the grid's count at its pitch; the last number fits above the footer. Whether a paragraph's other
  formatting is the firm's is format_strict.py's question, on the kinds it holds; this module asks none.

NEVER A GUESSED GRID. Examples that draw their numbers in a box and give no grid hold the job at its library step,
before any paid run (``library_holds``, ``UNKNOWN``); a drafted frame drawn in a box with no grid of the firm's is
held by the format check, its finding naming ``UNKNOWN``.

The standard library only, as format_check.py; every part is read through its guarded reader.
"""

from __future__ import annotations

import copy
import io
import re
import zipfile
from collections import Counter
from collections.abc import Iterable
from dataclasses import dataclass, field, replace

from xml.etree import ElementTree  # nosemgrep: python.lang.security.use-defused-xml.use-defused-xml

from packs.law_ca.documents import format_check as fc

#: A document on pleading paper whose grid no stocked example of the firm's gives: held, nothing guessed.
UNKNOWN = "pleading_grid_unknown"
DOC = "word/document.xml"
STYLES = "word/styles.xml"
RELS = "word/_rels/document.xml.rels"
_W = fc.W
_WP = "{http://schemas.openxmlformats.org/drawingml/2006/wordprocessingDrawing}"
_R = "{http://schemas.openxmlformats.org/officeDocument/2006/relationships}"
_PKG = "{http://schemas.openxmlformats.org/package/2006/relationships}"
_V = "{urn:schemas-microsoft-com:vml}"
_HEADER = re.compile(r"^word/header\d*\.xml$")
#: The fewest numbers that make a header's numbered box pleading paper (26 and 28 line papers are usual).
MIN_NUMBERS = 20
#: Word's Letter page height, for a section that names no page size.
LETTER_H = 15840
#: Twentieths of a point the box's first number may sit off the first text line (a point).
_SLACK = 20
_MARGINS = ("top", "bottom", "left", "right", "header", "footer")
#: The section properties a copied pgSz or pgMar goes after, in the schema's order.
_SECT_BEFORE = ("headerReference", "footerReference", "footnotePr", "endnotePr", "type")


@dataclass(frozen=True)
class Grid:
    """A firm's pleading paper as its own finished papers lay it, every length in twentieths of a point."""

    pitch: int  # the margin numbers' line, exact
    lines: int  # how many numbers a page carries
    margins: tuple[tuple[str, int], ...]  # the example's last section's pgMar, by name
    page_h: int
    numbering: str  # "box" (numbers in a header) or "lnNumType" (Word's line numbering)
    #: The example the frame is copied from, and every (style, line, rule) a non-empty text paragraph takes in a
    #: grid-giving example.
    source: bytes = field(default=b"", compare=False, hash=False, repr=False)
    firm_spacing: frozenset[tuple[str, str, str]] = field(default=frozenset(), compare=False, hash=False, repr=False)


@dataclass
class _File:
    parts: zipfile.ZipFile
    raw: dict[str, bytes]
    roots: dict[str, ElementTree.Element]
    styles: fc.Styles


def _open(data: bytes) -> _File | None:
    try:
        parts = zipfile.ZipFile(io.BytesIO(data))
        names = parts.namelist()
    except (zipfile.BadZipFile, OSError, ValueError):
        return None
    raw: dict[str, bytes] = {}
    roots: dict[str, ElementTree.Element] = {}
    for name in [DOC, STYLES, RELS, *sorted(n for n in names if _HEADER.match(n))]:
        got = fc.part(parts, name)
        root = fc.parse(got)
        if got is None or root is None:
            if name == DOC:
                return None
            continue
        raw[name], roots[name] = got, root
    return _File(parts, raw, roots, fc.styles_of(roots.get(STYLES)))


def _headers(f: _File) -> list[str]:
    return [n for n in f.roots if _HEADER.match(n)]


# -- reading --------------------------------------------------------------------------------------------------


def _int(value: str | None) -> int | None:
    return int(value) if value is not None and value.lstrip("-").isdigit() else None


def _text(p: ElementTree.Element) -> list[str]:
    """A paragraph's text cut at its line breaks."""
    out, cur = [], []
    for el in p.iter():
        if el.tag == f"{_W}t":
            cur.append(el.text or "")
        elif el.tag in (f"{_W}br", f"{_W}cr"):
            out.append("".join(cur))
            cur = []
    out.append("".join(cur))
    return out


@dataclass(frozen=True)
class _Box:
    content: ElementTree.Element  # the w:txbxContent
    paras: tuple[ElementTree.Element, ...]  # the paragraphs carrying the numbers
    count: int
    holder: ElementTree.Element | None  # the wp:anchor, or the VML shape, that places it
    vml: bool


def _parents(root: ElementTree.Element) -> dict[int, ElementTree.Element]:
    return {id(child): parent for parent in root.iter() for child in parent}


def _boxes(root: ElementTree.Element) -> list[_Box]:
    """Each text box of a header part whose lines read 1, 2, 3 ... N, N at least MIN_NUMBERS."""
    parents = _parents(root)
    found: list[_Box] = []
    for content in root.iter(f"{_W}txbxContent"):
        paras = list(content.iter(f"{_W}p"))
        nums = [t.strip() for p in paras for t in _text(p) if t.strip()]
        if len(nums) < MIN_NUMBERS or nums != [str(n) for n in range(1, len(nums) + 1)]:
            continue
        holder, vml, at = None, False, parents.get(id(content))
        while at is not None and holder is None:
            if at.tag == f"{_WP}anchor":
                holder = at
            elif at.tag.startswith(_V) and at.tag != f"{_V}textbox":
                holder, vml = at, True
            at = parents.get(id(at))
        carrying = tuple(p for p in paras if any(t.strip() for t in _text(p)))
        found.append(_Box(content, carrying, len(nums), holder, vml))
    return found


def _box_top(box: _Box, top_margin: int) -> int | None:
    """The box's top in twips from the page's top, when a DrawingML anchor says where it is."""
    pos = box.holder.find(f"{_WP}positionV") if box.holder is not None and not box.vml else None
    off = pos.find(f"{_WP}posOffset") if pos is not None else None
    if pos is None or off is None or _int(off.text) is None:
        return None
    twips = round(int(off.text or "0") / 635)  # 12700 EMU a point, 20 twips a point
    where = pos.get("relativeFrom")
    if where in ("page", "topMargin"):
        return twips
    return top_margin + twips if where == "margin" else None


def _sections(root: ElementTree.Element) -> list[tuple[ElementTree.Element, list[ElementTree.Element]]]:
    """Each section's properties with its body paragraphs (tables included, none inside a text box), in order."""
    body = root.find(f"{_W}body")
    if body is None:
        return []
    boxed = {id(p) for c in body.iter(f"{_W}txbxContent") for p in c.iter(f"{_W}p")}
    out: list[tuple[ElementTree.Element, list[ElementTree.Element]]] = []
    current: list[ElementTree.Element] = []
    for p in body.iter(f"{_W}p"):
        if id(p) in boxed:
            continue
        current.append(p)
        ends = p.find(f"{_W}pPr/{_W}sectPr")
        if ends is not None:
            out.append((ends, current))
            current = []
    last = body.find(f"{_W}sectPr")
    if last is not None:
        out.append((last, current))
    return out


def _page(sect: ElementTree.Element) -> tuple[tuple[tuple[str, int], ...], int] | None:
    """A section's margins (the four, and the header and footer distances it sets) and page height (Word's
    Letter when it names none), or None when it does not give the four margins."""
    mar = sect.find(f"{_W}pgMar")
    if mar is None:
        return None
    size = sect.find(f"{_W}pgSz")
    height = _int(size.get(f"{_W}h")) if size is not None else LETTER_H
    margins = tuple((n, _int(mar.get(f"{_W}{n}"))) for n in _MARGINS)
    if height is None or any(v is None for n, v in margins if n in _MARGINS[:4]):
        return None
    return tuple((n, abs(v)) for n, v in margins if v is not None), height


def _numbering(f: _File) -> tuple[str, list[_Box]] | None:
    """How the file numbers its margin: ("box", its boxes) or ("lnNumType", []); None when it does not."""
    boxes = [b for name in _headers(f) for b in _boxes(f.roots[name])]
    if boxes:
        return "box", boxes
    if any(s.find(f"{_W}lnNumType") is not None for s, _ps in _sections(f.roots[DOC])):
        return "lnNumType", []
    return None


def _shape(p: ElementTree.Element, styles: fc.Styles) -> tuple[str, str, str]:
    """(style, line, rule) as Word resolves a paragraph's spacing."""
    layout = fc.layout_of(p, styles)
    return fc._para_style(p, styles) or "", layout["line"], layout["lineRule"]


def _exact_line(p: ElementTree.Element, styles: fc.Styles) -> int | None:
    _s, line, rule = _shape(p, styles)
    return _int(line) if rule == "exact" else None


def _pictured(p: ElementTree.Element) -> bool:
    return p.find(f".//{_W}drawing") is not None or p.find(f".//{_W}pict") is not None


def _texts(paras: list[ElementTree.Element]) -> list[ElementTree.Element]:
    """The non-empty text paragraphs: words, and no picture."""
    return [p for p in paras if "".join(_text(p)).strip() and not _pictured(p)]


def _all_texts(f: _File) -> list[ElementTree.Element]:
    return [p for _s, ps in _sections(f.roots[DOC]) for p in _texts(ps)]


def on_pleading_paper(data: bytes) -> bool:
    """Whether a Word file numbers its margin (a numbered header box, or Word's line numbering)."""
    f = _open(data)
    return f is not None and _numbering(f) is not None


def drawn(data: bytes) -> bool:
    """Whether a Word file numbers its margin in a drawn box, whose numbers keep their own pitch whatever the
    text's: a text line off that pitch drifts off its number."""
    f = _open(data)
    numbered = _numbering(f) if f is not None else None
    return numbered is not None and numbered[0] == "box"


def grid_of(data: bytes) -> Grid | None:
    """The grid a firm's finished paper gives, or None: not pleading paper, or its body does not run at its
    numbers' pitch."""
    f = _open(data)
    numbered = _numbering(f) if f is not None else None
    sections = _sections(f.roots[DOC]) if f is not None else []
    page = _page(sections[-1][0]) if sections else None
    if f is None or numbered is None or page is None:
        return None
    margins, height = page
    form, boxes = numbered
    shapes = [_shape(p, f.styles) for p in _all_texts(f)]
    body = fc.majority(Counter((line, rule) for _s, line, rule in shapes))
    if body is None or body[1] != "exact" or (_int(body[0]) or 0) < 2:
        return None
    pitch = int(body[0])
    if form == "box":
        if {_exact_line(p, f.styles) for b in boxes for p in b.paras} != {pitch} or len({b.count for b in boxes}) != 1:
            return None
        lines = boxes[0].count
    else:
        lines = (height - dict(margins)["top"] - dict(margins)["bottom"]) // pitch
    if dict(margins)["top"] + lines * pitch > height - dict(margins)["bottom"]:
        return None
    return Grid(pitch, lines, margins, height, form, source=data, firm_spacing=frozenset(shapes))


def firm_grid(examples: Iterable[bytes]) -> Grid | None:
    """The grid most of the firm's examples give (a tie: the first of them in order), copied from that example,
    with the spacing every grid-giving example's text takes; None when none gives one."""
    grids = [g for g in (grid_of(bytes(e)) for e in examples) if g is not None]
    if not grids:
        return None
    counted = Counter(grids)
    top = max(counted.values())
    chosen = next(g for g in grids if counted[g] == top)
    return replace(chosen, firm_spacing=frozenset().union(*(g.firm_spacing for g in grids if g == chosen)))


# -- copying the frame ----------------------------------------------------------------------------------------


def _place(sect: ElementTree.Element, tag: str, el: ElementTree.Element) -> None:
    """``el`` in place of the section's ``tag``, or after what the schema puts before it."""
    old = sect.find(f"{_W}{tag}")
    if old is not None:
        sect.insert(list(sect).index(old), copy.deepcopy(el))
        sect.remove(old)
        return
    before = (*_SECT_BEFORE, "pgSz") if tag == "pgMar" else _SECT_BEFORE
    at = 0
    for i, child in enumerate(sect):
        if child.tag[len(_W) :] in before:
            at = i + 1
    sect.insert(at, copy.deepcopy(el))


def _same(a: ElementTree.Element | None, b: ElementTree.Element | None) -> bool:
    return (a is None) == (b is None) and (a is None or ElementTree.tostring(a) == ElementTree.tostring(b))


def _copy_pages(draft: _File, firm: _File) -> bool:
    """Every section's page size and margins as the example's section of the same place, else its last."""
    ours, theirs = _sections(draft.roots[DOC]), _sections(firm.roots[DOC])
    changed = False
    for i, (sect, _ps) in enumerate(ours):
        source = theirs[min(i, len(theirs) - 1)][0]
        for tag in ("pgSz", "pgMar"):
            want = source.find(f"{_W}{tag}")
            if want is not None and not _same(sect.find(f"{_W}{tag}"), want):
                _place(sect, tag, want)
                changed = True
    return changed


def _fits(shape: tuple[str, str, str], grid: Grid) -> bool:
    """A text paragraph's effective spacing is the body pitch, or what a non-empty paragraph of its style takes in
    a grid example."""
    return (shape[1], shape[2]) == (str(grid.pitch), "exact") or shape in grid.firm_spacing


def _pitch_body(f: _File, grid: Grid) -> bool:
    """The body pitch written as the own line of each text paragraph whose effective spacing does not fit."""
    from packs.law_ca.documents import format_apply as fa

    changed = False
    for p in _all_texts(f):
        if _fits(_shape(p, f.styles), grid):
            continue
        spacing = fa._child(fa._props(p, "pPr"), "spacing", fa.P_ORDER)
        spacing.set(f"{_W}line", str(grid.pitch))
        spacing.set(f"{_W}lineRule", "exact")
        changed = True
    return changed


def _copy_box(box: _Box, model: _Box, shift: int) -> bool:
    """The draft's numbered box made the example's: its numbers, and where and how tall it is. ``shift``: how
    much lower (in twips) the draft's first text line starts than the example's, by its space before; the box
    keeps the example's relation to that line (a firm offsets box and first paragraph together)."""
    changed = False
    if [ElementTree.tostring(c) for c in box.content] != [ElementTree.tostring(c) for c in model.content]:
        for child in list(box.content):
            box.content.remove(child)
        box.content.extend(copy.deepcopy(c) for c in model.content)
        changed = True
    if box.holder is None or model.holder is None or box.vml != model.vml:
        return changed
    if box.vml:
        if box.holder.get("style") != model.holder.get("style") and model.holder.get("style"):
            box.holder.set("style", model.holder.get("style") or "")
            changed = True
        return changed
    for tag in ("positionV", "extent"):
        want, old = model.holder.find(f"{_WP}{tag}"), box.holder.find(f"{_WP}{tag}")
        if want is None or old is None:
            continue
        want = copy.deepcopy(want)
        off = want.find(f"{_WP}posOffset") if tag == "positionV" else None
        if off is not None and shift and _int(off.text) is not None:
            off.text = str(int(off.text or "0") + shift * 635)  # 635 EMU a twip
        if not _same(old, want):
            box.holder.insert(list(box.holder).index(old), want)
            box.holder.remove(old)
            changed = True
    return changed


def _first_before(f: _File) -> int:
    """The space before the document's first text line, as Word resolves it."""
    first = next(iter(_all_texts(f)), None)
    return (_int(fc.layout_of(first, f.styles)["before"]) or 0) if first is not None else 0


def _copy_boxes(draft: _File, firm: _File) -> set[str]:
    models = {vml: next((b for n in _headers(firm) for b in _boxes(firm.roots[n]) if b.vml == vml), None)
              for vml in (False, True)}  # fmt: skip
    shift = _first_before(draft) - _first_before(firm)
    changed: set[str] = set()
    for name in _headers(draft):
        for box in _boxes(draft.roots[name]):
            model = models[box.vml] or models[not box.vml]
            if model is not None and _copy_box(box, model, shift):
                changed.add(name)
    return changed


def lay(data: bytes, grid: Grid) -> bytes:
    """``data`` with the firm's frame copied in (the module docstring), or ``data`` itself when it is not on
    pleading paper, has the frame already, or code cannot write it back exactly (``check`` then decides)."""
    from packs.law_ca.documents import format_apply as fa
    from packs.law_ca.documents import format_strict as fs

    f, firm = _open(data), _open(grid.source)
    if f is None or firm is None or _numbering(f) is None:
        return data
    pages, body = _copy_pages(f, firm), _pitch_body(f, grid)
    changed = {DOC} if pages or body else set()
    changed |= _copy_boxes(f, firm)
    new: dict[str, bytes] = {}
    for name in sorted(changed):
        extra = fs.prefixes(firm.raw.get(name) or firm.raw[DOC])
        xml = fa._serialized(f.raw[name], f.roots[name], extra)
        if xml is None:
            return data
        new[name] = xml
    return (fa._zipped(f.parts, new) or data) if new else data


# -- checking -------------------------------------------------------------------------------------------------


def _section_headers(f: _File, count: int) -> list[list[str]]:
    """Each section's header parts, by its references (a section that names none keeps the one before's); every
    header part for every section when the file's relationships cannot say."""
    every = _headers(f)
    rels = f.roots.get(RELS)
    targets = {r.get("Id"): "word/" + (r.get("Target") or "").lstrip("/").removeprefix("word/")
               for r in (rels.iter(f"{_PKG}Relationship") if rels is not None else [])}  # fmt: skip
    out: list[list[str]] = []
    last = every
    for sect, _ps in _sections(f.roots[DOC])[:count]:
        refs = [targets.get(h.get(f"{_R}id")) for h in sect.findall(f"{_W}headerReference")]
        named = [r for r in refs if r in f.roots]
        last = named or last
        out.append(last)
    return out


def _section_fails(f: _File, grid: Grid, sect: ElementTree.Element, paras: list[ElementTree.Element],
                   boxes: list[_Box], n: int) -> list[str]:  # fmt: skip
    where = f"section {n}: " if n else ""
    fails: list[str] = []
    off = [p for p in _texts(paras) if not _fits(_shape(p, f.styles), grid)]
    if off:
        fails.append(f"{where}{len(off)} paragraph(s) of text are not at the margin numbers' line pitch "
                     f"({grid.pitch / 20:g} point) as the firm's own text is")  # fmt: skip
    page = _page(sect)
    margins, height = page if page is not None else (grid.margins, grid.page_h)
    top, bottom = dict(margins)["top"], dict(margins)["bottom"]
    first = next(iter(_texts(paras)), None)
    line_top = top + ((_int(fc.layout_of(first, f.styles)["before"]) or 0) if first is not None else 0)
    for box in boxes:
        if {_exact_line(p, f.styles) for p in box.paras} != {grid.pitch}:
            fails.append(f"{where}the margin numbers are not at exactly {grid.pitch / 20:g} point")
        if box.count != grid.lines:
            fails.append(f"{where}the margin carries {box.count} numbers, the firm's paper {grid.lines}")
        start = _box_top(box, top)
        if start is not None and abs(start - line_top) > _SLACK:
            fails.append(f"{where}the first margin number does not sit on the first line of text")
        if (start if start is not None else top) + box.count * grid.pitch > height - bottom:
            fails.append(f"{where}the last margin number falls below the text, under the footer")
    return fails


def check(data: bytes, grid: Grid | None) -> list[str]:
    """What keeps a document on pleading paper off the firm's frame; empty when it is on it or not on pleading
    paper. ``grid`` None for a document drawn in a box: the grid is unknown, and that is the finding."""
    f = _open(data)
    numbered = _numbering(f) if f is not None else None
    if f is None or numbered is None or (grid is None and numbered[0] != "box"):
        return []
    if grid is None:
        return [f"{UNKNOWN}: no finished example of the firm's gives its pleading paper's line pitch and margins"]
    fails: list[str] = []
    sections = _sections(f.roots[DOC])
    headers = _section_headers(f, len(sections))
    for n, ((sect, paras), parts) in enumerate(zip(sections, headers, strict=True)):
        boxes = [b for name in parts for b in _boxes(f.roots[name])] if numbered[0] == "box" else []
        fails += _section_fails(f, grid, sect, paras, boxes, n + 1 if len(sections) > 1 else 0)
    return sorted(set(fails))


def finding(file: str, data: bytes, examples: Iterable[bytes]) -> dict[str, object] | None:
    """The format check's finding for a document on pleading paper off its firm's frame, or None."""
    fails = check(data, firm_grid(examples))
    if not fails:
        return None
    return {"file": file, "request": None, "code": fc.CODE, "rule": None, "say": "Pleading paper: " + "; ".join(fails)}


def library_holds(examples: Iterable[bytes]) -> list[tuple[str, str]]:
    """The library step's hold, before any paid run: examples that draw their margin numbers, none giving a grid."""
    examples = [bytes(e) for e in examples]
    if any(drawn(e) for e in examples) and firm_grid(examples) is None:
        return [(UNKNOWN, "no stocked example gives its pleading paper's exact line pitch, margins and numbers")]
    return []


def unknown(data: bytes, examples: Iterable[bytes]) -> bool:
    """Whether a document numbers its margin in a drawn box and no stocked example gives its grid."""
    return drawn(data) and firm_grid(examples) is None


__all__ = [
    "UNKNOWN",
    "Grid",
    "check",
    "drawn",
    "finding",
    "firm_grid",
    "grid_of",
    "lay",
    "library_holds",
    "on_pleading_paper",
    "unknown",
]
