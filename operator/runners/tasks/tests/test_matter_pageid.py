"""Page identity by picture (document_deliverables.matter_file.papers.pageid), the rule the workspace's exhibit copies take.

Pages are drawn here with shapes and words that differ per page, so a copy is told from a different page only by its
picture, as a re-filed scan is.
"""

from __future__ import annotations

import pymupdf
from document_deliverables.matter_file.papers import pageid


def _doc(marks: list[int | None]) -> pymupdf.Document:
    """One page per mark: a page carrying the mark's own boxes, or a blank page for None."""
    doc = pymupdf.open()
    for m in marks:
        page = doc.new_page(width=300, height=400)
        if m is None:
            continue
        for k in range(6):
            x = 20 + ((m * 37 + k * 53) % 220)
            y = 20 + ((m * 71 + k * 29) % 330)
            page.draw_rect(pymupdf.Rect(x, y, x + 30 + (m % 5) * 6, y + 25), color=(0, 0, 0), fill=(0, 0, 0))
        page.insert_text((30, 380), f"page {m} of a record", fontsize=14)
    return doc


def _sigs(doc: pymupdf.Document) -> list[pageid.Sig]:
    return [pageid.signature(p) for p in doc]


def test_a_page_drawn_again_is_the_same_page_pixel_for_pixel() -> None:
    mine = _sigs(_doc([3, 4]))
    theirs = _sigs(_doc([9, 3, 4]))
    assert pageid.pair_pages(mine, theirs) == {1: (2, True), 2: (3, True)}


def test_different_pages_do_not_pair() -> None:
    assert pageid.pair_pages(_sigs(_doc([1, 2])), _sigs(_doc([5, 6, 7]))) == {}


def test_a_blank_page_is_never_matched() -> None:
    mine = _sigs(_doc([None]))
    theirs = _sigs(_doc([None, 2]))
    assert not mine[0].inked
    assert pageid.pair_pages(mine, theirs) == {}


def test_distance_counts_differing_bits() -> None:
    assert pageid.distance(0b1011, 0b0001) == 2
    assert pageid.distance(7, 7) == 0
