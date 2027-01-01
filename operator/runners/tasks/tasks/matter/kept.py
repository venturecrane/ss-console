"""The pages of a finished PDF nothing was hidden on. Each carries only what it draws itself: PDF writers share one list
of pictures among all pages, and a page copied with it would bring the very picture something was hidden in. And each
prints as it did."""

from __future__ import annotations

import re
from collections.abc import Iterable, Iterator
from typing import Any

import numpy as np
import pymupdf

SEEN = 72  # dots to the inch two prints of a page are compared at
NAMED = re.compile(r"/([^\s/\[\]<>(){}%]+)\s+(\d+)\s+0\s+R")
DRAWN = {"XObject": re.compile(rb"/([^\s/\[\]<>(){}%]+)\s+Do\b"),
         "Pattern": re.compile(rb"/([^\s/\[\]<>(){}%]+)\s+(?:scn|SCN)\b")}  # fmt: skip


def _plain(name: bytes) -> bytes:
    return re.sub(rb"#([0-9A-Fa-f]{2})", lambda m: bytes([int(m[1], 16)]), name)


def _spare(doc: Any, xref: int, draws: bytes) -> bool:
    """Whether the object ``xref`` (a page, a form, a pattern) lists a picture, a form or a pattern it never draws."""
    for kind, way in DRAWN.items():
        what, said = doc.xref_get_key(xref, f"Resources/{kind}")
        if what == "xref":
            said = doc.xref_object(int(said.split()[0]), compressed=True)
        if what in ("xref", "dict"):
            used = {_plain(n) for n in way.findall(draws)}
            if any(_plain(n.encode()) not in used for n, _x in NAMED.findall(said)):
                return True
    return False


def _parts(doc: Any, xref: int, seen: set[int]) -> Iterator[int]:
    """The forms and patterns ``xref`` lists, and theirs."""
    for kind in DRAWN:
        what, said = doc.xref_get_key(xref, f"Resources/{kind}")
        if what == "xref":
            said = doc.xref_object(int(said.split()[0]), compressed=True)
        for _n, to in NAMED.findall(said) if what in ("xref", "dict") else ():
            if (at := int(to)) not in seen:
                seen.add(at)
                yield at
                yield from _parts(doc, at, seen)


def carries(page: Any) -> bool:
    """Whether the page brings along a picture, a form or a pattern that it, or what it draws, does not draw."""
    doc = page.parent
    return _spare(doc, page.xref, page.read_contents()) or any(
        _spare(doc, x, doc.xref_stream(x) or b"") for x in _parts(doc, page.xref, set())
    )


def tidied(new: Any, pages: Iterable[int]) -> None:
    """The copied ``pages`` (from 0) of ``new`` rid of what they do not draw, and of what leads from a note to a page."""
    for n in pages:
        page = new[n]
        for x in page.annot_xrefs():
            for key in ("A", "AA", "Dest", "IRT"):
                new.xref_set_key(x[0], key, "null")
            new.xref_set_key(x[0], "P", f"{page.xref} 0 R")
        if carries(page):
            page.clean_contents(sanitize=True)


def _seen(page: Any) -> np.ndarray:
    pix = page.get_pixmap(dpi=SEEN, colorspace=pymupdf.csRGB, annots=True)
    return np.frombuffer(pix.samples, np.uint8).reshape(pix.h, pix.stride)[:, : pix.w * 3].astype(np.int16)


def changed(doc: Any, new: Any, pages: Iterable[int]) -> list[int]:
    """Those of ``pages`` (from 0) that ``new`` cannot hold as they were: one prints otherwise (a layer that was switched
    off comes on), or still carries what it does not draw."""
    out = []
    for n in pages:
        was, now = _seen(doc[n]), _seen(new[n])
        if was.shape != now.shape or np.count_nonzero(np.abs(was - now) > 64) > 3 or carries(new[n]):
            out.append(n)
    return out


def carried(doc: Any) -> list[str]:
    """What the whole finished file holds that no page of it shows, in words; nothing for a file that is right."""
    pages, no = {doc.page_xref(n) for n in range(doc.page_count)}, []
    for x in range(1, doc.xref_length()):
        kind = doc.xref_get_key(x, "Type")[1]
        if kind == "/Page" and x not in pages:
            no.append("a page that is not among its pages is in it")
        elif x not in pages and doc.xref_get_key(x, "Resources")[0] in ("xref", "dict"):
            if _spare(doc, x, (doc.xref_stream(x) or b"") if doc.xref_is_stream(x) else b""):
                no.append("it carries a picture or words that nothing in it draws")
    no += [f"page {n + 1} carries what it does not draw" for n in range(doc.page_count) if carries(doc[n])]
    return list(dict.fromkeys(no))
