"""A served form whose pages are skewed never registers, so the pixel read never
guesses at its boxes. Every value here is invented."""

from __future__ import annotations

from pathlib import Path
from typing import Any, Iterable

import numpy as np
import pytest

from tasks.drafting.forms import checkbox

import forms_tool

SOURCE = forms_tool.build_catalog().SOURCE
WANT = ["2.1", "2.2", "6.1", "6.4", "8.1"]


@pytest.fixture(scope="module")
def blank() -> dict[int, np.ndarray]:
    return dict(enumerate(checkbox.render_pages(SOURCE.read_bytes(), dpi=150)))


def _mark(pages: dict[int, np.ndarray], keys: Iterable[str]) -> dict[int, np.ndarray]:
    out = {p: a.copy() for p, a in pages.items()}
    geo = checkbox.geometry()
    for k in keys:
        b = geo[k]
        img = out[b.page]
        s = img.shape[1] / 612.0
        x0, y0, x1, y1 = (int(round(v * s)) for v in b.widget)
        img[y0:y1, x0:x1] = 0
    return out


def _skew(pages: dict[int, np.ndarray]) -> dict[int, np.ndarray]:
    """A print scanned back in, two degrees off: the pixel read registers no page."""
    from PIL import Image

    return {p: np.asarray(Image.fromarray(a.astype(np.uint8)).rotate(2, fillcolor=255)) for p, a in pages.items()}


def test_a_skewed_form_registers_no_page(tmp_path: Path, blank: Any) -> None:
    images = _skew(_mark(blank, [*WANT, "4(a)(1)"]))
    assert checkbox.pixel_read(images).unreadable_pages == tuple(range(8))  # the shape: the pixel read is blind
