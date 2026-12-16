"""What a Word file's formatting is, measured from its structure: what format_named.py compares.

Nothing here knows a kind of document, a section's title or a phrase. A paragraph of BODY_WORDS words or more,
not wholly in bold, underline or capitals and not in a table, is body text; what stands before the first one is
the opening block, after the last one the closing block; a short wholly emphasised paragraph between them is a
heading. Each value is the effective one, as format_check.py resolves it (the run, its character style, the
paragraph style, a table's own style, the defaults). No words leave this module: a line is its position, its
emphasis and its shape. The standard library only, as format_check.py.
"""

from __future__ import annotations

import io
import zipfile
from collections import Counter
from collections.abc import Collection, Iterator
from dataclasses import dataclass, field
from typing import Any

# stdlib ElementTree for the reason format_check.py gives; every part is read through format_check.part().
from xml.etree import ElementTree  # nosemgrep: python.lang.security.use-defused-xml.use-defused-xml

from packs.law_ca.documents import format_check as fc

_W = fc.W
_R = "{http://schemas.openxmlformats.org/officeDocument/2006/relationships}"
_A = "{http://schemas.openxmlformats.org/drawingml/2006/main}"
_FALLBACK = "{http://schemas.openxmlformats.org/markup-compatibility/2006}Fallback"
Element = ElementTree.Element
Layers = list[Element | None]
#: The fewest words a paragraph of body text has.
BODY_WORDS = 15
#: Space between two lines, in points, that sets them apart as a blank line does.
GAP_PT = 6.0
#: One blank line, in points: the unit a gap is said in.
LINE_PT = 12.0
NONE, PART, ALL = "none", "part", "all"
EMPHASIS = ("bold", "italic", "underline", "capitals")
BLANK, SPACE = "blank lines", "paragraph spacing"
#: How the names of Word's picture fonts begin: a letter typed in one is a mark on the page, not that letter.
PICTURES = ("symbol", "wingdings", "webdings")
OFF = ("0", "false", "off", "none")


@dataclass
class Line:
    """One line of a paragraph (a paragraph, or the part of it between two typed line breaks)."""

    words: int = 0
    emphasis: dict[str, str] = field(default_factory=dict)  # EMPHASIS -> NONE, PART or ALL of its words
    align: str = "left"
    indent: int = 0  # twentieths of a point, leading tabs counted at half an inch
    font: str = ""
    size: float = 0.0
    spacing: float = 1.0
    before: float = 0.0
    after: float = 0.0
    first: int = 0  # the first line's indent
    shape: str = ""  # "an email address", "initials divided by a slash", or ""
    digits: bool = False
    level: bool = False  # a heading by its style or outline level
    table: bool = False  # stands for a whole table
    number: int = 0  # its paragraph's, from 1, every one outside tables counted, blank ones too

    @property
    def body(self) -> bool:
        return self.words >= BODY_WORDS and not self.table and not self.level and not self.emphatic

    @property
    def emphatic(self) -> bool:
        return any(self.emphasis.get(k) == ALL for k in ("bold", "underline", "capitals"))


@dataclass
class Cell:
    align: str
    size: float
    font: str
    bold: str
    fill: str  # "" for none
    sides: dict[str, bool | None]  # a side's line as the cell itself sets it, None where its table decides
    empty: bool


@dataclass
class Table:
    rows: list[list[Cell]]
    lines: dict[str, bool]  # each side and the two inner directions, as the table or its style sets them

    @property
    def columns(self) -> int:
        return max((len(r) for r in self.rows), default=0)


@dataclass
class Measure:
    page: dict[str, int]
    header: dict[str, str]  # "first page header", "header", "first page footer", "footer" -> what it holds
    lines: list[Line]  # every line in order, blank ones and tables included
    tables: list[Table]


def usual(values: list[Any]) -> Any:
    """The most common value (the first met, of two as common), or None."""
    return Counter(values).most_common(1)[0][0] if values else None


def on(value: str | None) -> bool:
    return value is not None and value.lower() not in OFF


class _File:
    def __init__(self, parts: zipfile.ZipFile, root: Element) -> None:
        self.parts, self.root = parts, root
        self.styles = fc.of_file(parts, root)
        theme = fc.parse(fc.part(parts, "word/theme/theme1.xml"))
        self.theme = {}
        for which in ("major", "minor") if theme is not None else ():
            latin = theme.find(f".//{_A}{which}Font/{_A}latin") if theme is not None else None
            self.theme[which] = (latin.get("typeface") or "") if latin is not None else ""

    # -- properties ---------------------------------------------------------------------------------------------

    def run_value(self, layers: Layers, tag: str, *attrs: str) -> str | None:
        """The nearest layer's value of ``tag``; a toggle written with no value is on."""
        for layer in layers:
            el = layer.find(f"{_W}{tag}") if layer is not None else None
            if el is None:
                continue
            if not attrs:
                return el.get(f"{_W}val") or "1"
            found = next((v for a in attrs if (v := el.get(f"{_W}{a}"))), None)
            if found is not None:
                return found
        return None

    def run(self, r: Element, p: Element, table: Layers) -> tuple[dict[str, bool], float, str]:
        layers = fc.run_layers(r, p, self.styles)
        layers[-1:-1] = table  # a table's own style stands under the paragraph's style, above the defaults
        marks = {"bold": on(self.run_value(layers, "b")), "italic": on(self.run_value(layers, "i")),
                 "underline": on(self.run_value(layers, "u")), "capitals": on(self.run_value(layers, "caps"))}  # fmt: skip
        size = self.run_value(layers, "sz") or "20"
        font = self.run_value(layers, "rFonts", "asciiTheme", "ascii", "hAnsi") or ""
        themed = next((w for w in self.theme if font.startswith(w)), None)
        return marks, (int(size) / 2 if size.isdigit() else 0.0), (self.theme[themed] if themed else font)

    def align(self, p: Element, table: Layers) -> str:
        layers = fc._p_layers(p, self.styles)
        layers[-1:-1] = table
        value = self.run_value(layers, "jc") or "left"
        return {"start": "left", "end": "right", "both": "justified", "center": "centered"}.get(value, value)

    # -- paragraphs ---------------------------------------------------------------------------------------------

    def lines(self, p: Element, table: Layers | None = None, r_table: Layers | None = None) -> list[Line]:
        """A paragraph's lines: one, or one more for each line break typed in it."""
        layout = fc.layout_of(p, self.styles)
        pieces: list[list[tuple[Element, str]]] = [[]]
        for r in _live(p, f"{_W}r"):
            for child in r:
                if (
                    child.tag == f"{_W}br"
                    and child.get(f"{_W}type") in (None, "textWrapping")
                    or child.tag == f"{_W}cr"
                ):
                    pieces.append([])
                elif (text := _text(child)) is not None:
                    pieces[-1].append((r, text))
        out = [self._line(p, piece, layout, r_table or []) for piece in pieces]
        for line in out:
            line.align = self.align(p, table or [])
            line.spacing = fc.spacing_of(p, self.styles)
            line.level = fc._level(p, self.styles) is not None
        out[0].before, out[-1].after = _pt(layout["before"]), _pt(layout["after"])
        out[0].first = _int(layout["first"])
        return out

    def _line(self, p: Element, piece: list[tuple[Element, str]], layout: dict[str, str], table: Layers) -> Line:
        text = "".join(t for _r, t in piece)
        said = text.strip()
        line = Line(words=len(said.split()), digits=any(c.isdigit() for c in said), shape=_shape(said))
        line.indent = _int(layout["left"]) + 720 * (len(text) - len(text.lstrip("\t")))
        seen: dict[str, set[bool]] = {k: set() for k in EMPHASIS}
        sizes: Counter[float] = Counter()
        fonts: Counter[str] = Counter()
        for r, t in piece:
            letters = sum(c.isalnum() for c in t)
            if not letters:
                continue
            marks, size, font = self.run(r, p, table)
            for key, value in marks.items():
                seen[key].add(value)
            sizes[size] += letters
            fonts[font] += letters
        line.emphasis = {k: PART if len(v) == 2 else ALL if v == {True} else NONE for k, v in seen.items()}
        typed = [c for c in said if c.isalpha()]
        if len(typed) >= 3 and all(c.isupper() for c in typed) and not line.shape:
            line.emphasis["capitals"] = ALL
        line.size = sizes.most_common(1)[0][0] if sizes else 0.0
        line.font = fonts.most_common(1)[0][0] if fonts else ""
        return line

    # -- tables -------------------------------------------------------------------------------------------------

    def table(self, tbl: Element) -> Table:
        pr = tbl.find(f"{_W}tblPr")
        chain = list(fc._chain(self.styles, fc._val(pr, "tblStyle", "val")))
        borders = [pr, *(s.find(f"{_W}tblPr") for s in chain)]
        lines = {side: on(_side(borders, "tblBorders", side)) for side in (*SIDES, "insideH", "insideV")}
        look = pr.find(f"{_W}tblLook") if pr is not None else None
        heads = look is not None and (look.get(f"{_W}firstRow") == "1" or _int(look.get(f"{_W}val"), 16) & 0x20 != 0)
        rows = []
        for n, row in enumerate(table_rows(tbl)):
            first = [f for s in chain for f in s.findall(f"{_W}tblStylePr") if f.get(f"{_W}type") == "firstRow"]
            styled = [*(first if n == 0 and heads else []), *chain]
            rows.append([self._cell(tc, styled) for tc in _live(row, f"{_W}tc", into=False)])
        return Table(rows, lines)

    def _cell(self, tc: Element, styled: list[Element]) -> Cell:
        p_table = [s.find(f"{_W}pPr") for s in styled]
        r_table = [s.find(f"{_W}rPr") for s in styled]
        lines = [x for p in _live(tc, f"{_W}p") for x in self.lines(p, p_table, r_table) if x.words]
        own = tc.find(f"{_W}tcPr")
        fill = self.run_value([own, *(s.find(f"{_W}tcPr") for s in styled)], "shd", "fill") or ""
        sides = {side: None if (v := _side([own], "tcBorders", side)) is None else on(v) for side in SIDES}
        marks = {x.emphasis["bold"] for x in lines}
        return Cell(usual([x.align for x in lines]) or "left", usual([x.size for x in lines]) or 0.0,
                    usual([x.font for x in lines]) or "", marks.pop() if len(marks) == 1 else PART if marks else NONE,
                    "" if fill.lower() in ("", "auto", "ffffff") else fill.upper(), sides, not lines)  # fmt: skip

    # -- the page -----------------------------------------------------------------------------------------------

    def page(self) -> tuple[dict[str, int], dict[str, str]]:
        sections = list(self.root.iter(f"{_W}sectPr"))
        out: dict[str, int] = {}
        for tag, names in (("pgSz", {"w": "page width", "h": "page height"}),
                           ("pgMar", {s: f"{s} margin" for s in SIDES})):  # fmt: skip
            el = sections[0].find(f"{_W}{tag}") if sections else None
            for attr, name in names.items() if el is not None else ():
                out[name] = abs(_int(el.get(f"{_W}{attr}"))) if el is not None else 0
        rels = fc.parse(fc.part(self.parts, "word/_rels/document.xml.rels"))
        targets = {r.get("Id"): r.get("Target") or "" for r in rels} if rels is not None else {}
        first = any(on(self.run_value([s], "titlePg")) for s in sections)
        held = {}
        for part in ("header", "footer"):
            named = {ref.get(f"{_W}type"): self._held(targets.get(ref.get(f"{_R}id")) or "")
                     for s in reversed(sections) for ref in s.findall(f"{_W}{part}Reference")}  # fmt: skip
            held[part] = named.get("default", "nothing")
            held[f"first page {part}"] = named.get("first", "nothing") if first else held[part]
        return out, held

    def _held(self, target: str) -> str:
        root = fc.parse(fc.part(self.parts, target.lstrip("/") if target.startswith("/") else f"word/{target}"))
        if root is None:
            return "nothing"
        fields = " ".join([t.text or "" for t in root.iter(f"{_W}instrText")]
                          + [f.get(f"{_W}instr") or "" for f in root.iter(f"{_W}fldSimple")]).upper()  # fmt: skip
        if "PAGE" in fields.split():
            return "a page number"
        drawn = any(el.tag in (f"{_W}drawing", f"{_W}pict") for el in root.iter())
        return "words or a picture" if drawn or any((t.text or "").strip() for t in root.iter(f"{_W}t")) else "nothing"


SIDES = ("top", "bottom", "left", "right")


def _side(layers: Layers, tag: str, side: str) -> str | None:
    """The nearest layer's line on one side of a table or a cell, or None where none sets it."""
    names = {"left": ("left", "start"), "right": ("right", "end")}.get(side, (side,))
    for layer in layers:
        el = layer.find(f"{_W}{tag}") if layer is not None else None
        for name in names if el is not None else ():
            value = fc._val(el, name, "val")
            if value is not None:
                return "none" if value == "nil" else value
    return None


def _live(el: Element, tag: str, into: bool = True) -> Iterator[Element]:
    """Every ``tag`` under ``el`` as Word shows it: not a second copy kept for an older Word, not a tracked deletion;
    ``into``: whether one inside another is given too."""
    for child in el:
        if child.tag in (_FALLBACK, f"{_W}del"):
            continue
        if child.tag == tag:
            yield child
            if not into:
                continue
        yield from _live(child, tag, into)


def table_rows(tbl: Element) -> list[Element]:
    """A table's own rows, never those of a table inside a cell."""
    return list(_live(tbl, f"{_W}tr", into=False))


def blocks(root: Element) -> Iterator[Element]:
    """The body's paragraphs and tables in order (a content control's are the body's)."""
    for child in root:
        if child.tag in (f"{_W}p", f"{_W}tbl"):
            yield child
        elif child.tag != f"{_W}sectPr":
            yield from blocks(child)


def unsure(body: Element) -> set[int]:
    """The id() of each element of a parsed body whose typed words a page need not show: a field's result (the page
    shows what the renderer works out now), a cell merged into the one above it, a run in a font of pictures."""
    out: set[int] = set()
    open_fields: list[bool] = []  # each field not yet ended: whether its result has begun
    for el in body.iter():
        if el.tag == f"{_W}fldChar":
            kind = el.get(f"{_W}fldCharType")
            if kind == "begin":
                open_fields.append(False)
            elif open_fields and kind == "separate":
                open_fields[-1] = True
            elif open_fields and kind == "end":
                open_fields.pop()
        elif el.tag == f"{_W}t" and any(open_fields) or el.tag == f"{_W}fldSimple":
            out.add(id(el))
        elif el.tag == f"{_W}tc":
            merged = el.find(f"{_W}tcPr/{_W}vMerge")
            if merged is not None and merged.get(f"{_W}val") != "restart":
                out.add(id(el))
        elif el.tag == f"{_W}r":
            fonts = el.find(f"{_W}rPr/{_W}rFonts")
            if fonts is not None and (fonts.get(f"{_W}ascii") or "").lower().startswith(PICTURES):
                out.add(id(el))
    return out


def shown(el: Element, skip: Collection[int] = ()) -> str:
    """The words under ``el`` as Word shows them, a line for each paragraph, without the elements in ``skip``."""
    if id(el) in skip:
        return " "
    if el.tag == f"{_W}r" and on(fc._val(el.find(f"{_W}rPr"), "vanish", "val") or _set(el, "vanish")):
        return ""
    out = []
    for child in el:
        if child.tag in (_FALLBACK, f"{_W}del"):
            continue
        text = " " if child.tag in (f"{_W}br", f"{_W}cr") or id(child) in skip else _text(child)
        out.append(shown(child, skip) if text is None else text)
    return "".join(out) + ("\n" if el.tag == f"{_W}p" else "")


def _set(r: Element, toggle: str) -> str | None:
    """A toggle written on a run with no value: on."""
    return "1" if r.find(f"{_W}rPr/{_W}{toggle}") is not None else None


def _text(el: Element) -> str | None:
    if el.tag == f"{_W}t":
        return el.text or ""
    return {f"{_W}tab": "\t", f"{_W}noBreakHyphen": "-"}.get(el.tag)


def _shape(text: str) -> str:
    """A short line's shape, where its shape is what it is: no list of words."""
    halves = text.split("/")
    if len(halves) > 1 and len(text) <= 12 and " " not in text and all(h.isalpha() for h in halves):
        return "initials divided by a slash"
    return "an email address" if "@" in text and len(text.split()) < BODY_WORDS else ""


def _int(value: str | None, base: int = 10) -> int:
    try:
        return int(value or "0", base)
    except ValueError:
        return 0


def _pt(value: str) -> float:
    return _int(value) / 20


def opened(data: bytes) -> tuple[zipfile.ZipFile, Element] | None:
    """A Word file's parts and its document part, or None when it cannot be read."""
    try:
        parts = zipfile.ZipFile(io.BytesIO(data))
    except (zipfile.BadZipFile, OSError):
        return None
    root = fc.parse(fc.part(parts, "word/document.xml"))
    return (parts, root) if root is not None and root.find(f"{_W}body") is not None else None


def measure(data: bytes) -> Measure | None:
    """A Word file's formatting, or None when code cannot read it."""
    read = opened(data)
    if read is None:
        return None
    file = _File(*read)
    body = read[1].find(f"{_W}body")
    lines: list[Line] = []
    tables: list[Table] = []
    number = 0
    for el in blocks(body) if body is not None else ():
        if el.tag == f"{_W}tbl":
            tables.append(file.table(el))
            lines.append(Line(words=1, emphasis=dict.fromkeys(EMPHASIS, NONE), table=True))
        else:
            number += 1
            for line in (made := file.lines(el)):
                line.number = number
            lines += made
    page, header = file.page()
    return Measure(page, header, lines, tables)


__all__ = ["ALL", "BLANK", "EMPHASIS", "GAP_PT", "LINE_PT", "NONE", "PART", "SPACE", "Cell", "Line", "Measure",
           "Table", "blocks", "measure", "opened", "shown", "table_rows", "unsure", "usual"]  # fmt: skip
