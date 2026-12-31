"""Whether a page of a records PDF is read from its text layer or from its picture: the one rule for a chronology's records.

WHY (2026-12-21). A delivered chronology left about 250 of a matter's 1,601 pages unread: each page's text layer
was one real header line, and the body of the page was a scanned image. Every reader called a page "has text" at
a tiny floor (25 letters and digits, 3, or any text at all), so the page was read as its header only, and the
checks, reading the same header, passed it. A page needs a reading from its image when its text layer does not
account for the page: too few letters and digits (read from its image alone, as before), or most of the page's ink
outside the text layer's own word boxes. A page of the second kind keeps its layer: a good typed page under a dark
band, a fax-grey background or a letterhead logo fails the ink line too, so the image reading is ADDED and never
replaces the layer (chron_records ``also_image``). Missing a page costs facts; a false alarm costs one
transcription, so the rule leans to the image. Since 2026-12-21 only the chronology's records read it; drafting,
the exhibit check and the lead's own page read keep their own letter rules.

The features are measured by the PDF tools (document_deliverables/support/chron_records.py ``page_ink``: the page drawn
at ``INK_DPI`` in grey, its pixels darker than ``DARK_BELOW`` counted, and the share of them inside the
``get_text("words")`` boxes padded by ``WORD_PAD_PT``); this module only decides over them, with the standard
library alone. It lives in the checkout beside its one user, never in the installed records_contract: a venv not
reinstalled after a merge would hold a copy without it, and chron_records would not import (2026-12-21).
"""

from __future__ import annotations

#: Fewer letters and digits than this on a page and it is read from its image: a scanned page often carries a stray
#: line of OCR noise or a fax header, which is not a text layer the facts can be read from. Unchanged since before
#: 2026-12-21 (chron_records ``TEXT_FLOOR``).
TEXT_FLOOR = 25
#: The page's ink that must fall inside its text layer's word boxes for the layer to account for the page. Set
#: 2026-12-21 from a count of 1,601 real pages (334 a scorer had to read from images): at 0.7 the rule caught 333 of
#: the 334, with 161 more pages read from the image than needed. A floor, to be set again from a second matter.
INK_IN_TEXT_FLOOR = 0.7
#: How the ink is measured (the same count as INK_IN_TEXT_FLOOR; change them together): the page drawn in grey at
#: this resolution, a pixel darker than DARK_BELOW counted as ink, each word box padded by WORD_PAD_PT points.
INK_DPI = 40
DARK_BELOW = 128
WORD_PAD_PT = 2.0
#: The longest side of a page's drawing, in pixels, whatever its size (a poster or a mis-sized scan): the cost of one
#: page is bounded. A letter page at INK_DPI is 340 by 440.
INK_MAX_SIDE = 1200


def letters(text: str) -> int:
    """How many letters and digits a page's text layer holds."""
    return sum(1 for c in text if c.isalnum())


def few_letters(text: str) -> bool:
    """Too few letters and digits to be the page's words (``TEXT_FLOOR``)."""
    return letters(text) < TEXT_FLOOR


def ink_unaccounted(ink: float | None) -> bool:
    """The page's ink is mostly outside its text layer's word boxes (a scanned body under a header line). None (the
    page has no ink at all, or it could not be drawn) is never unaccounted: the letters alone decide."""
    return ink is not None and ink < INK_IN_TEXT_FLOOR


def from_image(text: str, ink: float | None) -> bool:
    """Whether the page needs a reading from its image: too few letters and digits (its image alone), or ink its text
    layer does not account for (its image as well as its layer). ``ink``: the share of the page's dark pixels inside its word boxes (chron_records ``page_ink``), None when
    it could not be measured or the page has no dark pixel."""
    return few_letters(text) or ink_unaccounted(ink)


__all__ = [
    "DARK_BELOW",
    "INK_DPI",
    "INK_IN_TEXT_FLOOR",
    "INK_MAX_SIDE",
    "TEXT_FLOOR",
    "WORD_PAD_PT",
    "few_letters",
    "from_image",
    "ink_unaccounted",
    "letters",
]
