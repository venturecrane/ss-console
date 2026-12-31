"""Which boxes are checked on a served form, read from the PDF's drawn lines in code ($0).

WHY (2026-11-30, cause 8 of the 12-02 list). Firms retype the Judicial Council
form in Word and print it to PDF. Every box and every X is then a vector stroke,
but each box sits 5 to 45 pt from where the official form puts it, by a
different amount per box (the form was reflowed). The pixel read
(``checkbox.py``) registers a page by ONE uniform shift, so no page of these
forms registered, nothing was counted, and the set was held for SMD. Three
tasks, 64 marked boxes each on two of them, were read by hand.

This read uses no geometry from the official form, so a reflowed page reads:

* a box is a stroked path about ``SIDE`` points square made only of straight,
  axis-aligned edges (a rectangle, or four edge lines in one path);
* it is keyed by the first word to its right on the same line ("1.1", "2.13";
  "(1)" and "(2)" for the Sec. 4(a) boxes), which must be one of the catalogue's
  numbers on that form page;
* it is marked when diagonal strokes of both slopes lie in it and together span
  it (the Word X, or a check drawn as a V), or a curve or a fill sits inside it;
* it is blank when nothing but its own outline is drawn in it. A box with any
  other stroke in it (one slash, a short tick) is neither: its page is unread.

A form page reads only when every catalogue box on it is found exactly once,
each marked or blank, and nothing else on it looks like a box; any other page
is left unread (never guessed), and the closed-list picture read (``box_read.py``) is its fallback.
It fills only the pages the pixel read could not register (:func:`fill`).
"""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any, Iterable, Mapping

from ...matter import pdf as matter_pdf
from .catalog import Catalogue
from .checkbox import PixelRead, form_page, geometry

SIDE = (7.5, 12.0)  # a box's side, in points
SQUARE = 1.2  # most a box's width and height may differ, in points
REACH = 1.5  # how far outside a box a mark's stroke may start or end, in points
SPAN = 0.5  # a mark's diagonals together cross at least this share of the box each way
TICK = 0.15  # a stroke shorter than this share of the box each way is not a diagonal
LABEL_GAP = 40.0  # furthest the box's label may start to its right, in points
_DEF = re.compile(r"^\((\d)\)$")


def _square(path: Mapping[str, Any]) -> tuple[float, float, float, float] | None:
    """The rect of a stroked, box-sized path drawn only of straight edges."""
    if path.get("color") is None or not path.get("items"):
        return None
    r = path["rect"]
    w, h = r.x1 - r.x0, r.y1 - r.y0
    if not (SIDE[0] <= w <= SIDE[1] and SIDE[0] <= h <= SIDE[1] and abs(w - h) <= SQUARE):
        return None
    for item in path["items"]:
        if item[0] == "l" and abs(item[1].x - item[2].x) > 0.5 and abs(item[1].y - item[2].y) > 0.5:
            return None  # a diagonal: an X, not a box
        if item[0] not in ("l", "re"):
            return None
    return (round(r.x0, 1), round(r.y0, 1), round(r.x1, 1), round(r.y1, 1))


def _within(pt: Any, box: tuple[float, float, float, float]) -> bool:
    return box[0] - REACH <= pt.x <= box[2] + REACH and box[1] - REACH <= pt.y <= box[3] + REACH


def _edge(a: Any, b: Any, box: tuple[float, float, float, float]) -> bool:
    """A straight stroke along one of the box's own sides."""
    if abs(a.x - b.x) <= 0.5:
        return min(abs(a.x - box[0]), abs(a.x - box[2])) <= REACH
    if abs(a.y - b.y) <= 0.5:
        return min(abs(a.y - box[1]), abs(a.y - box[3])) <= REACH
    return False


def _marked(box: tuple[float, float, float, float], paths: Iterable[Mapping[str, Any]]) -> bool | None:
    """True for a mark (diagonals of both slopes that together span the box, or a
    curve or fill inside it), False for nothing drawn in it but its outline, None
    for any other stroke in it: a mark code cannot settle."""
    side = box[2] - box[0]
    slopes: set[bool] = set()
    xs: list[float] = []
    ys: list[float] = []
    stray = False
    for path in paths:
        r = path["rect"]
        if path.get("fill") is not None and _within(r.tl, box) and _within(r.br, box) and r.width < side:
            return True  # a filled mark inside the box (never the box's own outline)
        for item in path.get("items") or []:
            pts = [p for p in item[1:] if hasattr(p, "x")]
            if not pts or not all(_within(p, box) for p in pts) or _square(path) is not None:
                continue
            if item[0] == "c":
                return True
            a, b = pts[0], pts[-1]
            dx, dy = b.x - a.x, b.y - a.y
            if _edge(a, b, box):
                continue  # the box's own outline, drawn as separate lines
            if abs(dx) >= TICK * side and abs(dy) >= TICK * side:
                slopes.add((dx > 0) == (dy > 0))
                xs += [a.x, b.x]
                ys += [a.y, b.y]
            else:
                stray = True
    spans = bool(xs) and max(xs) - min(xs) >= SPAN * side and max(ys) - min(ys) >= SPAN * side
    if len(slopes) == 2 and spans:
        return True
    return None if (slopes or stray) else False


def _label(box: tuple[float, float, float, float], words: list[tuple]) -> str:
    """The first word to the box's right on the same line, its end punctuation dropped."""
    mid = (box[1] + box[3]) / 2
    near = [w for w in words if box[2] - 0.5 <= w[0] <= box[2] + LABEL_GAP and w[1] - 1 <= mid <= w[3] + 1]
    return min(near, key=lambda w: w[0])[4].rstrip(".:;,") if near else ""


def _key(label: str, expected: set[str]) -> str | None:
    if label in expected:
        return label
    m = _DEF.match(label)
    if m and f"4(a)({m.group(1)})" in expected:
        return f"4(a)({m.group(1)})"
    return None


def read_page(page: Any, expected: set[str]) -> dict[str, float] | None:
    """Every expected box on one PDF page, 1.0 marked and 0.0 not; None when the
    page's boxes are not exactly the expected ones, each once."""
    paths = page.get_drawings()
    boxes = sorted({b for b in (_square(p) for p in paths) if b})
    words = page.get_text("words")
    out: dict[str, float] = {}
    for box in boxes:
        key = _key(_label(box, words), expected)
        if key is None or key in out:
            return None
        mark = _marked(box, paths)
        if mark is None:
            return None
        out[key] = 1.0 if mark else 0.0
    return out if set(out) == expected else None


def vector_read(pdf: bytes | Path, cat: Catalogue) -> PixelRead:
    """The drawn-line read of a whole served PDF, in the pixel read's shape:
    each box on a page that read, and every form page that did not."""
    by_page: dict[int, set[str]] = {}
    for key, box in geometry(cat).items():
        by_page.setdefault(box.page, set()).add(key)
    ratios: dict[str, float] = {}
    done: set[int] = set()
    with matter_pdf.open_pdf(pdf) as doc:
        for page in doc:
            n = form_page(page.get_text(), cat.form, len(by_page))
            if n is None or n in done or n not in by_page:
                continue
            got = read_page(page, by_page[n])
            if got is not None:
                ratios.update(got)
                done.add(n)
    return PixelRead(ratios, tuple(sorted(set(by_page) - done)))


def fill(pixel: PixelRead, pdf: bytes | Path | None, cat: Catalogue) -> PixelRead:
    """The pixel read with each page it could not register read from the drawn
    lines instead, where they read; unchanged when every page registered, or
    there is no file, or the file cannot be opened."""
    if not pixel.unreadable_pages or pdf is None:
        return pixel
    try:
        vec = vector_read(pdf, cat)
    except Exception:  # noqa: BLE001 - a file the drawn-line read cannot open leaves the pixel read as it was
        return pixel
    geo = geometry(cat)
    took = [p for p in pixel.unreadable_pages if p not in vec.unreadable_pages]
    on = {k: v for k, v in vec.ratios.items() if geo[k].page in took}
    left = tuple(p for p in pixel.unreadable_pages if p not in took)
    return PixelRead({**pixel.ratios, **on}, left, pixel.offsets)
