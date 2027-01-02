"""A served form retyped in Word never registers, so the pixel read never guesses at it.

The shape (2026-11-30; cause 8 of the 12-02 list): every box and every X is a
vector stroke, but each box sits 10 to 40 pt from where the official form puts
it, by its own amount, so the pixel read registers no page. The fixture is built to that recipe: the official form's boxes, each
moved by its own offset, labelled by the number to its right, the marked ones
crossed by two thin diagonal strokes. Every value here is invented.
"""

from __future__ import annotations

from pathlib import Path

import pymupdf

from tasks.drafting.forms import checkbox
from tasks.drafting.forms.catalog import load

from test_forms_box_read import WANT

REV = "Rev. January 1, 2024"
MARKED = {*WANT, "4(a)(1)"}


def _label(key: str) -> str:
    return {"4(a)(1)": "(1)", "4(a)(2)": "(2)"}.get(key, key)


def word_form(tmp: Path, marked: set[str] = MARKED, *, drop: str = "", extra_page: int = -1, slash: str = "",
              vee: str = "") -> Path:  # fmt: skip
    """A DISC-001 retyped in Word: eight form pages and a proof of service page."""
    cat = load()
    doc = pymupdf.open()
    geo = checkbox.geometry(cat)
    for _ in range(8):
        doc.new_page(width=612, height=792)
    for n in range(8):
        page = doc[n]
        page.insert_text((40, 770), f"DISC-001 [{REV}]", fontsize=7)
        page.insert_text((520, 770), f"Page {n + 1} of 8", fontsize=7)
        if n == extra_page:  # a stray box-sized square with no number beside it
            page.draw_rect(pymupdf.Rect(300, 60, 309.4, 69.4), color=(0, 0, 0), width=0.72)
            page.insert_text((312, 68), "Note", fontsize=8)
    for i, (key, box) in enumerate(sorted(geo.items())):
        if key == drop:
            continue
        x0, y0 = box.rect[0], box.rect[1] - (10 + (i * 7) % 31)  # each box moved by its own amount
        r = pymupdf.Rect(x0, y0, x0 + 9.4, y0 + 9.4)
        page = doc[box.page]
        page.draw_rect(r, color=(0, 0, 0), width=0.72)
        page.insert_text((r.x1 + 3, r.y1 - 1.5), _label(key), fontsize=8)
        if key in marked:
            page.draw_line(r.tl, r.br, color=(0, 0, 0), width=0.48)
            page.draw_line(r.bl, r.tr, color=(0, 0, 0), width=0.48)
        elif key == slash:  # one stroke only: not an X
            page.draw_line(r.bl, r.tr, color=(0, 0, 0), width=0.48)
        elif key == vee:  # a check: a short leg down, a long leg up
            low = pymupdf.Point(r.x0 + 3.5, r.y1 - 1)
            page.draw_polyline([pymupdf.Point(r.x0 + 1.2, r.y1 - 3.6), low, pymupdf.Point(r.x1 - 0.5, r.y0 + 0.5)],
                               color=(0, 0, 0), width=0.48)  # fmt: skip
    pos = doc.new_page(width=612, height=792)
    pos.insert_text((72, 72), "PROOF OF SERVICE", fontsize=12)
    out = tmp / "form.pdf"
    doc.save(str(out))
    return out


def test_the_pixel_read_cannot_read_a_word_retyped_form(tmp_path: Path) -> None:
    """The falsifier: the boxes are where the reflow put them, so no page registers."""
    pdf = word_form(tmp_path)
    px = checkbox.pixel_read(checkbox.form_pages(pdf.read_bytes()), cat=load())
    assert px.unreadable_pages == tuple(range(8)) and not px.checked()
