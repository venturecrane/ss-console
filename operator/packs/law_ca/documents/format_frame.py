"""What stands round the text on every page of a Word file: its line numbers, its headers and its footers.

WHY (2026-12-16). An attorney compared the pages of a delivered discovery set in which nothing was named: its line
numbers stood in another place than his, and its footer had no title.

Line numbers are Word's own (a section's lnNumType) or a column of rising figures in the header, typed or numbered
by Word, in a text box of either drawing format, a paragraph frame or the header's own text. A footer is the order
of what it holds: a page number, a line drawn across, a line of text. No word of either document is returned.
"""

from __future__ import annotations

import re
from collections.abc import Iterator
from dataclasses import dataclass

from packs.law_ca.documents import format_check as fc
from packs.law_ca.documents import rendered
from packs.law_ca.documents.format_measure import Element, File, Measure, on, shown, usual
from packs.law_ca.documents.format_measure import _live as live

_W = fc.W
_WP = "{http://schemas.openxmlformats.org/drawingml/2006/wordprocessingDrawing}"
_WPS = "{http://schemas.microsoft.com/office/word/2010/wordprocessingShape}"
_A = "{http://schemas.openxmlformats.org/drawingml/2006/main}"
_V = "{urn:schemas-microsoft-com:vml}"
BOX = f"{_W}txbxContent"
NATURAL = 1.15  # a font's own line, as a share of its size
EMU = 635  # in a twentieth of a point
INSET = 144  # a text box's own margin where it names none, in twentieths of a point
#: The fewest rising figures that number a page's lines.
FEWEST = 5
#: How far two sets of line numbers may stand from each other, in twentieths of a point, and be in one place.
PLACE = 100
OWN, TYPED = "Word's own line numbering", "a column of numbers in the header"
NUMBER, RULE, TEXT, PICTURE = "a page number", "a line across", "a line of text", "a picture"
BESIDE = "a page number with text beside it"
NOTHING = "nothing"
Differs = tuple[str, str, str]  # (what, as it is in the draft, as it is in the example)


# -- line numbers -----------------------------------------------------------------------------------------------


@dataclass
class Numbers:
    kind: str
    edge: int | None  # from the page's left edge to the numbers' right edge, in twentieths of a point
    text: int | None  # from that edge to the text
    first: int
    last: int | None  # None for Word's own: as many as the page has lines
    step: int
    pitch: float | None  # points from one to the next, None for Word's own: the text's
    top: int | None = None  # from the page's top edge to the first, where the file says it
    under: int | None = None  # from the top margin to it

    def place(self) -> str:
        if self.edge is None or self.text is None:
            return ""
        return f"ending {self.edge / 1440:.2f} inches from the page's edge and {self.text / 1440:.2f} from the text"

    def count(self) -> str:
        by = "" if self.step == 1 else f" by {self.step}"
        return f"{self.first} to {self.last}{by}" if self.last is not None else f"from {self.first}{by}"

    def say(self) -> str:
        return ", ".join(x for x in (self.kind, self.count(), self.place()) if x)


def numbers(m: Measure) -> Numbers | None:
    """The line numbers on the pages after the first, or on page 1 when only it has any."""
    file, margin = m.file, m.page.get("left margin", 0)
    for kind in ("default", "first") if file.own_first() else ("default",):
        root = file.corner("header", kind)
        found = next(_columns(file, root), None) if root is not None else None
        if root is not None and found is not None:
            out = _typed(file, root, *found, margin)
            down, above = _down(root, *found[:2]), m.page.get("top margin", 0)
            if down is not None:
                out.top = down[0] + (above if down[1] else 0)
                out.under = out.top - above
            return out
    for el in file.root.iter(f"{_W}lnNumType"):
        step = _int(el.get(f"{_W}countBy"))
        if step > 0:
            away = _int(el.get(f"{_W}distance")) or 360  # Word's own choice is a quarter of an inch
            return Numbers(OWN, margin - away, away, _int(el.get(f"{_W}start")) + 1, None, step, None)
    return None


def _columns(file: File, root: Element) -> Iterator[tuple[Element, list[Element], list[int]]]:
    """Each container in a header whose text is a column of rising figures: (it, its paragraphs, the figures)."""
    boxes = list(live(root, BOX))
    inside = {id(p) for box in boxes for p in live(box, f"{_W}p")}
    plain = [p for p in live(root, f"{_W}p") if id(p) not in inside]
    labels = rendered.of_root(root, fc.part(file.parts, rendered.PART))
    for box, paras in [*((b, list(live(b, f"{_W}p"))) for b in boxes), (root, plain)]:
        skip = {id(b) for b in live(root, BOX) if b is not box}
        said = " ".join(shown(p, skip) for p in paras).split()
        if not said:
            said = [x.text.strip(" .)") for p in paras if (x := labels.get(id(p))) is not None]
        figures = [int(x) for x in said if x.isdigit()]
        steps = {b - a for a, b in zip(figures, figures[1:], strict=False)}
        if len(figures) >= FEWEST and len(figures) == len(said) and len(steps) == 1 and min(steps) > 0:
            yield box, paras, figures


def _typed(file: File, root: Element, box: Element, paras: list[Element], figures: list[int], margin: int) -> Numbers:
    skip = {id(b) for b in live(root, BOX) if b is not box}
    full = [p for p in paras if shown(p, skip).strip()] or paras
    line = file.lines(full[0])[0]
    size = line.size or _mark_size(file, full[0])
    apart = usual([_pitch(file, p, size, len(full) > 1) for p in full])
    edge = _edge(file, root, box, full[0], line.align, size, margin)
    return Numbers(TYPED, edge, None if edge is None else margin - edge, figures[0], figures[-1],
                   figures[1] - figures[0], apart)  # fmt: skip


def _mark_size(file: File, p: Element) -> float:
    """The size of a paragraph's own mark: how tall it stands when it holds no words."""
    size = file.run_value([p.find(f"{_W}pPr/{_W}rPr"), *fc.run_layers(p, p, file.styles)[1:]], "sz") or "20"
    return _int(size) / 2


def _pitch(file: File, p: Element, size: float, alone: bool) -> float:
    """How far a paragraph's line stands from the next, in points; ``alone``: its own space stands between them."""
    layout = fc.layout_of(p, file.styles)
    line, rule, space = _int(layout["line"]), layout["lineRule"], _int(layout["before"]) + _int(layout["after"])
    own = NATURAL * size
    high = line / fc.SINGLE * own if rule == "auto" else abs(line) / 20 if rule == "exact" else max(line / 20, own)
    return round(high + (space / 20 if alone else 0), 1)


def _down(root: Element, box: Element, paras: list[Element]) -> tuple[int, bool] | None:
    """(how far down the numbers' box begins, its own top margin with it; whether from the top margin and not the
    page's edge), read off the file; None where it names another start."""
    if box is root:
        frame = paras[0].find(f"{_W}pPr/{_W}framePr")
        anchor = frame.get(f"{_W}vAnchor") if frame is not None else None
        return (_int(frame.get(f"{_W}y")), anchor == "margin") if frame is not None and anchor in MARGINS else None
    shape = _shape_of(root, box)
    if (
        shape is None
        or shape.tag in (f"{_V}group", f"{_WP}inline")
        or any(x.tag.endswith("}wgp") for x in shape.iter())
    ):
        return None
    if shape.tag == f"{_WP}anchor":
        at, body = shape.find(f"{_WP}positionV"), next(shape.iter(f"{_WPS}bodyPr"), None)
        offset, relative = (at.findtext(f"{_WP}posOffset"), at.get("relativeFrom")) if at is not None else (None, None)
        inset = body.get("tIns") if body is not None else None
        by = _int(offset.strip()) // EMU if offset is not None else None
        own = _int(inset) // EMU if inset is not None else INSET // 2
    else:
        style = _style(shape)
        relative, by = style.get("mso-position-vertical-relative"), _length(style.get("margin-top") or style.get("top"))
        words = shape.find(f"{_V}textbox")
        inset = ((words.get("inset") if words is not None else None) or "").split(",") + [""]
        own = _length(inset[1]) if inset[1].strip() else INSET // 2
        by = None if style.get("mso-position-vertical") not in (None, "absolute") else by
    return (by + (own or 0), relative == "margin") if by is not None and relative in MARGINS else None


MARGINS = ("page", "margin")


def _style(shape: Element) -> dict[str, str]:
    return {k.strip(): v.strip() for k, _c, v in (x.partition(":") for x in (shape.get("style") or "").split(";"))}


def _edge(file: File, root: Element, box: Element, p: Element, align: str, size: float, margin: int) -> int | None:
    """Where the numbers' right edge stands, from the page's left edge; None where the file does not say."""
    layout = fc.layout_of(p, file.styles)
    place: tuple[int, int | None, int, int] | None
    if box is not root:
        place = _box(_shape_of(root, box), margin)
    elif (frame := p.find(f"{_W}pPr/{_W}framePr")) is not None:
        place = _frame(frame, margin)
    else:
        place = (margin, None, 0, 0)
    if place is None:
        return None
    left, width, inset, outset = place
    digits = int(size * 20)  # two figures, each half as wide as the type is high
    if align in ("right", "centered"):
        if width is None:
            return None
        right = left + width - outset - _int(layout["right"])
        return right if align == "right" else (left + inset + right + digits) // 2
    return left + inset + _int(layout["left"]) + _int(layout["first"]) + digits


def _shape_of(root: Element, box: Element) -> Element | None:
    """The drawn object a text box stands in: its anchor, or the VML shape."""
    found = None
    for el in root.iter():
        if el.tag in (f"{_WP}anchor", f"{_WP}inline") or (
            el.tag.startswith(_V) and el.tag != f"{_V}textbox" and el.get("style")
        ):
            if any(x is box for x in el.iter(BOX)):
                found = (
                    found if found is not None and found.tag == f"{_V}group" else el
                )  # a group's parts are placed in it
    return found


def _from(relative: str, margin: int) -> int | None:
    """Where an object's distance is counted from, from the page's left edge."""
    known = {"page": 0, "leftMargin": 0, "left-margin-area": 0, "margin": margin, "column": margin, "text": margin,
             "character": margin, "char": margin}  # fmt: skip
    return known.get(relative)


def _box(shape: Element | None, margin: int) -> tuple[int, int | None, int, int] | None:
    """(left edge from the page's, width, the box's own left and right margins), or None."""
    if (
        shape is None
        or shape.tag in (f"{_V}group", f"{_WP}inline")
        or any(x.tag.endswith("}wgp") for x in shape.iter())
    ):
        return None
    if shape.tag == f"{_WP}anchor":
        at, size = shape.find(f"{_WP}positionH"), shape.find(f"{_WP}extent")
        if at is None or size is None:
            return None
        body = next(shape.iter(f"{_WPS}bodyPr"), None)
        own = [INSET if body is None or (v := body.get(k)) is None else _int(v) // EMU for k in ("lIns", "rIns")]
        relative, width = at.get("relativeFrom") or "", _int(size.get("cx")) // EMU
        offset = at.findtext(f"{_WP}posOffset")
        start = _aligned(at.findtext(f"{_WP}align"), relative, width, margin) if offset is None else None
        zero = _from(relative, margin)
        left = start if offset is None else None if zero is None else zero + _int(offset.strip()) // EMU
        return None if left is None else (left, width, own[0], own[1])
    style = _style(shape)
    width, relative = _length(style.get("width")), style.get("mso-position-horizontal-relative") or "text"
    if width is None:
        return None
    side = style.get("mso-position-horizontal")
    if side not in (None, "absolute"):
        left = _aligned(side, relative, width, margin)
    else:
        zero, offset_by = _from(relative, margin), _length(style.get("margin-left") or style.get("left") or "0")
        left = None if zero is None or offset_by is None else zero + offset_by
    words = shape.find(f"{_V}textbox")
    inset = (words.get("inset") if words is not None else None) or ""
    own = [INSET if not x.strip() else _length(x) or 0 for x in (inset.split(",") + [""] * 4)[:3]]
    return None if left is None else (left, width, own[0], own[2])


def _aligned(side: str | None, relative: str, width: int, margin: int) -> int | None:
    zero = _from(relative, margin)
    if zero is not None and side == "left":
        return zero
    if side == "right" and relative in ("leftMargin", "left-margin-area"):
        return margin - width
    return None


def _frame(frame: Element, margin: int) -> tuple[int, int | None, int, int] | None:
    zero = _from(frame.get(f"{_W}hAnchor") or "page", margin)
    width = _int(frame.get(f"{_W}w")) or None
    if zero is None or frame.get(f"{_W}xAlign") not in (None, "left"):
        return None
    return zero + _int(frame.get(f"{_W}x")), width, 0, 0


def _length(value: str | None) -> int | None:
    """A VML length in twentieths of a point; a bare number is in pixels, as VML writes one."""
    found = re.fullmatch(r"\s*(-?[\d.]+)\s*(pt|in|cm|mm|px|emu)?\s*", value or "")
    if found is None:
        return None
    each = {"pt": 20, "in": 1440, "cm": 1440 / 2.54, "mm": 1440 / 25.4, "px": 15, "emu": 1 / EMU, None: 15}
    try:
        return round(float(found.group(1)) * each[found.group(2)])
    except ValueError:
        return None


def numbering(mine: Measure, theirs: Measure) -> list[Differs]:
    a, b = numbers(mine), numbers(theirs)
    if a is None and b is None:
        return []
    if a is None or b is None or a.kind != b.kind:
        return [("line numbers", a.say() if a is not None else "none", b.say() if b is not None else "none")]
    out: list[Differs] = []
    if _moved((a.edge, b.edge), (a.text, b.text)):
        out.append(("line numbers' place", a.place(), b.place()))
    if a.top is not None and b.top is not None and _moved((a.top, b.top), (a.under, b.under)):
        was, want = (f"{x / 1440:.2f} inches below the page's edge" for x in (a.top, b.top))
        out.append(("line numbers' start", was, want))
    if a.count() != b.count():
        out.append(("line numbers", a.count(), b.count()))
    if a.pitch and b.pitch and abs(a.pitch - b.pitch) > 1:
        out.append(("line numbers' spacing", f"{a.pitch:g} pt apart", f"{b.pitch:g} pt"))
    on_one = [_on_page_one(m.file) for m in (mine, theirs)]
    if a.kind == TYPED and on_one[0] != on_one[1]:
        was, want = ("numbered" if x else "none" for x in on_one)
        out.append(("line numbers on page 1", was, want))
    return out


def _moved(*distances: tuple[int | None, int | None]) -> bool:
    """Whether the numbers stand elsewhere, by their distance from the page's edge and from the margin. A wrong margin
    changes one of the two by itself, and is named itself; a distance the file does not say is not guessed."""
    return all(x is not None and y is not None and abs(x - y) > PLACE for x, y in distances)


def _on_page_one(file: File) -> bool:
    root = file.corner("header", "first" if file.own_first() else "default")
    return root is not None and next(_columns(file, root), None) is not None


# -- headers and footers ----------------------------------------------------------------------------------------


def corners(file: File) -> dict[str, str]:
    """What each header and footer holds, by "first page header", "header", "first page footer" and "footer"; and
    how a footer's text is aligned, by "footer text alignment"."""
    out: dict[str, str] = {}
    for part, held in (("header", _header), ("footer", _footer)):
        rest = file.corner(part, "default")
        first = file.corner(part, "first") if file.own_first() else rest
        out[f"first page {part}"], out[part] = held(file, first), held(file, rest)
        if part == "footer" and (TEXT in out[part] or BESIDE in out[part]) and rest is not None:
            out["footer text alignment"] = _text_align(file, rest)
    return out


def _header(file: File, root: Element | None) -> str:
    """What a header holds besides its line numbers, which are said on their own."""
    if root is None:
        return NOTHING
    if any(_fields(p) & PAGE for p in live(root, f"{_W}p")):
        return NUMBER
    column = next(_columns(file, root), None)
    own = {id(p) for p in column[1]} if column else set()
    holder = _shape_of(root, column[0]) if column and column[0] is not root else None
    inside = {id(x) for x in holder.iter()} if holder is not None else set()
    drawn = any(not any(id(x) in inside for x in el.iter()) for tag in DRAWN for el in live(root, tag))
    return "words or a picture" if drawn or shown(root, own).strip() else NOTHING


DRAWN = (f"{_W}drawing", f"{_W}pict")
PAGE, COUNTED = {"PAGE"}, {"PAGE", "NUMPAGES", "SECTIONPAGES"}


def _fields(p: Element) -> set[str]:
    """Which page and count fields a paragraph holds."""
    codes = ["".join(t.text or "" for t in live(p, f"{_W}instrText"))]
    codes += [f.get(f"{_W}instr") or "" for f in live(p, f"{_W}fldSimple")]
    return {w for code in codes for w in code.upper().split()} & COUNTED


def _footer(file: File, root: Element | None) -> str:
    """What a footer holds, in order from its top."""
    out: list[str] = []
    ruled = {id(next(live(t, f"{_W}p"), None)) for t in live(root, f"{_W}tbl") if file.table(t).lines["top"]} \
        if root is not None else set()  # fmt: skip
    for p in live(root, f"{_W}p") if root is not None else ():
        out += [RULE] if id(p) in ruled else []
        out += _items(file, p)
    said = [x for x, before in zip(out, [None, *out], strict=False) if x != before]
    return ", then ".join(said) or NOTHING


def _items(file: File, p: Element) -> list[str]:
    boxes = [id(b) for b in live(p, BOX)]
    counts = _results(p)
    words = shown(p, {*boxes, *counts}).split()
    fields = _fields(p) if not boxes else {"PAGE"} & {w for r in _own_runs(p, set(boxes)) for w in _fields(r)}
    out = [RULE] if _border(file, p, "top") else []
    out += [
        RULE if _across(el) else PICTURE for tag in DRAWN for el in live(p, tag) if next(live(el, BOX), None) is None
    ]
    spoken = sum(any(c.isalpha() for c in w) for w in words)
    if words and all(set(w) <= set("_-—–") for w in words) and len("".join(words)) >= 10:
        out.append(RULE)
    elif "PAGE" in fields:
        out.append(BESIDE if spoken else NUMBER)
    elif spoken:
        out.append(TEXT)
    return out + ([RULE] if _border(file, p, "bottom") else [])


def _own_runs(p: Element, boxes: set[int]) -> Iterator[Element]:
    """A paragraph's runs but for those that hold a text box."""
    return (r for r in live(p, f"{_W}r", into=False) if not any(id(b) in boxes for b in live(r, BOX)))


def _results(p: Element) -> set[int]:
    """The id() of each run and simple field that shows a page number or a count of pages."""
    out = {id(f) for f in live(p, f"{_W}fldSimple") if set((f.get(f"{_W}instr") or "").upper().split()) & COUNTED}
    code, shows = "", False
    for r in live(p, f"{_W}r"):
        for el in r:
            kind = el.get(f"{_W}fldCharType") if el.tag == f"{_W}fldChar" else None
            code = "" if kind == "begin" else code + (el.text or "") if el.tag == f"{_W}instrText" else code
            shows = False if kind in ("begin", "end") else True if kind == "separate" else shows
        if shows and set(code.upper().split()) & COUNTED:
            out.add(id(r))
    return out


def _border(file: File, p: Element, side: str) -> bool:
    for layer in fc._p_layers(p, file.styles):
        edges = layer.find(f"{_W}pBdr") if layer is not None else None
        if edges is not None and edges.find(f"{_W}{side}") is not None:
            return on(fc._val(edges, side, "val")) and fc._val(edges, side, "val") != "nil"
    return False


def _across(el: Element) -> bool:
    """Whether a drawn object is a line across: much wider than it is high."""
    size = next(el.iter(f"{_WP}extent"), None)
    if size is not None:
        wide, high = _int(size.get("cx")) // EMU, _int(size.get("cy")) // EMU
        return wide > 1440 and high < 120
    for shape in el.iter():
        if shape.tag == f"{_V}line":
            ends = [[_length(v) or 0 for v in (shape.get(k) or "0,0").split(",")][:2] for k in ("from", "to")]
            return abs(ends[0][0] - ends[1][0]) > abs(ends[0][-1] - ends[1][-1])
        if shape.tag.startswith(_V) and (style := shape.get("style")):
            got = dict(x.split(":", 1) for x in style.replace(" ", "").split(";") if ":" in x)
            return (_length(got.get("width")) or 0) > 1440 and (_length(got.get("height")) or 0) < 120
    return False


def _text_align(file: File, root: Element) -> str:
    found = (p for p in live(root, f"{_W}p") if {TEXT, BESIDE} & set(_items(file, p)))
    p = next(found, None)
    return file.align(p, []) if p is not None else "left"


def around(mine: Measure, theirs: Measure) -> list[Differs]:
    """The headers' and footers' differences; one that page 1 shares with the pages after it is said once."""
    a, b = corners(mine.file), corners(theirs.file)
    out: list[Differs] = []
    for where, want in b.items():
        was, rest = a.get(where), where.removeprefix("first page ")
        if was is None or was == want or (rest != where and (was, want) == (a[rest], b[rest])):
            continue
        out.append((where, was, want))
    return out


def _int(value: str | None) -> int:
    try:
        return int(float(value or "0"))
    except ValueError:
        return 0


__all__ = ["Numbers", "around", "corners", "numbering", "numbers"]
