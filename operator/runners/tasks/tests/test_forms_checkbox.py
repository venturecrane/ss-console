"""The checked-box protocol: the pixel read on real renders of the official
form, the strict reader-reply parser, and the three-source reconciliation."""

from __future__ import annotations

from typing import Iterable

import numpy as np
import pytest

import forms_tool
from tasks.drafting.forms import checkbox

build_catalog = forms_tool.build_catalog()


@pytest.fixture(scope="module")
def blank() -> dict[int, np.ndarray]:
    """The official form's own pages (every box empty), rendered at 150 dpi."""
    return dict(enumerate(checkbox.render_pages(build_catalog.SOURCE.read_bytes(), dpi=150)))


def _mark(pages: dict[int, np.ndarray], keys: Iterable[str]) -> dict[int, np.ndarray]:
    """An X drawn in each named box's checkbox, as a print of a filled form shows it."""
    out = {p: a.copy() for p, a in pages.items()}
    geo = checkbox.geometry()
    for k in keys:
        b = geo[k]
        img = out[b.page]
        s = img.shape[1] / 612.0
        x0, y0, x1, y1 = (int(round(v * s)) for v in b.widget)
        for t in range(x1 - x0):
            y = y0 + t * (y1 - y0) // (x1 - x0)
            for dx in (0, 1):
                img[y, x0 + t + dx] = 0
                img[y1 - 1 - (y - y0), x0 + t + dx] = 0
    return out


def _shift(pages: dict[int, np.ndarray], dx: int, dy: int) -> dict[int, np.ndarray]:
    return {p: np.pad(a, ((dy, 0), (dx, 0)), constant_values=255)[: a.shape[0], : a.shape[1]] for p, a in pages.items()}


def test_blank_official_form_reads_nothing_checked(blank: dict[int, np.ndarray]) -> None:
    r = checkbox.pixel_read(blank)
    assert r.unreadable_pages == ()
    assert len(r.ratios) == 90  # 88 interrogatories and the two Sec. 4(a) boxes
    assert r.checked() == frozenset()
    assert max(r.ratios.values()) < 0.01


def test_marked_boxes_read_as_checked_through_an_offset(blank: dict[int, np.ndarray]) -> None:
    want = {"1.1", "2.1", "6.4", "6.7", "12.5", "16.10", "20.11", "50.6", "4(a)(1)"}
    r = checkbox.pixel_read(_shift(_mark(blank, want), 3, 4))
    assert r.unreadable_pages == ()
    assert r.checked() == want


def test_a_rotated_or_skewed_page_is_unreadable_never_guessed(blank: dict[int, np.ndarray]) -> None:
    from PIL import Image

    marked = _mark(blank, {"6.4"})
    rotated = {p: np.rot90(a).copy() for p, a in marked.items()}
    assert checkbox.pixel_read(rotated).unreadable_pages == tuple(range(8))
    skewed = {p: np.asarray(Image.fromarray(a).rotate(2, fillcolor=255)) for p, a in marked.items()}
    r = checkbox.pixel_read(skewed)
    assert r.unreadable_pages == tuple(range(8)) and r.checked() == frozenset()


def test_a_missing_page_is_unreadable_and_only_its_boxes_drop(blank: dict[int, np.ndarray]) -> None:
    pages = dict(blank)
    del pages[3]
    r = checkbox.pixel_read(pages)
    assert r.unreadable_pages == (3,)
    assert "6.4" not in r.ratios and "2.1" in r.ratios


def test_form_page_from_the_text_layer() -> None:
    assert checkbox.form_page("DISC-001 ... Page 3 of 8") == 2
    assert checkbox.form_page("PROOF OF SERVICE Page 1 of 2") is None
    assert checkbox.form_page("") is None
    assert checkbox.form_page("DISC-001 Page 9 of 8") is None


def test_form_pages_of_a_served_pdf_with_extra_pages() -> None:
    import pymupdf

    doc = pymupdf.open(stream=build_catalog.SOURCE.read_bytes(), filetype="pdf")
    out = pymupdf.open()
    out.new_page()  # a cover page with no form page number
    out.insert_pdf(doc)
    pages = checkbox.form_pages(out.tobytes(), dpi=72)
    assert sorted(pages) == list(range(8))


def test_map_form_pages_keys_images_by_the_page_each_text_names() -> None:
    img = np.full((10, 8), 255, dtype=np.uint8)
    texts = ["PROOF OF SERVICE", "DISC-001 Page 2 of 8", "DISC-001 Page 1 of 8", "DISC-001 Page 2 of 8"]
    pages = checkbox.map_form_pages(texts, [img, img * 0, img, img])
    assert sorted(pages) == [0, 1]
    assert pages[1].max() == 0  # the first image naming page 2 wins
    with pytest.raises(ValueError):
        checkbox.map_form_pages(texts, [img])
