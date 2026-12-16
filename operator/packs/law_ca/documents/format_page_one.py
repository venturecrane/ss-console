"""Where the words of a Word file fall on page 1 of its rendered pages: whether its body text starts there, and where
its caption stands. Read by MuPDF from the PDF the caller rendered; None when this machine has none.

A longer caption pushes the text down and is no difference. So body text off page 1 is named only where page 1 had
room for it (or the file breaks the page before it), body text on page 1 only where the example kept it off a page
with room, and the caption's end only where as many lines stand above it as above the example's and it still ends
higher, or no more and it ends lower. No word of either document is returned.
"""

from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass

from packs.law_ca.documents import format_caption
from packs.law_ca.documents import format_check as fc
from packs.law_ca.documents.format_measure import Element, File, Measure, live, on, shown

_W = fc.W
#: In points: the room below the opening that body text would have started in; how far off a caption's end is named.
ROOM, MOVED = 108.0, 36.0
#: How many words of a paragraph find it on the page.
FIND = 6
Word = tuple[float, float, float, str]  # its left edge, top and bottom in points, and itself


@dataclass
class PageOne:
    body: bool  # body text starts on it
    broken: bool  # the file itself starts a page before the body text
    room: float  # points between the opening's last words and the foot of the text
    top: float | None  # the caption's first and last words, from the top of the page, in points
    end: float | None
    lines: int  # printed from the top of the page to the caption's end


def read(pdf: bytes, m: Measure) -> PageOne | None:
    words = _words_of(pdf)
    if not words:
        return None
    head = format_caption.opening(m)
    after = m.blocks[len(head) :]
    if not after:
        return None
    left = m.page.get("left margin", 0) / 20 - 8
    foot = ((m.page.get("page height") or format_caption.LETTER[1]) - m.page.get("bottom margin", 0)) / 20
    text = [w for w in words if w[0] >= left and w[2] <= foot + 4]
    body = _at(text, _key(shown(after[0][0]))[:FIND])
    stands = text if body is None else [w for w in text if w[2] <= text[body][1] + 1]
    cap = format_caption.caption(m)
    top, end = _caption(text, cap) if cap is not None else (None, None)
    return PageOne(body is not None, any(_breaks(m.file, el) for el, _x in head[1:]) or _starts_page(m.file, after[0][0]),
                   foot - max((w[2] for w in stands), default=0.0), top, end, _printed(text, end))  # fmt: skip


def differences(a: PageOne, b: PageOne, named: bool) -> list[str]:
    """``named``: the space in or round the caption is named already, which is why its end is off."""
    out = []
    if not named and None not in (a.end, b.end) and a.end is not None and b.end is not None:
        cramped, loose = a.lines >= b.lines and b.end - a.end > MOVED, a.lines <= b.lines and a.end - b.end > MOVED
        if cramped or loose:
            out.append(f"page 1, where the caption ends: {_down(a.end)} here; {_down(b.end)} in the example")
    if a.body and not b.body and (b.broken or b.room > ROOM):
        out.append("page 1: body text starts on it here; after it in the example")
    if b.body and not a.body and (a.broken or a.room > ROOM):
        out.append("page 1: body text starts after it, with room left, here; on it in the example")
    return out


def _down(points: float) -> str:
    return f"{points / 72:.1f} inches down"


def _words_of(pdf: bytes) -> list[Word]:
    try:
        import pymupdf  # pyright: ignore[reportMissingImports] - the jobs venv has it; CI may not

        pymupdf.TOOLS.mupdf_display_errors(False)
        with pymupdf.open(stream=pdf, filetype="pdf") as doc:
            got = doc[0].get_text("words") if len(doc) else []
    except Exception:  # noqa: BLE001 - no MuPDF here, or a file it does not open: not measured, and said so
        return []
    return [(w[0], w[1], w[3], k) for w in got for k in _key(str(w[4]))[:1]]


def _key(text: str) -> list[str]:
    return [k for w in text.split() if (k := re.sub(r"[\W_]+", "", unicodedata.normalize("NFKC", w).casefold()))]


def _at(words: list[Word], wanted: list[str], last: bool = False) -> int | None:
    """Where ``wanted`` stands on the page, word after word: its first place, or its last."""
    said = [w[3] for w in words]
    found = [i for i in range(len(said) - len(wanted) + 1) if said[i : i + len(wanted)] == wanted] if wanted else []
    return (found[-1] if last else found[0]) if found else None


def _caption(words: list[Word], cap: format_caption.Caption) -> tuple[float | None, float | None]:
    tops, ends = [], []
    cells = [c for el in cap.el for c in live(el, f"{_W}tc")] if cap.table else [cap.el]
    for cell in cells:
        paras = [p for p in (live(cell, f"{_W}p") if isinstance(cell, Element) else cell) if _key(shown(p))]
        for p, where, take in ((paras[0], tops, 1), (paras[-1], ends, 2)) if paras else ():
            key = _key(shown(p))
            at = _at(words, key[:FIND] if take == 1 else key[-FIND:], last=False)
            if at is not None:
                held = words[at : at + FIND]
                where.append(min(w[1] for w in held) if take == 1 else words[at + min(len(key), FIND) - 1][2])
    return min(tops, default=None), max(ends, default=None)


def _printed(words: list[Word], end: float | None) -> int:
    """How many printed lines stand above ``end``, each side of a caption's own counted where they are not level."""
    tops = sorted(w[2] for w in words if end is not None and w[2] <= end + 1)
    return sum(b - a > 3 for a, b in zip(tops, tops[1:], strict=False)) + bool(tops)


def _breaks(file: File, el: Element) -> bool:
    """Whether a block starts a page, holds a typed page break, or ends a section that the next starts a page after."""
    if any(br.get(f"{_W}type") == "page" for br in live(el, f"{_W}br")):
        return True
    if any(True for _s in live(el, f"{_W}sectPr")):
        sections = list(file.root.iter(f"{_W}sectPr"))
        here = next(live(el, f"{_W}sectPr"))
        after = next((s for s, before in zip(sections[1:], sections, strict=False) if before is here), None)
        return (fc._val(after, "type", "val") or "nextPage") != "continuous"
    return _starts_page(file, el)


def _starts_page(file: File, el: Element) -> bool:
    p = el if el.tag == f"{_W}p" else next(live(el, f"{_W}p"), None)
    return p is not None and on(file.run_value(fc._p_layers(p, file.styles), "pageBreakBefore"))


__all__ = ["PageOne", "differences", "read"]
