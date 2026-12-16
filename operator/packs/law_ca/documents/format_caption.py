"""The caption and the signature block of a Word file, each found by its place and its shape, and what differs.

The caption is the first table of two columns or more, with words in two of them, before the first paragraph of body
text; or, with no such table, lines standing together there that tabs split in two. The signature block is the first
thing after that paragraph shaped as one: a line to sign on, a table without lines of which one cell holds
three short lines or more, or lines set on the right half of the page. No kind of document, court or phrase is
named, and no word of either document is returned.

What is compared is what stays the same whoever the parties are: widths, gaps, which lines are drawn and where they
end. A caption made longer by more parties is no difference.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any

from packs.law_ca.documents import format_check as fc
from packs.law_ca.documents.format_frame import Found
from packs.law_ca.documents.format_measure import (
    BODY_WORDS, GAP_PT, SIDES, Element, File, Line, Measure, live, on, shown, table_rows, usual,
)  # fmt: skip

_W = fc.W
#: Tolerances, in twentieths of a point: a width or a line's end, a cell's margin, a row's height.
WIDTH, CELL, HEIGHT = 144, 40, 360
#: A cell's margin at its left and right where no layer sets one: Word's own.
CELL_SIDE = 108
#: A tab that splits a caption in two lands at least this far in, and as many lines have one.
SPLIT_AT, SPLIT_LINES = 2880, 4
TAB = 720
#: The page of a file that names no size, in twentieths of a point.
LETTER = (12240, 15840)
SIGNED = re.compile(r"(?:\S+\s+){0,2}\S{0,12}_{10,}\W*")
UNDER, OVER, MIDDLE, LEFT, RIGHT = "under it", "over it", "down its middle", "down its left", "down its right"


# -- what is measured -------------------------------------------------------------------------------------------


@dataclass
class Stroke:
    """A line drawn under a caption, from and to, from the text's left edge, in twentieths of a point."""

    start: int
    end: int
    cells: tuple[int, int, int] | None  # (the first and the last column it stands under, of how many), or typed


@dataclass
class Caption:
    table: bool
    el: list[Element]  # the table, or the paragraphs
    widths: list[int] = field(default_factory=list)  # of a table's columns; of tabbed text, where the right side begins
    known: bool = True  # whether ``widths`` is what the file says, not an estimate
    drawn: dict[str, str] = field(default_factory=dict)  # each line drawn, by its place -> "0.5 pt", "0.5 pt double"
    under: Stroke | None = None
    margins: tuple[int, ...] = ()  # top, bottom, left, right
    held: int = 0  # the least height its rows are set to, together
    exact: bool = False
    content: float = 0.0  # how tall its fullest cells stand, in points
    pitch: float | None = None
    gap: float | None = None  # between two of its groups of lines, in points
    capitals: tuple[float, ...] = ()  # for each column, the share of its lines that begin in capitals


@dataclass
class Signature:
    table: int | None  # its place among the document's tables
    columns: int
    line: bool
    side: str

    def say(self) -> str:
        kind = "lines of text" if self.table is None else f"a table of {self.columns} column{'s' * (self.columns != 1)}"
        return f"{kind}, {'a line to sign on' if self.line else 'no line to sign on'}, on the {self.side}"


def text_width(m: Measure) -> int:
    return (m.page.get("page width") or LETTER[0]) - m.page.get("left margin", 0) - m.page.get("right margin", 0)


def opening(m: Measure) -> list[tuple[Element, list[Line]]]:
    """The blocks before the first paragraph of body text."""
    at = next((i for i, (_el, lines) in enumerate(m.blocks) if any(x.body for x in lines)), len(m.blocks))
    return m.blocks[:at]


def caption(m: Measure) -> Caption | None:
    for el, _lines in opening(m):
        if el.tag == f"{_W}tbl" and _sided(el):
            return _of_table(m, el)
    return _of_tabs(m)


def _sided(tbl: Element) -> bool:
    """Whether a table has words in two columns or more."""
    rows = [_cells(r) for r in table_rows(tbl)]
    full = {n for cells in rows for n, c in enumerate(cells) if len(cells) > 1 and _letters(shown(c))}
    return len(full) > 1


def _cells(row: Element) -> list[Element]:
    return list(live(row, f"{_W}tc", into=False))


def _letters(text: str) -> bool:
    return any(c.isalnum() for c in text)


# -- a caption that is a table ----------------------------------------------------------------------------------


def _of_table(m: Measure, tbl: Element) -> Caption:
    file, wide = m.file, text_width(m)
    pr = tbl.find(f"{_W}tblPr")
    layers = [pr, *(s.find(f"{_W}tblPr") for s in fc._chain(file.styles, fc._val(pr, "tblStyle", "val")))]
    rows = [_cells(r) for r in table_rows(tbl)]
    widest = max(rows, key=len)
    out = Caption(True, [tbl], widths=_widths(tbl, pr, widest, wide))
    start = _starts(pr, sum(out.widths), wide)
    edges = _Edges(layers, rows)
    out.drawn = edges.places()
    under = edges.under()
    if under is not None:
        n, first, last = under
        each = _widths(tbl, pr, rows[n], wide)
        out.under = Stroke(start + sum(each[:first]), start + sum(each[: last + 1]), (first, last, len(rows[n])))
    sides = [_margins(layers, c) for r in rows for c in r]
    out.margins = tuple(usual([s[n] for s in sides]) for n in range(4))
    for row, cells in zip(table_rows(tbl), rows, strict=True):
        tall = row.find(f"{_W}trPr/{_W}trHeight")
        out.held += _int(tall.get(f"{_W}val")) if tall is not None else 0
        out.exact |= tall is not None and tall.get(f"{_W}hRule") == "exact"
        inner = [[x for p in live(c, f"{_W}p") for x in file.lines(p)] for c in cells]
        out.content += max((sum(x.pitch + x.before + x.after for x in c) for c in inner), default=0)
    each = [[x for p in live(c, f"{_W}p") for x in file.lines(p)] for r in rows for c in r]
    _inner(out, each)
    out.capitals = tuple(_capitals([p for r in rows for c in r[n : n + 1] for p in live(c, f"{_W}p")])
                         for n in range(len(widest)))  # fmt: skip
    if out.under is None:
        for c, at in zip(rows[-1], _lefts(start, _widths(tbl, pr, rows[-1], wide)), strict=True):
            paras = [p for p in live(c, f"{_W}p") if shown(p).strip() or _bordered(file, p)]
            out.under = out.under or (_drawn_in(file, paras[-1], at[0], at[1]) if paras else None)
        if out.under is not None:
            out.drawn[UNDER] = ""
    return out


def _inner(c: Caption, each: list[list[Line]]) -> None:
    """How a caption's lines stand from each other: the next line, and the next group of lines."""
    c.pitch = usual([round(x.pitch, 1) for lines in each for x in lines if x.words])
    gaps, apart, seen = [], 0.0, False
    for x in next((lines for lines in each if sum(x.words > 0 for x in lines) > 2), []):  # the names' side
        if x.words and seen:
            gaps.append(round(apart + x.before))
        seen, apart = seen or x.words > 0, x.after if x.words else apart + x.pitch + x.before + x.after
    apart_ = [g for g in gaps if g >= GAP_PT]
    c.gap = usual(apart_) if apart_ else 0.0 if len(gaps) > 2 else None


def _capitals(paras: list[Element]) -> float:
    """The share of lines that begin in capitals, so that what follows a name ("an individual") changes nothing; a
    line that begins with no word of three letters is not counted."""
    first = [next(iter(re.findall(r"[^\W\d_]+", shown(p))), "") for p in paras]
    said = [w for w in first if len(w) > 2]
    return sum(w.isupper() for w in said) / len(said) if said else 0.0


def _widths(tbl: Element, pr: Element | None, cells: list[Element], wide: int) -> list[int]:
    """A row's cells' widths: what each cell says, else the table's grid."""
    grid = [_int(g.get(f"{_W}w")) for g in tbl.findall(f"{_W}tblGrid/{_W}gridCol")]
    whole = _measured(pr.find(f"{_W}tblW") if pr is not None else None, wide) or sum(grid) or wide
    out, at = [], 0
    for c in cells:
        own = c.find(f"{_W}tcPr")
        span = max(_int(fc._val(own, "gridSpan", "val")), 1)
        said = _measured(own.find(f"{_W}tcW") if own is not None else None, whole)
        out.append(said or sum(grid[at : at + span]) or whole // max(len(cells), 1))
        at += span
    return out


def _measured(el: Element | None, whole: int) -> int | None:
    """A width as Word writes one: in twentieths of a point, or a share of ``whole``."""
    value, kind = (el.get(f"{_W}w") or "", el.get(f"{_W}type") or "dxa") if el is not None else ("", "")
    if value.endswith("%"):
        return int(_float(value[:-1]) / 100 * whole)
    if kind == "pct":
        return int(_float(value) / 5000 * whole)
    return (_int(value) or None) if kind == "dxa" else None


def _starts(pr: Element | None, total: int, wide: int) -> int:
    side = fc._val(pr, "jc", "val")
    if side == "center":
        return (wide - total) // 2
    return wide - total if side in ("right", "end") else _int(fc._val(pr, "tblInd", "w"))


def _lefts(start: int, widths: list[int]) -> list[tuple[int, int]]:
    out = []
    for w in widths:
        out.append((start, start + w))
        start += w
    return out


def _margins(layers: list[Element | None], cell: Element) -> tuple[int, ...]:
    own = cell.find(f"{_W}tcPr/{_W}tcMar")
    every = [own, *(x.find(f"{_W}tblCellMar") if x is not None else None for x in layers)]
    names = {"left": ("left", "start"), "right": ("right", "end")}
    found = []
    for side in SIDES:
        got = (fc._val(x, name, "w") for x in every for name in names.get(side, (side,)))
        said = next((v for v in got if v is not None), None)
        found.append(_int(said) if said is not None else CELL_SIDE if side in names else 0)
    return tuple(found)


class _Edges:
    """A table's lines as drawn: an edge between two cells is either's own, else the table's."""

    def __init__(self, layers: list[Element | None], rows: list[list[Element]]) -> None:
        self.layers, self.rows = layers, rows

    def line(self, cells: list[tuple[Element | None, str]], whole: str) -> str:
        """What is drawn along one edge, "" for nothing."""
        own = []
        for cell, side in cells:
            borders = cell.find(f"{_W}tcPr/{_W}tcBorders") if cell is not None else None
            el = _side(borders, side)
            if el is not None:
                own.append(_said(el))
        if own:
            return max(own, key=len)
        for x in self.layers:
            el = _side(x.find(f"{_W}tblBorders") if x is not None else None, whole)
            if el is not None:
                return _said(el)
        return ""

    def across(self, n: int) -> list[str]:
        """The line below row ``n`` (-1: above the first), cell by cell."""
        last = n == len(self.rows) - 1
        here = self.rows[n] if n >= 0 else self.rows[0]
        below = self.rows[n + 1] if not last else []
        same = len(below) == len(here)
        out = []
        for k, c in enumerate(here):
            cells: list[tuple[Element | None, str]] = [(c, "bottom")] if n >= 0 else [(c, "top")]
            if n >= 0 and same:
                cells.append((below[k], "top"))
            out.append(self.line(cells, "top" if n < 0 else "bottom" if last else "insideH"))
        return out

    def under(self) -> tuple[int, int, int] | None:
        """The lowest line across: (its row, the first and the last cell it stands under)."""
        for n in range(len(self.rows) - 1, -1, -1):
            drawn = [k for k, x in enumerate(self.across(n)) if x]
            if drawn:
                return n, drawn[0], drawn[-1]
        return None

    def places(self) -> dict[str, str]:
        out: dict[str, str] = {}
        if any(top := self.across(-1)):
            out[OVER] = usual([x for x in top if x])
        low = self.under()
        if low is not None:
            out[UNDER] = usual([x for x in self.across(low[0]) if x])
        down: dict[str, list[str]] = {LEFT: [], MIDDLE: [], RIGHT: []}
        for row in self.rows:
            for k in range(len(row) + 1):
                left, right = row[k - 1] if k else None, row[k] if k < len(row) else None
                where = LEFT if k == 0 else RIGHT if k == len(row) else MIDDLE
                whole = {LEFT: "left", RIGHT: "right", MIDDLE: "insideV"}[where]
                down[where].append(self.line([(left, "right"), (right, "left")], whole))
        out |= {where: usual([x for x in seen if x]) for where, seen in down.items() if any(seen)}
        return out


def _side(borders: Element | None, side: str) -> Element | None:
    names = {"left": ("left", "start"), "right": ("right", "end")}.get(side, (side,))
    found = (borders.find(f"{_W}{n}") for n in names) if borders is not None else iter(())
    return next((x for x in found if x is not None), None)


def _said(el: Element) -> str:
    kind = el.get(f"{_W}val") or "none"
    if not on(kind) or kind == "nil":
        return ""
    thick = _float(el.get(f"{_W}sz")) / 8 or 0.5
    return f"{thick:g} pt{' double' if 'double' in kind.lower() else ''}"


# -- a caption set with tabs ------------------------------------------------------------------------------------


def _of_tabs(m: Measure) -> Caption | None:
    """The first run of lines before the body text that tabs split in two; its lines are marked the caption's, so
    that one with many parties' names is never taken for body text."""
    best: list[tuple[Element, list[Line], int | None]] = []
    run: list[tuple[Element, list[Line], int | None]] = []
    for el, lines in m.blocks:
        at = _split(m.file, el, lines) if el.tag == f"{_W}p" else None
        if at is None and (el.tag != f"{_W}p" or (run and _far(run))):
            if sum(x[2] is not None for x in run) >= SPLIT_LINES:
                best = run
                break
            run = []
        if el.tag == f"{_W}p" and (run or at is not None):
            run.append((el, lines, at))
        if at is None and any(x.body for x in lines) and not run:
            break
    best = best or (run if sum(x[2] is not None for x in run) >= SPLIT_LINES else [])
    last = max((i for i, x in enumerate(best) if x[2] is not None), default=-1)
    if last < 0:
        return None
    for _el, lines, _at in best[: last + 1]:
        for x in lines:
            x.caption = True
    return _tabbed(m, best, last)


def _far(run: list[tuple[Element, list[Line], int | None]]) -> bool:
    """Whether the last two lines with words of a run are split by no tab."""
    said = [x for x in run if any(line.words for line in x[1])]
    return len(said) > 1 and said[-1][2] is None and said[-2][2] is None


def _tabbed(m: Measure, run: list[tuple[Element, list[Line], int | None]], last: int) -> Caption:
    file = m.file
    ats = [x[2] for x in run[: last + 1] if x[2] is not None]
    stops = [_stops(file, x[0]) for x in run[: last + 1] if x[2] is not None]
    out = Caption(False, [x[0] for x in run[: last + 1]], widths=[usual(ats)], known=all(stops))
    lines = [x for _el, held, _at in run[: last + 1] for x in held]
    out.content = sum(x.pitch + x.before + x.after for x in lines)
    _inner(out, [lines])
    out.capitals = (_capitals(out.el),)
    for el, _lines, _at in reversed(run[: last + 3]):  # the line under it may stand below its last split line
        if (stroke := _drawn_in(file, el, 0, text_width(m))) is not None:
            out.under, out.drawn = stroke, {UNDER: ""}
            break
    return out


def _stops(file: File, p: Element) -> list[int]:
    """The tab stops a paragraph's layers set, in order."""
    out: dict[int, bool] = {}
    for layer in reversed(fc._p_layers(p, file.styles)):
        for tab in layer.findall(f"{_W}tabs/{_W}tab") if layer is not None else ():
            out[_int(tab.get(f"{_W}pos"))] = tab.get(f"{_W}val") not in ("clear", "bar")
    return sorted(at for at, kept in out.items() if kept and at > 0)


def _walk(file: File, p: Element, text: str, size: float) -> list[tuple[int, int, str]]:
    """(from, to, what) for each tab and each stretch of words, an average letter taken as half its size wide."""
    layout, stops = fc.layout_of(p, file.styles), _stops(file, p)
    at = _int(layout["left"]) + _int(layout["first"])
    out = []
    for piece in re.findall(r"\t|[^\t]+", text):
        if piece == "\t":
            to = next((s for s in stops if s > at), (at // TAB + 1) * TAB)
        else:
            to = at + round(len(piece) * size * 10)
        out.append((at, to, piece))
        at = to
    return out


def _size(file: File, p: Element, lines: list[Line]) -> float:
    return next((x.size for x in lines if x.size), 0.0) or file.mark_size(p)


def _split(file: File, p: Element, lines: list[Line]) -> int | None:
    """Where the right half of a line that a tab splits in two begins, or None for a line none splits."""
    steps = _walk(file, p, shown(p).split("\n")[0], _size(file, p, lines))
    for (_a, to, piece), (_b, _c, after) in zip(steps, steps[1:], strict=False):
        before = [s for s in steps if s[1] <= to and s[2] != "\t" and s[2].strip()]
        if piece == "\t" and after.strip() and before and to >= SPLIT_AT:
            return to
    return None


def _bordered(file: File, p: Element) -> bool:
    for layer in fc._p_layers(p, file.styles):
        edge = _side(layer.find(f"{_W}pBdr") if layer is not None else None, "bottom")
        if edge is not None:
            return bool(_said(edge))
    return False


def _drawn_in(file: File, p: Element, left: int, right: int) -> Stroke | None:
    """The line a paragraph draws between two edges: its own lower border, a run of typed underscores, or
    underlined tabs."""
    layout = fc.layout_of(p, file.styles)
    if _bordered(file, p):
        return Stroke(left + _int(layout["left"]), right - _int(layout["right"]), None)
    size = _size(file, p, file.lines(p))
    for at, _to, piece in _walk(file, p, shown(p).split("\n")[0], size):
        if (typed := re.search(r"_{8,}", piece)) is not None:
            start = left + at + round(typed.start() * size * 10)
            return Stroke(start, start + round(len(typed.group()) * size * 10), None)
    tabs = [r for r in live(p, f"{_W}r") if _ruled_tab(file, r, p)]
    steps = [s for s in _walk(file, p, shown(p).split("\n")[0], size) if s[2] == "\t"]
    return Stroke(left + steps[0][0], left + steps[-1][1], None) if tabs and steps else None


def _ruled_tab(file: File, r: Element, p: Element) -> bool:
    return next(live(r, f"{_W}tab"), None) is not None and file.run(r, p, [])[0]["underline"]


# -- the signature block ----------------------------------------------------------------------------------------


def signature(m: Measure) -> Signature | None:
    start, wide = len(opening(m)), text_width(m)
    near: list[tuple[Element, list[Line]]] = []
    for el, lines in m.blocks[start:]:
        if el.tag == f"{_W}tbl":
            if (found := _signing_table(m, el, wide)) is not None:
                return found
            near = []
        elif any(x.body or x.level for x in lines):
            near = []
        elif any(x.words for x in lines):
            near.append((el, lines))
            if (found := _signing_text(m.file, near, wide)) is not None:
                return found
    return None


def _to_sign(file: File, p: Element, in_table: bool) -> bool:
    """Whether a paragraph is, or stands under, a line to sign on."""
    text = shown(p).strip()
    if SIGNED.fullmatch(text) or (len(text.split()) < 3 and any(_ruled_tab(file, r, p) for r in live(p, f"{_W}r"))):
        return True
    return in_table and any(_side_of(file, p, s) for s in ("top", "bottom"))


def _side_of(file: File, p: Element, side: str) -> bool:
    edges = p.find(f"{_W}pPr/{_W}pBdr")
    el = _side(edges, side)
    return el is not None and bool(_said(el))


def _signing_table(m: Measure, tbl: Element, wide: int) -> Signature | None:
    file, rows = m.file, [_cells(r) for r in table_rows(tbl)]
    columns = max((len(r) for r in rows), default=0)
    if not 0 < columns <= 3 or len(rows) > 8:
        return None
    pr = tbl.find(f"{_W}tblPr")
    edges = _Edges([pr, *(s.find(f"{_W}tblPr") for s in fc._chain(file.styles, fc._val(pr, "tblStyle", "val")))], rows)
    flat = [(r, k, c) for r in rows for k, c in enumerate(r)]
    short = [(r, k, c) for r, k, c in flat if all(len(shown(p).split()) < BODY_WORDS for p in live(c, f"{_W}p"))]
    if len(short) < len(flat) or {LEFT, RIGHT, MIDDLE} & set(edges.places()):
        return None  # a paragraph of text in a cell, or a table ruled as one of figures is
    signed = [x for x in flat if any(_to_sign(file, p, True) for p in live(x[2], f"{_W}p"))]
    if not signed and (low := edges.under()) is not None and low[2] - low[1] + 1 < len(rows[low[0]]):
        on_it = rows[low[0]][low[2]]  # a line under some of a row's cells and not others, and no sum stands on it
        signed = [] if any(x.isdigit() for x in shown(on_it)) else [(rows[low[0]], low[2], on_it)]
    full = {id(c): sum(bool(shown(p).strip()) for p in live(c, f"{_W}p")) for _r, _k, c in flat}
    if not signed and max(full.values(), default=0) < 3:
        return None
    row, at, _cell = signed[-1] if signed else max(flat, key=lambda x: (full[id(x[2])], x[1]))
    each = _lefts(_starts(pr, sum(_widths(tbl, pr, row, wide)), wide), _widths(tbl, pr, row, wide))
    place = next(n for n, t in enumerate(x for x, _l in m.blocks if x.tag == f"{_W}tbl") if t is tbl)
    return Signature(place, columns, bool(signed), _half(sum(each[at]) // 2, wide))


def _signing_text(file: File, near: list[tuple[Element, list[Line]]], wide: int) -> Signature | None:
    el, lines = near[-1]
    layout = fc.layout_of(el, file.styles)
    steps = [s for s in _walk(file, el, shown(el).split("\n")[0], _size(file, el, lines)) if s[2].strip()]
    at = steps[0][0] if steps else _int(layout["left"])
    if _to_sign(file, el, False):
        ends = _drawn_in(file, el, 0, wide)
        return Signature(None, 1, True, _half((ends.start + ends.end) // 2 if ends else at, wide))
    placed = [max(x.indent + x.first, 0) for _el, held in near[-3:] for x in held if x.words]
    right = [x for x in placed if x >= 0.4 * wide]
    return Signature(None, 1, False, "right") if len(right) == len(placed) > 2 else None


def _half(at: int, wide: int) -> str:
    return "left" if at < 0.45 * wide else "right" if at > 0.55 * wide else "middle"


# -- what differs -----------------------------------------------------------------------------------------------


def captions(mine: Measure, theirs: Measure, a: Caption | None, b: Caption | None) -> Found:
    """The captions' differences, in the order a reader sees them, and what could not be measured."""
    if b is None:
        return [], []
    kinds = ["none found" if c is None else "a table" if c.table else "text set with tabs" for c in (a, b)]
    if a is None or a.table != b.table:
        return [_is("caption", kinds[0], kinds[1])], []
    wide, want = text_width(mine), text_width(theirs)
    out: list[str] = []
    unknown = [] if b.table or (a.known and b.known) else ["where the right side of the caption begins"]
    if a.table and len(a.widths) != len(b.widths):
        out.append(_is("caption columns", str(len(a.widths)), str(len(b.widths))))
    elif not unknown and any(_apart(x, y, wide, want) for x, y in zip(a.widths, b.widths, strict=True)):
        name = "caption column widths" if a.table else "caption, where its right side begins"
        out.append(_is(name, _inches(*a.widths), _inches(*b.widths)))
    return out + _lines(a, b, wide, want) + _heights(a, b) + _in_capitals(a, b), unknown


def _in_capitals(a: Caption, b: Caption) -> list[str]:
    out = []
    for n, (x, y) in enumerate(zip(a.capitals, b.capitals, strict=False)):
        if abs(x - y) >= 0.5 or (min(x, y) == 0 and max(x, y) >= 0.25):
            where = f", column {n + 1}" if a.table else ""
            out.append(_is(f"caption{where}, lines that begin in capitals", *(_share(v) for v in (x, y))))
    return out


def _share(of: float) -> str:
    return "none" if of == 0 else "all" if of == 1 else "some" if of < 0.75 else "most"


def _lines(a: Caption, b: Caption, wide: int, want: int) -> list[str]:
    out = []
    if set(a.drawn) != set(b.drawn):
        out.append(_is("caption lines", _places(a), _places(b)))
    heavy = {k: (a.drawn[k], b.drawn[k]) for k in a.drawn if k in b.drawn and a.drawn[k] and b.drawn[k]}
    thick = [(x, y) for x, y in heavy.values() if abs(_float(x.split()[0]) - _float(y.split()[0])) >= 0.5
             or ("double" in x) != ("double" in y)]  # fmt: skip
    if thick:
        out.append(_is("caption lines' thickness", thick[0][0], thick[0][1]))
    if a.under is None or b.under is None or a.under.cells == b.under.cells is not None:
        return out  # the same cells: where the line ends is the columns' widths, said already
    if _apart(a.under.end, b.under.end, wide, want) or _apart(a.under.start, b.under.start, wide, want):
        out.append(_is("the line under the caption", _runs(a.under, wide), _runs(b.under, want)))
    return out


def _runs(x: Stroke, wide: int) -> str:
    end = "the right margin" if abs(x.end - wide) <= WIDTH else f"{x.end / 1440:.2f} inches"
    return f"from {'the left margin' if abs(x.start) <= WIDTH else f'{x.start / 1440:.2f} inches'} to {end}"


def _places(c: Caption) -> str:
    return " and ".join(k for k in (OVER, UNDER, MIDDLE, LEFT, RIGHT) if k in c.drawn) or "none drawn"


def _heights(a: Caption, b: Caption) -> list[str]:
    out = []
    if a.margins and any(abs(x - y) > CELL for x, y in zip(a.margins, b.margins, strict=True)):
        out.append(_is("caption cell margins (top, bottom, left, right)", _inches(*a.margins), _inches(*b.margins)))
    if a.pitch and b.pitch and abs(a.pitch - b.pitch) >= 1.5:
        out.append(_is("caption line spacing", f"{a.pitch:g} pt", f"{b.pitch:g} pt"))
    if a.gap is not None and b.gap is not None and abs(a.gap - b.gap) >= GAP_PT:
        out.append(_is("space between the caption's groups of lines", f"{a.gap:g} pt", f"{b.gap:g} pt"))
    if a.exact != b.exact:
        out.append(
            _is("caption row height", *("held to an exact height" if x.exact else "free to grow" for x in (a, b)))
        )
    else:
        # Rows held open past what is in them: a longer caption fills them, so each is judged by the other's words too.
        full = max(a.content, b.content) * 20
        if abs(max(a.held, full) - max(b.held, full)) > HEIGHT:
            said = (f"at least {x.held / 1440:.2f} inches" if x.held else "not set" for x in (a, b))
            out.append(_is("caption row height", *said))
    return out


def signatures(a: Signature | None, b: Signature | None) -> list[str]:
    if b is None or (a is not None and a.say() == b.say()):
        return []
    none = "none set apart (no table, no line to sign on, nothing on the right)"
    return [_is("signature block", none if a is None else a.say(), b.say())]


def _apart(x: int, y: int, wide: int, want: int) -> bool:
    """Whether two lengths differ, and not only as the two pages' text widths do: that is the margin's difference."""
    return abs(x - y) > WIDTH and abs(x * want / max(wide, 1) - y) > WIDTH


def _is(where: str, *said: str) -> str:
    return f"{where}: {said[0]} here; {said[1]} in the example"


def _inches(*values: Any) -> str:
    return ", ".join(f"{v / 1440:.2f}" for v in values) + " inches"


def _int(value: str | None) -> int:
    return int(_float(value))


def _float(value: str | None) -> float:
    try:
        return float(value or "0")
    except ValueError:
        return 0.0


__all__ = ["Caption", "Signature", "caption", "captions", "opening", "signature", "signatures", "text_width"]
