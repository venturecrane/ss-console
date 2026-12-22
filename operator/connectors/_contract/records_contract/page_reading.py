"""Whether a page of a records PDF is read from its text layer or from its picture: the one rule for every reader.

WHY (2026-12-21). A delivered chronology left about 250 of a matter's 1,601 pages unread: each page's text layer
was one real header line, and the body of the page was a scanned image. Every reader called a page "has text" at
a tiny floor (25 letters and digits, 3, or any text at all), so the page was read as its header only, and the
checks, reading the same header, passed it. A page is read as TEXT only when its text layer accounts for the
page: enough letters and digits, and most of the page's ink inside the text layer's own word boxes. Otherwise it
is read from its image. Missing a page costs facts; a false alarm costs one transcription, so the rule leans to
the image.

The features are measured by the PDF tools (workrunner_adapters/chron_records.py ``page_ink``: the page drawn
at ``INK_DPI`` in grey, its pixels darker than ``DARK_BELOW`` counted, and the share of them inside the
``get_text("words")`` boxes padded by ``WORD_PAD_PT``); this module only decides over them, with the standard
library alone, so both venvs read one rule.

``READING_VERSION`` names this rule: a store of what a page or file was read as under an earlier rule keys on it
(workrunner_adapters/doc_pages.py, prepare_layout.py), so a page this rule reads from its image is never served
the header-only text an earlier rule kept.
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
#: This rule, as a store of an earlier reading keys on it.
READING_VERSION = "page-reading v2 (2026-12-21: ink in text 0.7)"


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
    """Whether the page is read from its image: too few letters and digits, or ink its text layer does not account
    for. ``ink``: the share of the page's dark pixels inside its word boxes (chron_records ``page_ink``), None when
    it could not be measured or the page has no dark pixel."""
    return few_letters(text) or ink_unaccounted(ink)


def layer_short_of_page(text: str, ink: float | None) -> bool:
    """Whether a page's text layer falls short of the page where every short page is still its own words (a filed
    paper, a letter's closing line, an exhibit's cover: the drafting lane's prepared matter, the lead's own page read,
    the exhibit check): no text at all, or ink the layer does not account for. The records a chronology reads use
    ``from_image``, whose letter floor also reads a page of stray OCR noise from its image."""
    return not text.strip() or ink_unaccounted(ink)


__all__ = [
    "DARK_BELOW",
    "INK_DPI",
    "INK_IN_TEXT_FLOOR",
    "INK_MAX_SIDE",
    "READING_VERSION",
    "TEXT_FLOOR",
    "WORD_PAD_PT",
    "few_letters",
    "from_image",
    "ink_unaccounted",
    "layer_short_of_page",
    "letters",
]
