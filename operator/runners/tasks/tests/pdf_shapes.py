"""Invented PDFs for the tests of what is hidden in a PDF (test_hide.py): scans, typed pages,
forms, and the ways a detail is hidden on them, well and badly. Every value is invented."""

from __future__ import annotations

import io
from collections.abc import Callable
from typing import Any

import numpy as np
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


def struck(im: Image.Image, share: float = 1.0, colour: int = 0, label: str = "") -> Image.Image:
    """The picture with a strip painted in it over ``share`` of the number's height."""
    im, half = im.copy(), PLACE.height * share / 2 + (3 if share == 1 else 0)
    middle = (PLACE.y0 + PLACE.y1) / 2 + 0.5
    d = ImageDraw.Draw(im)
    d.rectangle([v * DOTS for v in (PLACE.x0 - 3, middle - half, PLACE.x1 + 3, middle + half)], fill=colour)
    if label:
        d.text((PLACE.x0 * DOTS + 10, PLACE.y0 * DOTS), label, font=font(12 * DOTS), fill=255 - colour)
    return im


def covered(doc: Any | None = None, by: str = "a drawing") -> Any:
    """A page already made a picture with the bar put ON TOP of it, as a thing of its own: the number is whole below."""
    doc = doc or scanned(ocr="")
    page = doc[-1]
    over = (PLACE + (-4, -4, 4, 4)) * page.derotation_matrix if page.rotation else PLACE + (-4, -4, 4, 4)
    over.normalize()
    if by == "a drawing":
        page.draw_rect(over, fill=(0, 0, 0))
    elif by == "a picture":
        page.insert_image(over, stream=packed(Image.new("L", (90, 24), 0), "PNG"), keep_proportion=False)
    else:
        note = page.add_rect_annot(over)
        note.set_colors(stroke=(0, 0, 0), fill=(0, 0, 0))
        note.update()
    return doc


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


RULES = {"dotted": "[0.8 2.2] 0", "fine dots": "[0.4 1.6] 0", "wide dots": "[1 5] 0", "dashed": "[5 3] 0", "solid": ""}
#: The claim form's answer, and what stands about it: a label above, one below, and what follows on its own line.
ANSWER, FEET = pymupdf.Rect(150, 208, 226, 220), 217.0


def claim(rule: str, drop: float, answer: str = SECRET, stays: str = "Date of birth") -> Any:
    """A claim form: labelled lines on dotted, dashed or solid rules ``drop`` points below the print's feet (less than
    nothing: through it), dotted sides to its boxes, and the next label close below."""
    doc = pymupdf.open()
    page = doc.new_page(width=612, height=792)
    for n in range(9):
        y = FEET + 15 * (n - 4)
        dashes = {"dashes": RULES[rule]} if RULES[rule] else {}
        page.draw_line((60, y + drop), (550, y + drop), width=0.7, **dashes)
        page.insert_text((62, y), f"{n + 1}. Insured", fontsize=9)
        if n != 4:
            page.insert_text((ANSWER.x0, y), "an invented answer", fontsize=11)
    page.insert_text((ANSWER.x0, FEET), answer, fontsize=11)
    page.insert_text((300, FEET), stays, fontsize=9)
    for x in (58, 290, 552):
        page.draw_line((x, 140), (x, 290), width=0.6, **({"dashes": RULES[rule]} if RULES[rule] else {}))
    return doc


def as_scanned(doc: Any, lean: float = 0.0) -> Any:
    """The page printed and scanned."""
    pix = doc[-1].get_pixmap(dpi=200, colorspace=pymupdf.csGRAY)
    im = Image.frombytes("L", (pix.w, pix.h), pix.samples)
    doc.close()
    return scanned(im.rotate(lean, resample=Image.Resampling.BICUBIC, fillcolor=255) if lean else im, ocr="")


def turned(doc: Any, by: int = 90) -> Any:
    doc[-1].set_rotation(by)
    return doc


def tiled(overlap: int = 0) -> Any:
    """A scan kept in strips, as some scanners do."""
    im, doc = picture(), pymupdf.open()
    page = doc.new_page(width=612, height=792)
    for y in range(0, 2200, 275):
        end = min(y + 275 + overlap, 2200)
        strip = im.crop((0, y, 1700, end))
        page.insert_image((0, y / DOTS, 612, end / DOTS), stream=packed(strip))
    return doc


def layered() -> Any:
    """A scan kept as a pale ground, which holds a ghost of its letters, and ink laid over it through a soft mask."""
    dark = np.asarray(picture()) < 128
    ground = Image.fromarray(np.where(dark, 200, 240).astype(np.uint8)).resize((425, 550))
    doc = pymupdf.open()
    page = doc.new_page(width=612, height=792)
    page.insert_image(page.rect, stream=packed(ground))
    ink, mask = Image.new("RGB", (1700, 2200), (20, 20, 60)), Image.fromarray(dark.astype(np.uint8) * 255)
    page.insert_image(page.rect, stream=packed(ink, "PNG"), mask=packed(mask, "PNG"))
    return doc


def wrapped() -> Any:
    """A page drawn whole as one form, as a merge or a fax service leaves it."""
    doc = pymupdf.open()
    page = doc.new_page(width=612, height=792)
    page.show_pdf_page(page.rect, scanned(), 0)
    return doc


SCANS: dict[str, Callable[[], Any]] = {
    "scan": lambda: scanned(ocr=""),
    "scan with its words": scanned,
    "turned": lambda: turned(scanned(ocr="")),
    "upside down with its words": lambda: turned(scanned(), 180),
    "one bit": lambda: scanned(picture(mode="1"), "PNG", ocr=""),
    "colour": lambda: scanned(picture(mode="RGB"), ocr=""),
    "strips": tiled,
    "strips that overlap": lambda: tiled(6),
    "soft mask": layered,
    "wrapped in a form": wrapped,
}
