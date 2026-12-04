"""The formatting keys only a format-only revision may set (``format_ask``).

They are kept OUT of ``checklist.LAYOUT_KEYS`` on purpose: that table is the
firm's style schema too (``firm_rules`` reads it, the overlay's rule compiler
compiles it, and a parity test holds the two equal), and a page margin, a body
type size or a page limit is not a firm style key. Only a revision that changes
nothing but the formatting sets them, in the filed file itself
(``inplace.edit_layout``), and reads them back from its XML
(``checks.check_docx``).
"""

from __future__ import annotations

from typing import Any

from . import checklist

#: Each side's margin in inches; ``page_margin_in`` is all four sides.
SIDES = ("top", "right", "bottom", "left")
MARGIN_ALL = "page_margin_in"
MARGIN_KEYS = (MARGIN_ALL, *(f"page_margin_{s}_in" for s in SIDES))
FONT_KEY = "font_size_pt"
#: A page count the attorney allows: a whole number of pages, or ``"none"``
#: ("it can go past two pages"). It changes nothing in the file by itself.
PAGE_LIMIT = "page_limit"
NO_LIMIT = "none"

REVISE_ONLY_KEYS: dict[str, tuple[Any, Any, Any]] = {
    **{k: (float, 0.5, 2.0) for k in MARGIN_KEYS},
    FONT_KEY: (float, 8.0, 16.0),
    PAGE_LIMIT: ("limit", 1, 500),
}


def all_keys() -> dict[str, tuple[Any, Any, Any]]:
    """Every key a format-only revision may carry: the firm's layout keys and these."""
    return {**checklist.LAYOUT_KEYS, **REVISE_ONLY_KEYS}


def margins(layout: dict[str, Any]) -> dict[str, float]:
    """The margin each side is asked to have, in inches: a side's own key wins."""
    out: dict[str, float] = {}
    for side in SIDES:
        v = layout.get(f"page_margin_{side}_in", layout.get(MARGIN_ALL))
        if v is not None:
            out[side] = float(v)
    return out


def edits(layout: dict[str, Any]) -> dict[str, Any]:
    """The keys that change the file: every key but the page limit."""
    return {k: v for k, v in layout.items() if k != PAGE_LIMIT}


__all__ = [
    "FONT_KEY",
    "MARGIN_ALL",
    "MARGIN_KEYS",
    "NO_LIMIT",
    "PAGE_LIMIT",
    "REVISE_ONLY_KEYS",
    "SIDES",
    "all_keys",
    "edits",
    "margins",
]
