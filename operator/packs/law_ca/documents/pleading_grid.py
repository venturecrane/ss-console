"""Pleading paper's line grid: each line of text sits on a margin number, read from the firm's own finished papers.

WHY (2026-12-14). A served discovery set on pleading paper showed about 25 lines of text a page beside 28 margin
numbers: its body was Word's "double" line spacing (auto, 2 lines), which Word lays at 1.15 times the font's
height, 27.6 point for 12 point type, while the numbers ran at an exact 24 point. Text drifted off its numbers
and the last numbers fell under the footer. The firm's own finished pleadings lay every line at an exact 24
point with their own page margins. The writer copied each paragraph's properties from the firm's example
(format_apply.py) and the format check compared spacing in lines (format_check.lines_of reads an exact 24 point
line and an auto double line both as 2), so nothing read the grid. Every kind laid on pleading paper had it.

THE GRID, from the firm's stocked examples of the kind (never a default): the margin numbers' pitch and count,
read from a numbered text box in a header (one number a paragraph, or one paragraph of numbers broken by line
breaks; its line must be exact) or, for Word's own line numbering (w:lnNumType), the example's own exact body
line; the page margins and page height of its last section. An example gives a grid only when its own text
sits on it: most of its body lines exact at a multiple of half the pitch, and its last numbered line above its
bottom margin. Examples that give different grids are settled by the most of them, a tie by the first in the
job's order (format_check.references).

WHAT CODE DOES with a document laid on pleading paper (its own header numbers its margin, or it carries
w:lnNumType): ``lay`` writes the grid's margins on its last section, the pitch on its number box's paragraphs,
and on each body paragraph whose line is not exact at a multiple of half the pitch, the nearest line that is,
always an exact rule (a double line becomes the pitch, a single line half of it). Space before and after is left
as drafted: the firm's own papers offset a first paragraph, and their number box with it. ``check`` reads the
result back: the text line pitch equals the number pitch, every body line on the grid, the number box as many
numbers as the grid's, and the last numbered line above the footer.

NEVER A GUESSED GRID. Examples that draw their numbers in a box and give no grid hold the job at its library
step, before any paid run (``library_holds``, ``UNKNOWN``); a drafted document drawn on a frame no example gives
a grid for is held before filing by the format check, its finding naming ``UNKNOWN``. Word's own line numbering
numbers each text line where it falls, so it never drifts off its text: it is laid on the firm's grid when one is
known and never held for one.

MEASURED (2026-12-14, numbers only). The served set's frame and the firm's own finished pleadings differ in
exactly these: body 480 auto beside 480 exact; document defaults 276 auto beside 240 exact; header numbers 455
exact then 480 auto beside 480 exact throughout; margins top 720, bottom 994, footer 432 beside top 1440, bottom
720, footer 180. The law pack's writer brings the firm's styles across (format_apply), so its body follows the
firm's, but it never touched the section's margins or the header's numbers: the frame's numbers still ran at
27.6 point beside a 24 point body. Both halves are laid here.

The standard library only, as format_check.py; every part is read through its guarded reader.
"""

from __future__ import annotations

import io
import re
import zipfile
from collections import Counter
from collections.abc import Iterable
from dataclasses import dataclass

from xml.etree import ElementTree  # nosemgrep: python.lang.security.use-defused-xml.use-defused-xml

from packs.law_ca.documents import format_check as fc

#: A document on pleading paper whose grid no stocked example of the firm's gives: held, nothing guessed.
UNKNOWN = "pleading_grid_unknown"
DOC = "word/document.xml"
_W = fc.W
_WP = "{http://schemas.openxmlformats.org/drawingml/2006/wordprocessingDrawing}"
_HEADER = re.compile(r"^word/header\d*\.xml$")
#: The fewest numbers that make a header's numbered box pleading paper (26 and 28 line papers are usual).
MIN_NUMBERS = 20
_MARGINS = ("top", "bottom", "left", "right", "header", "footer")
#: Word's Letter page height, for a section that names no page size.
LETTER_H = 15840


@dataclass(frozen=True)
class Grid:
    """A firm's pleading paper as its own finished papers lay it, every length in twentieths of a point."""

    pitch: int  # the margin numbers' line, exact
    lines: int  # how many numbers a page carries
    margins: tuple[tuple[str, int], ...]  # the last section's pgMar, by name
    page_h: int
    numbering: str  # "box" (numbers in a header) or "lnNumType" (Word's line numbering)

    @property
    def half(self) -> int:
        return self.pitch // 2

    def margin(self, name: str) -> int:
        return dict(self.margins).get(name, 0)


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
    for name in [DOC, *sorted(n for n in names if _HEADER.match(n))]:
        got = fc.part(parts, name)
        root = fc.parse(got)
        if got is None or root is None:
            if name == DOC:
                return None
            continue
        raw[name], roots[name] = got, root
    return _File(parts, raw, roots, fc.styles_of(fc.parse(fc.part(parts, "word/styles.xml"))))


# -- reading --------------------------------------------------------------------------------------------------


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
    paras: tuple[ElementTree.Element, ...]  # the paragraphs carrying the numbers
    count: int
    top: tuple[str, int] | None  # where its anchor puts its top (_anchor_top)


def _boxes(root: ElementTree.Element) -> list[_Box]:
    """Each text box of a header part whose lines read 1, 2, 3 ... N, N at least MIN_NUMBERS."""
    found: list[_Box] = []
    anchors = list(root.iter(f"{_WP}anchor"))
    for content in root.iter(f"{_W}txbxContent"):
        paras = [p for p in content.iter(f"{_W}p")]
        nums = [t.strip() for p in paras for t in _text(p) if t.strip()]
        if len(nums) < MIN_NUMBERS or nums != [str(n) for n in range(1, len(nums) + 1)]:
            continue
        carrying = tuple(p for p in paras if any(t.strip() for t in _text(p)))
        top = None
        for anchor in anchors:
            if any(c is content for c in anchor.iter(f"{_W}txbxContent")):
                top = _anchor_top(anchor)
        found.append(_Box(carrying, len(nums), top))
    return found


def _anchor_top(anchor: ElementTree.Element) -> tuple[str, int] | None:
    """Where a drawing's top is: ("page" | "margin", its offset in twips), or None when its anchor says neither."""
    pos = anchor.find(f"{_WP}positionV")
    off = pos.find(f"{_WP}posOffset") if pos is not None else None
    if pos is None or off is None or not (off.text or "").lstrip("-").isdigit():
        return None
    where = {"page": "page", "margin": "margin", "topMargin": "page"}.get(pos.get("relativeFrom") or "")
    return (where, round(int(off.text or "0") / 635)) if where else None  # 12700 EMU a point, 20 twips


def _box_top(box: _Box, top_margin: int) -> int | None:
    """The box's top in twips from the page's top, when its anchor says it."""
    if box.top is None:
        return None
    where, off = box.top
    return off if where == "page" else top_margin + off


def _sect(root: ElementTree.Element) -> ElementTree.Element | None:
    body = root.find(f"{_W}body")
    return body.find(f"{_W}sectPr") if body is not None else None


def _int(value: str | None) -> int | None:
    return int(value) if value is not None and value.lstrip("-").isdigit() else None


def _page(root: ElementTree.Element) -> tuple[tuple[tuple[str, int], ...], int] | None:
    """The last section's margins (top, bottom, left and right, and the header and footer distances it sets) and
    page height (Word's Letter when it names none), or None when it does not give the four margins."""
    sect = _sect(root)
    mar = sect.find(f"{_W}pgMar") if sect is not None else None
    if mar is None:
        return None
    size = sect.find(f"{_W}pgSz") if sect is not None else None
    height = _int(size.get(f"{_W}h")) if size is not None else LETTER_H
    margins = tuple((n, _int(mar.get(f"{_W}{n}"))) for n in _MARGINS)
    if height is None or any(v is None for n, v in margins if n in _MARGINS[:4]):
        return None
    return tuple((n, abs(v)) for n, v in margins if v is not None), height


def _margins_of(root: ElementTree.Element, grid: Grid) -> tuple[tuple[str, int], ...] | None:
    page = _page(root)
    return None if page is None else tuple((n, v) for n, v in page[0] if n in dict(grid.margins))


def _body(root: ElementTree.Element) -> list[ElementTree.Element]:
    """Every paragraph of the body, tables included, none inside a text box or a drawing."""
    body = root.find(f"{_W}body")
    if body is None:
        return []
    boxed = {id(p) for c in body.iter(f"{_W}txbxContent") for p in c.iter(f"{_W}p")}
    return [p for p in body.iter(f"{_W}p") if id(p) not in boxed]


def _exact_line(p: ElementTree.Element, styles: fc.Styles) -> int | None:
    shape = fc.layout_of(p, styles)
    return _int(shape["line"]) if shape["lineRule"] == "exact" else None


def _numbering(f: _File) -> tuple[str, list[_Box]] | None:
    """How the file numbers its margin: ("box", its boxes) or ("lnNumType", []); None when it does not."""
    boxes = [b for name, root in f.roots.items() if name != DOC for b in _boxes(root)]
    if boxes:
        return "box", boxes
    sect = _sect(f.roots[DOC])
    if sect is not None and sect.find(f"{_W}lnNumType") is not None:
        return "lnNumType", []
    return None


def on_pleading_paper(data: bytes) -> bool:
    """Whether a Word file numbers its margin (a numbered header box, or Word's line numbering)."""
    f = _open(data)
    return f is not None and _numbering(f) is not None


def drawn(data: bytes) -> bool:
    """Whether a Word file numbers its margin in a drawn box, whose numbers keep their own pitch whatever the
    text's: a text line off that pitch drifts off its number. Word's own line numbering numbers each text line
    where it falls, so it never drifts; it is laid on the firm's grid when one is known, never held for one."""
    f = _open(data)
    numbered = _numbering(f) if f is not None else None
    return numbered is not None and numbered[0] == "box"


def grid_of(data: bytes) -> Grid | None:
    """The grid a firm's finished paper gives, or None: not pleading paper, or not one its own text sits on."""
    f = _open(data)
    numbered = _numbering(f) if f is not None else None
    page = _page(f.roots[DOC]) if f is not None else None
    if f is None or numbered is None or page is None:
        return None
    margins, height = page
    form, boxes = numbered
    text = [p for p in _body(f.roots[DOC]) if "".join(_text(p)).strip()]
    exact = [_exact_line(p, f.styles) for p in text]
    if form == "box":
        pitches = {_exact_line(p, f.styles) for b in boxes for p in b.paras}
        counts = {b.count for b in boxes}
        if len(pitches) != 1 or None in pitches or len(counts) != 1:
            return None
        pitch, lines = int(next(iter(pitches)) or 0), counts.pop()
    else:
        pitch = fc.majority(Counter(e for e in exact if e))
        if not pitch:
            return None
        lines = (height - dict(margins)["top"] - dict(margins)["bottom"]) // pitch
    grid = Grid(pitch, lines, margins, height, form)
    on = sum(1 for e in exact if e and pitch % 2 == 0 and e % grid.half == 0)
    if pitch < 2 or not text or on * 2 <= len(text) or not _fits(grid):
        return None
    return grid


def _fits(grid: Grid) -> bool:
    return grid.margin("top") + grid.lines * grid.pitch <= grid.page_h - grid.margin("bottom")


def firm_grid(examples: Iterable[bytes]) -> Grid | None:
    """The grid most of the firm's examples give (a tie: the first of them in order), or None when none does."""
    grids = [g for g in (grid_of(bytes(e)) for e in examples) if g is not None]
    if not grids:
        return None
    counted = Counter(grids)
    top = max(counted.values())
    return next(g for g in grids if counted[g] == top)


# -- writing --------------------------------------------------------------------------------------------------


def _set_line(p: ElementTree.Element, line: int) -> None:
    """A paragraph's own line set exact at ``line``; its space before and after as they were (the firm's own
    finished papers offset a first paragraph, and their number box with it)."""
    from packs.law_ca.documents import format_apply as fa

    spacing = fa._child(fa._props(p, "pPr"), "spacing", fa.P_ORDER)
    spacing.set(f"{_W}line", str(line))
    spacing.set(f"{_W}lineRule", "exact")


def _target(p: ElementTree.Element, styles: fc.Styles, half: int) -> int | None:
    """The exact line that puts the paragraph on the grid, or None when it is on it already."""
    shape = fc.layout_of(p, styles)
    line = _int(shape["line"]) or fc.SINGLE
    if shape["lineRule"] == "exact" and line > 0 and line % half == 0:
        return None
    if shape["lineRule"] == "atLeast":
        return max(1, round(line / half)) * half
    # auto (or an exact line off the grid): in lines of single spacing, each a half pitch (double is the pitch)
    return max(1, round(line / (fc.SINGLE if shape["lineRule"] != "exact" else half))) * half


def _laid(f: _File, grid: Grid) -> dict[str, ElementTree.Element]:
    """The roots changed by laying ``grid`` on ``f``, by part name."""
    changed: dict[str, ElementTree.Element] = {}
    root = f.roots[DOC]
    sect = _sect(root)
    mar = sect.find(f"{_W}pgMar") if sect is not None else None
    if mar is not None:
        for name, value in grid.margins:
            if mar.get(f"{_W}{name}") != str(value):
                mar.set(f"{_W}{name}", str(value))
                changed[DOC] = root
    for p in _body(root):
        want = _target(p, f.styles, grid.half)
        if want is not None:
            _set_line(p, want)
            changed[DOC] = root
    for name, header in f.roots.items():
        if name == DOC:
            continue
        for box in _boxes(header):
            for p in box.paras:
                if _exact_line(p, f.styles) != grid.pitch:
                    _set_line(p, grid.pitch)
                    changed[name] = header
    return changed


def lay(data: bytes, grid: Grid) -> bytes:
    """``data`` laid on ``grid`` (the module docstring), or ``data`` itself when it is not on pleading paper,
    is on the grid already, or code cannot write it back exactly (``check`` then decides)."""
    from packs.law_ca.documents import format_apply as fa

    f = _open(data)
    if f is None or _numbering(f) is None:
        return data
    changed = _laid(f, grid)
    if not changed:
        return data
    new: dict[str, bytes] = {}
    for name, root in changed.items():
        xml = fa._serialized(f.raw[name], root, {})
        if xml is None:
            return data
        new[name] = xml
    return fa._zipped(f.parts, new) or data


# -- checking -------------------------------------------------------------------------------------------------


def check(data: bytes, grid: Grid | None) -> list[str]:
    """What keeps a document on pleading paper off the firm's grid; empty when it is on it or not on pleading
    paper. ``grid`` None for a document on pleading paper: the grid is unknown, and that is the finding."""
    f = _open(data)
    numbered = _numbering(f) if f is not None else None
    if f is None or numbered is None:
        return []
    if grid is None and numbered[0] != "box":
        return []
    if grid is None:
        return [f"{UNKNOWN}: no finished example of the firm's gives its pleading paper's line pitch and margins"]
    fails: list[str] = []
    if _margins_of(f.roots[DOC], grid) != grid.margins:
        fails.append("the page margins are not the firm's pleading paper's")
    off = 0
    for p in _body(f.roots[DOC]):
        shape = fc.layout_of(p, f.styles)
        line = _int(shape["line"]) or 0
        if shape["lineRule"] != "exact" or line <= 0 or line % grid.half:
            off += 1
    if off:
        fails.append(f"{off} paragraph(s) are not at the margin numbers' line pitch ({grid.pitch / 20:g} point)")
    form, boxes = numbered
    for box in boxes:
        pitches = {_exact_line(p, f.styles) for p in box.paras}
        if pitches != {grid.pitch}:
            fails.append(f"the margin numbers are not at exactly {grid.pitch / 20:g} point")
        if box.count != grid.lines:
            fails.append(f"the margin carries {box.count} numbers, the firm's paper {grid.lines}")
        top = _box_top(box, grid.margin("top"))
        start = top if top is not None else grid.margin("top")
        if start + box.count * grid.pitch > grid.page_h - grid.margin("bottom"):
            fails.append("the last margin number falls below the text, under the footer")
    if not _fits(grid):
        fails.append("the firm's numbered lines do not fit above the footer")
    return sorted(set(fails))


def finding(file: str, data: bytes, examples: Iterable[bytes]) -> dict[str, object] | None:
    """The format check's finding for a document on pleading paper off its firm's grid, or None."""
    fails = check(data, firm_grid(examples))
    if not fails:
        return None
    return {"file": file, "request": None, "code": fc.CODE, "rule": None, "say": "Pleading paper: " + "; ".join(fails)}


def library_holds(examples: Iterable[bytes]) -> list[tuple[str, str]]:
    """The library step's hold, before any paid run: examples that draw their margin numbers, none giving a grid."""
    examples = list(examples)
    if any(drawn(bytes(e)) for e in examples) and firm_grid(examples) is None:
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
    "on_pleading_paper",
    "unknown",
]
