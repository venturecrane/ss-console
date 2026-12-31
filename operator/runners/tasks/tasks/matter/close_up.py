"""A place on a page of a finished PDF, looked at twice: as the page prints, and as the pictures in the file hold it, each
laid out by itself. A bar drawn over a picture covers it in the first and is not in the second. It says nothing of what
is there: whoever asked opens both and reads them."""

from __future__ import annotations

import hashlib
from collections.abc import Callable
from pathlib import Path
from typing import Any

import numpy as np
import pymupdf

from .asked import Box, No, asked, boxes, opened

DPI, MOST = 200, 600
SIDE, ABOVE = 144.0, 22.0  # points about a place: two inches to each side, and at least the lines above and below
FOLDER = "close-ups"


def _about(page: Any, box: Box) -> Any:
    """``box``, in shares of the page as it is shown, with a margin about it, in points."""
    w, h = page.rect.width, page.rect.height
    r = pymupdf.Rect(box[0] * w, box[1] * h, box[2] * w, box[3] * h)
    up = max(2 * r.height, ABOVE)
    return (r + (-SIDE, -up, SIDE, up)) & pymupdf.Rect(0, 0, w, h)


def _dots(pix: Any) -> np.ndarray:
    """A picture's dots in colour, where it is see-through on white."""
    if pix.colorspace is None:  # a stencil: ink where it lets through
        ink = (
            np.frombuffer(pix.samples, np.uint8)
            .reshape(pix.h, pix.stride)[:, : pix.w * pix.n]
            .reshape(pix.h, pix.w, -1)
        )
        return np.repeat(255 - ink[:, :, -1:], 3, axis=2)
    if pix.colorspace.n != 3:
        pix = pymupdf.Pixmap(pymupdf.csRGB, pix)
    a = np.frombuffer(pix.samples, np.uint8).reshape(pix.h, pix.stride)[:, : pix.w * pix.n].reshape(pix.h, pix.w, -1)
    if not pix.alpha:
        return a
    return np.asarray(255 - a[:, :, 3:].astype(int) + a[:, :, :3], np.uint8)  # its colours are already times its alpha


def _picture(block: dict[str, Any]) -> np.ndarray:
    pix = pymupdf.Pixmap(block["image"])
    if mask := block.get("mask"):
        m = pymupdf.Pixmap(mask)
        if pix.alpha:
            pix = pymupdf.Pixmap(pix, 0)
        if (m.w, m.h) == (pix.w, pix.h):
            return _dots(pymupdf.Pixmap(pix, m))
        seen, a = _dots(pix).astype(int), _dots(m)[:, :, :1].astype(int)
        at = np.ix_(np.arange(m.h) * pix.h // m.h, np.arange(m.w) * pix.w // m.w)
        return np.asarray(255 - a + seen[at] * a // 255, np.uint8)
    return _dots(pix)


def _held(page: Any, clip: Any) -> list[np.ndarray]:
    """What the page's pictures hold at ``clip``, each dot as the file has it, with nothing the page draws over them. Two
    that lie over each other are in two views."""
    # asked without an end: a picture that reaches past the page's edge is else left out
    blocks = page.get_text("dict", flags=pymupdf.TEXT_PRESERVE_IMAGES, clip=pymupdf.INFINITE_RECT())["blocks"]
    here = []
    for b in blocks:
        if b["type"] == 1 and not ((pymupdf.Rect(b["bbox"]) * page.rotation_matrix).normalize() & clip).is_empty:
            here.append((b, page.derotation_matrix * ~pymupdf.Matrix(b["transform"])))
    if not here:
        return []
    dense = max(b["width"] / max(abs(pymupdf.Point(b["transform"][:2])), 1e-6) * 72 for b, _m in here)
    dots = min(max(dense, DPI), MOST) / 72
    w, h = max(round(clip.width * dots), 1), max(round(clip.height * dots), 1)
    x, y = np.meshgrid(clip.x0 + (np.arange(w) + 0.5) / dots, clip.y0 + (np.arange(h) + 0.5) / dots)
    views: list[tuple[np.ndarray, np.ndarray]] = []
    for b, m in here:
        u, v = x * m.a + y * m.c + m.e, x * m.b + y * m.d + m.f
        on = (u >= 0) & (u < 1) & (v >= 0) & (v < 1)
        if not on.any():
            continue
        pic = _picture(b)
        view, full = next((x for x in views if not (x[1] & on).any()), (None, None))
        if view is None or full is None:
            view, full = np.full((h, w, 3), 255, np.uint8), np.zeros((h, w), bool)
            views.append((view, full))
        view[on] = pic[(v[on] * pic.shape[0]).astype(int), (u[on] * pic.shape[1]).astype(int)]
        full |= on
    return [view for view, _full in views]


def views(page: Any, box: Box, stem: Path) -> tuple[Path, list[Path], bool]:
    """The place as the page prints, as the file's pictures hold it, and whether the page has text there to copy out."""
    clip = _about(page, box)
    printed = stem.with_name(f"{stem.name} as it prints.png")
    page.get_pixmap(dpi=DPI, clip=clip, annots=True).save(str(printed))
    held = []
    for n, view in enumerate(_held(page, clip), 1):
        held.append(at := stem.with_name(f"{stem.name} in the file{f' {n}' * (n > 1)}.png"))
        pymupdf.Pixmap(pymupdf.csRGB, view.shape[1], view.shape[0], view.tobytes(), False).save(str(at))
    w, h = page.rect.width, page.rect.height
    at = pymupdf.Rect(box[0] * w, box[1] * h, box[2] * w, box[3] * h) * page.derotation_matrix
    return printed, held, bool(page.get_text("text", clip=at.normalize()).strip())


def look(home: Path, source: Path, places: Path, say: Callable[[str], object]) -> bool:
    """The verb: both views of each place named, on any PDF. It changes nothing."""
    try:
        doc, data, text = opened(source, places)
        with doc:
            sha, want = hashlib.sha256(data).hexdigest(), asked(text, doc.page_count, reasons=False)
            (folder := home / FOLDER).mkdir(parents=True, exist_ok=True)
            for n, on in want.items():
                for k, p in enumerate(on, 1):
                    for i, box in enumerate(boxes(doc[n - 1], p, f"page {n}, place {k}:"), 1):
                        stem = folder / f"{sha[:12]} page {n} place {k}{f'.{i}' * (i > 1)}"
                        printed, held, words = views(doc[n - 1], box, stem)
                        say(f"Page {n}, place {k}. As it prints: {printed}")
                        for at in held:
                            say(f"  What a picture in the file holds there, with nothing drawn over it: {at}")
                        if not held:
                            say("  No picture in the file lies there.")
                        if words:
                            say("  The page has text there that can be copied out, covered or not.")
    except No as why:
        say(f"Nothing was made: {why}")
        return False
    return True
