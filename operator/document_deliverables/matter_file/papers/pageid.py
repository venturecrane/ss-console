"""Page identity by PICTURE: one page's signature and the pairing of two documents' pages. $0 (rendering only).

Words are blind where there are none: a scanned page has no text layer, so a re-filed scan or a re-encoded copy of
one is known by its picture. Moved here from the closed chronology route (``medchron/update/pageid``) for the
workspace's exhibit copies (``document_deliverables/support/exhibit_copies``); the rule and its calibration are unchanged.

* EXACT: the page rendered at EXACT_DPI in grayscale is pixel-for-pixel the
  same image (sha256 of the pixels).
* NEAR: a re-encoded copy of one scan (a heavier JPEG) is never pixel-equal.
  Its 256-bit difference hash (HASH_DPI, grayscale, 16x16 gradients) is
  within HASH_MAX of ONE page of the other document, every other page there
  (pixel-equal duplicates of that one aside) is at least MARGIN further, and
  a NEIGHBOUR pairs the same way with the neighbouring page.
* A blank page (almost no ink) is never matched: every blank page looks alike.

Calibration, on the real files of one update read only (2026-10-14): re-encoded
copies of one scan sat 2 to 25 bits apart of 256, the next different-looking
page of the same record 43 or more; pages that looked alike at 16x16 but said
other words sat as close as 0 to 4, which is why a near match needs
uniqueness and a neighbour.
"""

from __future__ import annotations

import hashlib
from dataclasses import dataclass
from typing import Any

HASH_DPI = 24
EXACT_DPI = 72
HASH_MAX = 28
MARGIN = 16
INK_LEVEL = 128
MIN_INK = 0.002  # fraction of dark pixels below which a page is blank


@dataclass(frozen=True)
class Sig:
    """One page's picture: its 256-bit difference hash, the sha256 of its
    pixels, and whether it carries ink."""

    dhash: int
    exact: str
    inked: bool


def _dhash(gray: bytes, w: int, h: int) -> int:
    from PIL import Image

    px = Image.frombytes("L", (w, h), gray).resize((17, 16), Image.Resampling.BOX).tobytes()
    bits = 0
    for y in range(16):
        row = px[y * 17 : y * 17 + 17]
        for x in range(16):
            bits = (bits << 1) | (row[x + 1] > row[x])
    return bits


def signature(page: Any) -> Sig:
    """One open page's Sig."""
    import pymupdf

    fine = page.get_pixmap(dpi=EXACT_DPI, colorspace=pymupdf.csGRAY, alpha=False)
    coarse = page.get_pixmap(dpi=HASH_DPI, colorspace=pymupdf.csGRAY, alpha=False)
    samples = bytes(fine.samples)
    step = max(1, len(samples) // 20000)
    sampled = samples[::step]
    inked = sum(1 for b in sampled if b < INK_LEVEL) >= MIN_INK * len(sampled)
    exact = hashlib.sha256(f"{fine.width}x{fine.height}:".encode() + samples).hexdigest()
    return Sig(_dhash(bytes(coarse.samples), coarse.width, coarse.height), exact, inked)


def distance(a: int, b: int) -> int:
    return (a ^ b).bit_count()


def _nearest(s: Sig, theirs: list[Sig], exact: dict[str, int]) -> int | None:
    """The one page of `theirs` that `s` is a copy of (index), or None. A
    near match is unique only when every other page within MARGIN of it is a
    pixel-equal duplicate of the matched page itself."""
    if s.exact in exact:
        return exact[s.exact]
    near = sorted((distance(s.dhash, o.dhash), j) for j, o in enumerate(theirs) if o.inked)
    if not near or near[0][0] > HASH_MAX:
        return None
    d1, j1 = near[0]
    for d, j in near[1:]:
        if d - d1 >= MARGIN:
            break
        if theirs[j].exact != theirs[j1].exact:
            return None  # another page is about as close: no unique match
    return j1


def pair_pages(mine: list[Sig], theirs: list[Sig]) -> dict[int, tuple[int, bool]]:
    """{my page: (their page, pixel-equal?)} (1-based) for each inked page of
    `mine` that is a page of `theirs`: pixel-equal, or a unique near match
    whose neighbour pairs with the neighbouring page."""
    exact: dict[str, int] = {}
    for j, o in enumerate(theirs):
        if o.inked:
            exact.setdefault(o.exact, j)
    near = {i: _nearest(s, theirs, exact) if s.inked else None for i, s in enumerate(mine)}
    out: dict[int, tuple[int, bool]] = {}
    for i, j in near.items():
        if j is None:
            continue
        same = mine[i].exact == theirs[j].exact
        if same or any(near.get(i + d) == j + d for d in (-1, 1)):
            out[i + 1] = (j + 1, same)
    return out
