"""Invented PDFs for the tests of what a page holds and does not show (test_shown.py, test_hide.py): scans, typed pages,
forms, and the ways a detail is hidden on them, well and badly. Every value is invented."""

from __future__ import annotations

import io
from collections.abc import Callable
from typing import Any

import pymupdf
from PIL import Image, ImageDraw, ImageFont

SECRET = "900-12-3456"
DOTS = 200 / 72  # of the scans
#: Where the number sits on every page made here, in points.
PLACE = pymupdf.Rect(100, 140, 190, 156)


def font(size: float) -> Any:
    return ImageFont.load_default(size)


def picture(secret: str = SECRET, ink: int = 0, mode: str = "L") -> Image.Image:
    """A page as a scanner sees it, 200 dots to the inch: words above and below, the number in :data:`PLACE`."""
    im = Image.new("L", (1700, 2200), 255)
    d = ImageDraw.Draw(im)
    for n in range(12):
        y = (100 if n == 0 else 160 + n * 30) * DOTS
        d.text(
            (72 * DOTS, y), f"Line {n + 1} of an invented intake form, as it was scanned", font=font(12 * DOTS), fill=0
        )
    d.text((72 * DOTS, 140 * DOTS), "No. ", font=font(12 * DOTS), fill=0)
    d.text((PLACE.x0 * DOTS, PLACE.y0 * DOTS), secret, font=font(14 * DOTS), fill=ink)
    return im if mode == "L" else im.convert(mode, dither=Image.Dither.NONE)


def packed(im: Image.Image, kind: str = "JPEG") -> bytes:
    out = io.BytesIO()
    im.save(out, kind, **({"quality": 85} if kind == "JPEG" else {}))
    return out.getvalue()


def scanned(im: Image.Image | None = None, kind: str = "JPEG", ocr: str = SECRET) -> Any:
    doc = pymupdf.open()
    page = doc.new_page(width=612, height=792)
    page.insert_image(page.rect, stream=packed(im or picture(), kind))
    if ocr:
        page.insert_text((PLACE.x0, PLACE.y1 - 3), ocr, fontsize=14, render_mode=3)
        for n in range(1, 12):
            page.insert_text((72, 172 + n * 30), f"Line {n + 1} of an invented intake form", fontsize=12, render_mode=3)
    return doc


def typed(pages: int = 1, secret: str = SECRET) -> Any:
    """Pages of a letter with the number as text on the last."""
    doc = pymupdf.open()
    for n in range(pages):
        page = doc.new_page(width=612, height=792)
        for line in range(12):
            page.insert_text(
                (72, 172 + line * 30), f"Page {n + 1}, line {line + 1} of an invented letter.", fontsize=12
            )
    page.insert_text((PLACE.x0, PLACE.y1 - 4), secret, fontsize=12)
    return doc


def saved(doc: Any, **how: Any) -> bytes:
    data = doc.tobytes(**{"garbage": 3, "deflate": True} | how)
    doc.close()
    return bytes(data)


def drawn(doc: Any, do: Callable[[Any], object], **how: Any) -> bytes:
    """``doc`` with something done to its last page."""
    do(doc[-1])
    return saved(doc, **how)


def bar(page: Any, box: Any = PLACE, colour: float = 0, label: str = "") -> None:
    page.draw_rect(pymupdf.Rect(box) + (-2, -2, 2, 2), color=(colour,) * 3, fill=(colour,) * 3)
    if label:
        page.insert_text((box[0] + 4, box[3] - 4), label, fontsize=11, color=(1 - colour,) * 3)


def struck(im: Image.Image, share: float = 1.0, colour: int = 0, label: str = "") -> Image.Image:
    """The picture with a strip painted in it over ``share`` of the number's height."""
    im, half = im.copy(), PLACE.height * share / 2 + (3 if share == 1 else 0)
    middle = (PLACE.y0 + PLACE.y1) / 2 + 0.5
    d = ImageDraw.Draw(im)
    d.rectangle([v * DOTS for v in (PLACE.x0 - 3, middle - half, PLACE.x1 + 3, middle + half)], fill=colour)
    if label:
        d.text((PLACE.x0 * DOTS + 10, PLACE.y0 * DOTS), label, font=font(12 * DOTS), fill=255 - colour)
    return im


def annotated(page: Any) -> None:
    a = page.add_rect_annot(PLACE + (-2, -2, 2, 2))
    a.set_colors(stroke=(0, 0, 0), fill=(0, 0, 0))
    a.update()


def patch(page: Any, label: str = "") -> None:
    im = Image.new("L", (300, 60), 0)
    if label:
        ImageDraw.Draw(im).text((8, 8), label, font=font(36), fill=255)
    page.insert_image(PLACE + (-2, -2, 2, 2), stream=packed(im, "PNG"), keep_proportion=False)


def form(filled: bool = True) -> Any:
    """A court-form-like page: ruled boxes, labels, a hint printed under each field, a check box, fields with a ground."""
    doc = pymupdf.open()
    page = doc.new_page(width=612, height=792)
    for n in range(8):
        box = pymupdf.Rect(72, 80 + n * 60, 540, 120 + n * 60)
        page.draw_rect(box, color=(0, 0, 0), width=0.7)
        page.insert_text(
            (box.x0 + 3, box.y0 + 9), f"{n + 1}. ATTORNEY OR PARTY (Name, number, and address):", fontsize=7
        )
        page.insert_text((box.x0 + 6, box.y0 + 30), "TYPE OR PRINT THE ANSWER HERE", fontsize=9, color=(0.6, 0.6, 0.6))
        w = pymupdf.Widget()
        w.field_name, w.field_type = f"answer {n}", pymupdf.PDF_WIDGET_TYPE_TEXT
        w.rect, w.text_fontsize = pymupdf.Rect(box.x0 + 2, box.y0 + 14, box.x1 - 2, box.y1 - 2), 10
        w.fill_color = (0.9, 0.93, 1) if n % 2 else (1, 1, 1)
        w.field_value = f"An invented answer, {n + 1}" if filled and n % 3 else ""
        page.add_widget(w)
    w = pymupdf.Widget()
    w.field_name, w.field_type, w.rect = "yes", pymupdf.PDF_WIDGET_TYPE_CHECKBOX, pymupdf.Rect(72, 600, 84, 612)
    w.field_value = True
    page.add_widget(w)
    return doc
