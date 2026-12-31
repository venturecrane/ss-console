"""What a PDF holds that its pages do not show: words and pictures under a cover, a page or a picture taken out and still
inside, an earlier revision, and what lies beside the pages (notes, attached files, its title).

WHY (2026-12-31): an exhibits packet passed its Checker with bars that looked right, over a scan that still held the tops
and bottoms of the digits they were to hide. A page judged by eye says nothing of what the file holds. Code cannot know
what should be hidden; it can tell, of any file, whether something is there that its pages do not show. The test is
:mod:`.layers`' own: a thing is shown where taking it away would change the print.

    python -m tasks.matter.shown list <pdf> ...

prints counts and page numbers, never a word of the file, and changes nothing."""

from __future__ import annotations

import re
import sys
import time
from collections import defaultdict
from collections.abc import Iterable
from difflib import SequenceMatcher
from pathlib import Path
from typing import Any

import numpy as np
import pymupdf

from .. import unopened
from .layers import Drawn
from .pdf import _DO, FORM_DEPTH, PageImages, _xobject, release

Box = tuple[float, float, float, float]  # of the page as shown: left, top, right, bottom, each a share of its size

#: On a page, under a cover: what no paper may leave with.
COVERED = {"words": "words", "picture": "part of a picture"}
#: On a page, not shown, and ordinary: a court form prints a hint under its field, a picture is cropped.
BESIDE = {
    "field": "words under a fill-in field",
    "cropped": "part of a picture that is cropped away",
    "tiny": "words too small to see",
    "outside": "something past the page's edge",
    "layer": "something in a layer that is off",
    "note": "a note",
    "hidden_field": "an answer in a hidden field",
}
#: In the file and on no page: a rewrite leaves it behind.
LEFT = {
    "revisions": "earlier revisions",
    "loose": "objects no page reaches",
    "removed": "pages taken out and still inside",
    "undrawn": "pictures no page draws",
    "private": "thumbnails and other programs' own data",
}
#: What the file says of itself, or carries along.
ABOUT = {"title": "title or other named details", "xmp": "XMP details", "attached": "attached files", "bookmarks": "bookmarks"}  # fmt: skip

#: The print differs where two dots are this far apart (of 255). Less is one flat colour to any eye.
SEEN = 8
#: A picture holds ink where it varies by more than this. Faint print at a tenth of black varies by 25.
FAINT = 16
CELL = 6
#: How far the print must vary with a picture under it to be showing the same thing (1: exactly as it does).
ALIKE = 0.5
#: What a file says of how it was made, and nothing of the paper.
PLAIN = set("producer creator creationdate moddate format encryption trapped".split())


# -- one page ---------------------------------------------------------------------------------------------------------


_PAINTED = 16 | 32  # MuPDF's marks of a letter filled in or outlined: one with neither is only there to be searched


class _Chars:
    """The letters and digits of a page's text, drawn or only there to be searched, each with its place in dots."""

    def __init__(self, drawn: Drawn) -> None:
        boxes, painted = list[Any](), list[bool]()
        self.line, self.word, self.text = list[int](), list[int](), list[str]()
        line = word = 0
        page = pymupdf.TextPage(drawn.list.get_textpage(flags=pymupdf.TEXT_PRESERVE_WHITESPACE))
        for block in page.extractRAWDICT()["blocks"]:
            for row in block.get("lines", ()):
                line, word = line + 1, word + 1
                for span in row["spans"]:
                    for c in span["chars"]:
                        if c["c"].isalnum():
                            boxes.append(c["bbox"])
                            painted.append(bool(span["char_flags"] & _PAINTED))
                            self.text.append(c["c"])
                            self.line.append(line)
                            self.word.append(word)
                        elif c["c"].isspace():
                            word += 1
        self.box = np.array(boxes, dtype=float).reshape(-1, 4) * drawn.zoom - [drawn.box.x0, drawn.box.y0] * 2
        self.painted = np.array(painted, bool)
        self.mid = (self.box[:, :2] + self.box[:, 2:]) / 2

    def within(self, box: Any) -> np.ndarray:
        return ((self.mid >= box[:2]) & (self.mid <= box[2:])).all(axis=1)


def _sums(what: np.ndarray, boxes: np.ndarray) -> np.ndarray:
    """How many dots of ``what`` lie in each box."""
    s = np.zeros((what.shape[0] + 1, what.shape[1] + 1), np.int32)
    s[1:, 1:] = what.cumsum(0, dtype=np.int32).cumsum(1)
    x = np.clip(np.stack([np.floor(boxes[:, 0]), np.ceil(boxes[:, 2])]), 0, what.shape[1]).astype(int)
    y = np.clip(np.stack([np.floor(boxes[:, 1]), np.ceil(boxes[:, 3])]), 0, what.shape[0]).astype(int)
    return np.asarray(s[y[1], x[1]] - s[y[0], x[1]] - s[y[1], x[0]] + s[y[0], x[0]])


def _apart(a: np.ndarray, b: np.ndarray, by: int) -> np.ndarray:
    return np.asarray(np.maximum(a, b) - np.minimum(a, b) > by)


def _middle(boxes: np.ndarray) -> np.ndarray:
    quarter = (boxes[:, 3:] - boxes[:, 1:2]) / 4
    return np.asarray(boxes + np.hstack([quarter * 0, quarter, quarter * 0, -quarter]))


def _flat(print_: np.ndarray, boxes: np.ndarray) -> np.ndarray:
    """Whether the middle band of each box prints as one colour."""
    out = np.zeros(len(boxes), bool)
    for n, (x0, y0, x1, y1) in enumerate(_middle(boxes)):
        at = print_[max(int(y0), 0) : int(y1) + 1, max(int(x0), 0) : int(x1) + 1]
        out[n] = at.size > 0 and int(at.max()) - int(at.min()) <= FAINT
    return out


Looks = list[tuple[np.ndarray, np.ndarray]]


def _looks(d: Drawn) -> Looks:
    """Of each group of the page's texts: where its ink is, and where of that the print would change without it."""
    inks = [(g, d.alone(g) < 192) for g in d.turns("text")]
    return [(ink, ink & _apart(d.print, d.without(g), SEEN)) for g, ink in inks]


def _words(d: Drawn, c: _Chars, fields: list[Any], looks: Looks) -> dict[str, list[Any]]:
    """Text whose place does not show it."""
    if not len(c.box):
        return {}
    drawn, hid = np.zeros(len(c.box), bool), np.zeros(len(c.box), bool)
    for n, (ink, seen) in enumerate(looks):
        # The same words written twice in one place (a made-up bold) are shown when either is.
        other = [s for m, (_i, s) in enumerate(looks) if m != n]
        lost = ink & ~seen & ~np.logical_or.reduce([np.zeros_like(ink), *other])
        inked = _sums(ink, c.box) * c.painted
        drawn |= inked >= 3
        if lost.any():
            hid |= (inked >= 3) & (_sums(lost, c.box) * 2 > inked)
    under = hid & _under_scan(d, c, hid)  # a scan laid over its own words: they are only there to be searched
    asked = under | ~drawn
    hid &= ~under
    off = ((c.mid < 0) | (c.mid > [d.print.shape[1], d.print.shape[0]])).any(axis=1)
    size = np.sort(c.box[:, 2:] - c.box[:, :2], axis=1) / d.zoom
    tiny = (size[:, 0] < 0.3) | (size[:, 1] < 1)  # in points: a program's own mark, or print no eye can read
    asked, hid = asked & ~off & ~tiny, hid & ~off & ~tiny
    unseen = np.zeros(len(c.box), bool)
    if asked.any():
        which = np.flatnonzero(asked)
        unseen[which] = _flat(d.print, c.box[which])
        unseen |= _covered(d, c, asked & ~unseen, drawn & ~under)
    found: dict[str, list[Any]] = {}
    in_field = np.logical_or.reduce([c.within(f) for f in fields]) if fields else np.zeros(len(c.box), bool)
    dark = np.zeros(len(c.box), bool)
    if (hid | unseen).any():
        dark = _sums(d.print < 128, c.box) * 2 > _sums(np.ones_like(d.print), c.box)
    in_field &= ~dark  # a dark field over words is a cover like any other
    asked &= ~(dark & ~unseen)  # on a dark ground two letters with nothing printed are enough: a bar with a word on it
    line, word = np.array(c.line), np.array(c.word)
    for kind, some in (("words", ~in_field), ("field", in_field)):
        found[kind] = _together(c, hid & some, line, 2) + _together(c, unseen & some, word, 2, asked)
    found |= {"outside": _together(c, off, line, 2), "tiny": _together(c, tiny & ~off, line, 2)}
    return found


def _together(c: _Chars, which: np.ndarray, by: np.ndarray, least: int, of: np.ndarray | None = None) -> list[Any]:
    """The places of ``which``, by line or word, that hold ``least`` of them (and half of those in ``of``)."""
    out = []
    for n in np.unique(by[which]):
        here = which & (by == n)
        if here.sum() >= least and (of is None or here.sum() * 2 >= (of & (by == n)).sum()):
            b = c.box[here]
            out.append((*b[:, :2].min(axis=0), *b[:, 2:].max(axis=0)))
    return out


def _under_scan(d: Drawn, c: _Chars, hid: np.ndarray) -> np.ndarray:
    """The letters under pictures that were laid later and fill half the page or more: a scan over its own words."""
    none = np.zeros(len(c.box), bool)
    pictures = [n for n, k in enumerate(d.kinds) if k == "picture"]
    if not hid.any() or not pictures:
        return none
    first = min((n for n, k in enumerate(d.kinds) if k == "text" and (c.within(d.boxes[n]) & hid).any()), default=None)
    later = [n for n in pictures if first is not None and n > first]
    page = np.zeros((d.print.shape[0] // 8 + 1, d.print.shape[1] // 8 + 1), bool)
    for x0, y0, x1, y1 in np.clip(d.boxes[later] / 8, 0, None).round().astype(int):
        page[y0:y1, x0:x1] = True
    if page.mean() < 0.5:
        return none
    return np.logical_or.reduce([c.within(d.boxes[n]) for n in later])


def _covered(d: Drawn, c: _Chars, asked: np.ndarray, drawn: np.ndarray) -> np.ndarray:
    """Of words only there to be searched, those over a picture that shows nothing in their place, with other words
    printed there instead: a labelled bar. The same words (a page number stamped on the scan) are no cover."""
    out = np.zeros(len(c.box), bool)
    pictures = [n for n, k in enumerate(d.kinds) if k == "picture"]
    if not asked.any() or not pictures:
        return out
    picture = _apart(d.print, d.without(pictures), SEEN)
    over = np.logical_or.reduce([c.within(d.boxes[n]) for n in pictures])
    asked = asked & over & (_sums(picture, _middle(c.box)) == 0)
    word = np.array(c.word)
    for n in np.unique(word[asked]):
        own = (word == n) & ~drawn
        b = c.box[own]
        there = drawn & c.within(np.array([*b[:, :2].min(axis=0), *b[:, 2:].max(axis=0)]))
        said, printed = ("".join(c.text[i] for i in np.flatnonzero(w)).casefold() for w in (own, there))
        if SequenceMatcher(None, said, printed).ratio() < 0.5:
            out |= own & asked
    return out


def _pictures(d: Drawn, looks: Looks) -> dict[str, list[Any]]:
    """Ink of a picture where the page prints something else over it, and that is not words written on the picture."""
    found: dict[str, list[Any]] = {"picture": [], "cropped": []}
    words = np.logical_or.reduce([np.zeros(d.print.shape, bool), *(seen for _ink, seen in looks)])
    for g in d.turns("picture"):
        own = d.alone(g)
        if np.count_nonzero(other := _apart(own, d.print, FAINT)) < CELL * CELL:
            continue
        gone = other & ~_apart(d.print, d.without(g), SEEN)
        if words.any():
            solid = words.copy()  # a letter so thick that it covers like a bar is one
            for axis in (0, 1):
                solid = np.logical_and.reduce([_shift(solid, by, axis) for by in range(-3, 4)])
            for axis in (0, 1):
                solid = np.logical_or.reduce([_shift(solid, by, axis) for by in range(-3, 4)])
            gone &= ~words | solid
        if not (hid := _ink(own, gone, d.print)).any():
            continue
        kept = d.alone(g, cropped=True)
        covered = _ink(kept, gone & _apart(kept, d.print, FAINT), d.print)
        found["picture"] += _places(covered)
        found["cropped"] += _places(hid & ~covered)
    return found


def _ink(picture: np.ndarray, where: np.ndarray, print_: np.ndarray) -> np.ndarray:
    """The cells of the page where ``picture`` varies both across and down, in ``where``: letters and shapes, not the
    straight edge of a bar already painted in it, a ruled line, or paper. Not where the print varies with it: a scan kept
    as a pale ground with its letters laid over it shows what the ground holds."""
    h, w = (n // CELL * CELL for n in picture.shape)
    varies = where.copy()
    for axis in (0, 1):
        most, least = picture, picture
        for by in (1, 2, 3):
            for step in (by, -by):
                most, least = (f(m, _shift(picture, step, axis)) for f, m in ((np.maximum, most), (np.minimum, least)))
        varies &= most - least > FAINT

    def cell(a: np.ndarray) -> np.ndarray:
        return np.asarray(a[:h, :w].reshape(h // CELL, CELL, w // CELL, CELL).sum(axis=(1, 3), dtype=float))

    cells = cell(varies) * 6 >= CELL * CELL
    if not cells.any():
        return cells
    a, b = picture.astype(float), print_.astype(float)
    one, two, a2, b2, ab = (_around(cell(v)) for v in (a, b, a * a, b * b, a * b))
    n = _around(cell(np.ones_like(a)))
    alike = n * ab - one * two > ALIKE * np.sqrt(np.maximum((n * a2 - one**2) * (n * b2 - two**2), 1))
    cells &= ~alike
    beside = sum(_shift(cells, step, axis, False).astype(int) for step in (1, -1) for axis in (0, 1))
    middle = cells & (beside >= 2)  # three adjoining at least
    near = np.logical_or.reduce([middle, *(_shift(middle, s, a, False) for s in (1, -1) for a in (0, 1))])
    return np.asarray(cells & near)


def _around(a: np.ndarray) -> np.ndarray:
    """Each cell with the eight about it."""
    for axis in (0, 1):
        a = a + _shift(a, 1, axis, 0) + _shift(a, -1, axis, 0)
    return a


def _shift(a: np.ndarray, by: int, axis: int, fill: Any = None) -> np.ndarray:
    """``a`` moved by ``by``; what comes in at the edge is the edge's own, or ``fill``."""
    if not by:
        return a
    out = np.roll(a, by, axis)
    edge: list[Any] = [slice(None), slice(None)]
    edge[axis] = slice(0, by) if by > 0 else slice(by, None)
    out[tuple(edge)] = a[tuple(edge)] if fill is None else fill
    return out


def _places(cells: np.ndarray) -> list[Any]:
    """Each patch of adjoining cells, as a box in dots."""
    left, out = {(int(y), int(x)) for y, x in np.argwhere(cells)}, []
    while left:
        todo, patch = [left.pop()], []
        while todo:
            y, x = todo.pop()
            patch.append((y, x))
            near = {(y + a, x + b) for a in (-2, -1, 0, 1, 2) for b in (-2, -1, 0, 1, 2)} & left
            left -= near
            todo += near
        ys, xs = zip(*patch, strict=True)
        out.append((min(xs) * CELL, min(ys) * CELL, (max(xs) + 1) * CELL, (max(ys) + 1) * CELL))
    return out


def page_held(page: Any, whole: Any = None) -> dict[str, list[Box]]:
    """Each kind of :data:`COVERED` and :data:`BESIDE` the page has, and where. ``whole``: the same page with every
    layer on, when the file has one that is off."""
    d, turn = Drawn(page), page.rotation_matrix * pymupdf.Matrix(1, 1)
    c, looks = _Chars(d), _looks(d)
    fields, hidden = [], []
    for w in page.widgets() or ():
        at = [v * d.zoom for v in (w.rect * turn).normalize()]
        flags = page.parent.xref_get_key(w.xref, "F")[1]
        if flags.isdigit() and int(flags) & 34:
            hidden += [at] if str(w.field_value or "").strip() not in ("", "Off") else []
        else:
            fields.append(np.array(at))
    found = _words(d, c, fields, looks) | _pictures(d, looks) | {"hidden_field": hidden}
    h, w = d.print.shape
    for b in d.boxes[[k == "picture" for k in d.kinds]]:
        if max(-b[0], -b[1], b[2] - w, b[3] - h) > max(0.05 * max(w, h), 10):
            found.setdefault("outside", []).append(b)
    found["note"] = [
        [v * d.zoom for v in (a.rect * turn).normalize()]
        for a in page.annots() or ()
        if a.type[0] != pymupdf.PDF_ANNOT_FREE_TEXT and str(a.info.get("content") or "").strip()
    ]
    if whole is not None:
        on = Drawn(whole)
        if len(on.kinds) != len(d.kinds) or _apart(on.print, d.print, FAINT).sum() > CELL * CELL:
            found["layer"] = [(0, 0, w, h)]
    size = np.array([w, h, w, h])
    out: dict[str, list[Box]] = {}
    for k, at in found.items():
        for b in at:
            x0, y0, x1, y1 = np.round(np.array(b) / size, 3).tolist()
            out.setdefault(k, []).append((x0, y0, x1, y1))
    return out


# -- the file ---------------------------------------------------------------------------------------------------------

#: A PDF string, so that nothing written in one is taken for a reference.
_STRING = re.compile(r"\((?:[^()\\]|\\.|\((?:[^()\\]|\\.|\([^()]*\))*\))*\)|<[0-9A-Fa-f\s]*>", re.S)
_REF = re.compile(r"(\d+) \d+ R\b")
_OBJ = re.compile(rb"(\d+)[ \t\r\n]+\d+[ \t\r\n]+$")


def _reached(doc: Any, held: dict[int, str]) -> set[int]:
    seen, todo = set[int](), [int(n) for n in _REF.findall(_STRING.sub("()", doc.pdf_trailer() or ""))]
    todo.append(doc.pdf_catalog())
    while todo:
        if (x := todo.pop()) in held and x not in seen:
            seen.add(x)
            todo += map(int, _REF.findall(_STRING.sub("()", held[x])))
    return seen


def left_behind(doc: Any, data: bytes) -> dict[str, list[int]]:
    """Each kind of :data:`LEFT` the file has: the objects, or for ``revisions`` how many there were before this one."""
    held = {x: doc.xref_object(x, compressed=True) or "null" for x in range(1, doc.xref_length())}
    held = {x: o for x, o in held.items() if o != "null"}
    reached, pages = _reached(doc, held), {doc.page_xref(n) for n in range(doc.page_count)}
    straight = b"/Linearized" in data[:2048]  # laid out for the web: its first object and its hint table stand alone
    out: dict[str, list[int]] = defaultdict(list)
    out["revisions"] = [doc.version_count - 1] if doc.version_count > 1 else []
    for x, o in held.items():
        if x in reached:
            if x not in pages and re.search(r"/Type\s*/Page\b", o):
                out["removed"].append(x)
            if x in pages and re.search(r"/(?:Thumb|PieceInfo)\b", o):
                out["private"].append(x)
        elif not re.search(r"/Type\s*/(?:ObjStm|XRef)\b|/Linearized\b|/Filter\s*/Standard\b", o) and (
            doc.xref_is_stream(x) or _STRING.search(o)
        ):
            if not (straight and re.search(r"/S\s*\d", o)):
                out["loose"].append(x)
    out["loose"] += sorted(_stale(data, held))
    out["undrawn"] = sorted(_undrawn(doc) & reached)
    return {k: v for k, v in out.items() if v}


def _stale(data: bytes, held: dict[int, str]) -> set[int]:
    """Objects written in the file's bytes that its own index no longer names, or names once and holds twice."""
    seen, out, at = set[int](), set[int](), data.find(b"obj")
    while at >= 0:
        if data[at - 3 : at] != b"end" and (m := _OBJ.search(data, max(at - 24, 0), at)):
            n = int(m[1])
            if n in seen or (n not in held and data[at + 3 : at + 12].split()[:1] != [b"null"]):
                out.add(n)
            seen.add(n)
        at = data.find(b"obj", at + 3)
    return out


def _undrawn(doc: Any) -> set[int]:
    """Pictures a page could draw and none does: what stays when only the page that drew it, or the line that drew it,
    was taken out."""
    images, listed, drawn, done = PageImages(doc), set[int](), set[int](), set[int]()

    def follow(names: Iterable[bytes], holder: int, page: int, depth: int = 0) -> None:
        for name in names:
            x = _xobject(doc, holder, name.decode("latin-1")) or _xobject(doc, page, name.decode("latin-1"))
            drawn.add(x)
            if x and x not in done and depth < FORM_DEPTH and doc.xref_get_key(x, "Subtype")[1] == "/Form":
                done.add(x)
                follow(_DO.findall(doc.xref_stream(x) or b""), x, page, depth + 1)

    for page in doc:
        if own := {i[0] for i in images.listed(page)}:
            listed |= own
            follow(_DO.findall(page.read_contents() or b""), page.xref, page.xref)
    return listed - drawn


def about(doc: Any) -> dict[str, int]:
    info = {k: v for k, v in (doc.metadata or {}).items() if k.lower() not in PLAIN and str(v or "").strip()}
    counts = {"title": len(info), "xmp": int(bool(doc.xref_xml_metadata())), "attached": doc.embfile_count()}
    counts["attached"] += sum(a.type[0] == pymupdf.PDF_ANNOT_FILE_ATTACHMENT for p in doc for a in p.annots() or ())
    return {k: n for k, n in (counts | {"bookmarks": len(doc.get_toc())}).items() if n}


def opened(data: bytes) -> Any:
    doc = pymupdf.open(stream=data, filetype="pdf")
    unopened.refuse_locked(doc)
    if not doc.is_pdf:
        raise ValueError("not a PDF")
    return doc


def held(data: bytes) -> dict[str, Any]:
    """Everything a PDF holds that its pages do not show: ``pages`` (number: kinds and places), ``left``, ``about``."""
    doc, whole = opened(data), None
    try:
        if any(not g["on"] for g in (doc.get_ocgs() or {}).values()):
            with opened(data) as on:  # a change of layers is seen when the file is opened again
                on.set_layer(-1, on=[*doc.get_ocgs()], off=[], basestate="ON")
                whole = opened(on.tobytes())
        pages = {}
        for n, page in enumerate(doc):
            if found := page_held(page, whole[n] if whole is not None else None):
                pages[n + 1] = found
            if n % 25 == 24:
                release()
        left = {k: v[0] if k == "revisions" else len(v) for k, v in left_behind(doc, data).items()}
        return {"count": doc.page_count, "pages": pages, "left": left, "about": about(doc)}
    finally:
        for d in (doc, whole):
            if d is not None:
                d.close()
        release()


def lines(got: dict[str, Any]) -> list[str]:
    """What :func:`held` found, as counts and page numbers."""
    out = []
    for kind, what in {**COVERED, **BESIDE}.items():
        if on := [f"{n} ({len(f[kind])})" for n, f in got["pages"].items() if kind in f]:
            out.append(f"{'COVERED' if kind in COVERED else 'beside'} {kind} ({what}), page (places): {', '.join(on)}")
    out += [f"LEFT {k} ({LEFT[k]}): {n}" for k, n in got["left"].items()]
    return out + [f"about {k} ({ABOUT[k]}): {n}" for k, n in got["about"].items()]


def main(argv: list[str]) -> int:
    if len(argv) < 2 or argv[0] != "list":
        print(__doc__)
        return 2
    # A file's own name may be a client's: its place in the command stands for it.
    for n, name in enumerate(argv[1:], 1):
        began = time.monotonic()
        try:
            got = held(Path(name).read_bytes())
            said = [f"{got['count']} pages, {time.monotonic() - began:.1f} s", *(lines(got) or ["nothing"])]
        except Exception as exc:  # noqa: BLE001 - one that does not open stops no other
            said = [f"not looked at: {type(exc).__name__}"]
        print(f"file {n}: " + "\n  ".join(said), flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
