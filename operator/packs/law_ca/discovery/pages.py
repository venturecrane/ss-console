"""A file's pages as the reading sees them: one rule for a usable text layer, one joined text for agent and code.

The agent is shown each page as its own slice of the file's joined text
(margins stripped, words broken across a line or page end joined again), and
code searches that same joined text for the agent's anchors, so an anchor
copied as shown is always findable, at a page break too.

A page whose text layer is too thin to be the page's words (a stamp, an
e-filing header over a scanned picture) is treated as a scan everywhere: the
agent is told to look at its image, and code never copies from it. The real
case converter (workrunner_adapters/real_case.py) applies the same rule when it
decides which pages to render as images.
"""

from __future__ import annotations

from typing import Any

from packs.law_ca.discovery import margins
from workrunner.api import Ctx

# The neutral read targets a Doorway for a practice system answers (workrunner_adapters/case_folder.py).
MATTER, PARTIES, FILES, PAGE_TEXT, PAGE_IMAGE, SEARCH = (
    "matter",
    "parties",
    "files",
    "page_text",
    "page_image",
    "search",
)

# A page's words run to hundreds of letters; a stamp ("RECEIVED / DEC 01 2026") or an e-filing header
# printed over a scanned picture runs to a few dozen. A short real page read as a scan is safe: it is
# transcribed and flagged. A picture read as text is not: its requests would be copied from a stamp.
MIN_LETTERS = 200
# A page mostly covered by a picture is a scan unless it carries plenty of text besides.
IMAGE_COVER = 0.6
MIN_LETTERS_OVER_IMAGE = 600


def usable_text_layer(raw: str | None, image_cover: float = 0.0) -> bool:
    """Whether a page's text layer is its words (else it is a scan)."""
    if raw is None:
        return False
    letters = sum(1 for c in raw if c.isalpha())
    if letters < MIN_LETTERS:
        return False
    return not (image_cover >= IMAGE_COVER and letters < MIN_LETTERS_OVER_IMAGE)


class Unreadable(Exception):
    """A page could not be opened through the Doorway: help or a tool error, never a guess."""


Pages = dict[int, str | None]


def read_file_pages(ctx: Ctx, matter: str, file_id: str, count: int) -> Pages:
    """Every page of one file through the Doorway; a page with no usable text layer comes back as None."""
    pages: Pages = {}
    for p in range(1, count + 1):
        try:
            got = ctx.read(PAGE_TEXT, {"matter": matter, "file": file_id, "page": p})
        except Exception as exc:  # a Doorway refusal reaches the step as an error: it is an unreadable page
            raise Unreadable(f"{file_id} page {p}") from exc
        if not isinstance(got, dict) or got.get("error") or not isinstance(got.get("text"), str | None):
            raise Unreadable(f"{file_id} page {p}")
        pages[p] = got["text"] if usable_text_layer(got["text"]) else None
    return pages


def shown(pages: Pages) -> dict[int, str | None]:
    """Each page as the agent sees it: its own slice of the joined file text, or None for a scan."""
    ft = margins.file_text(pages)
    out: dict[int, str | None] = {}
    for p, raw in pages.items():
        lo, hi = ft.region(p)
        out[p] = ft.text[lo:hi].strip() if raw is not None else None
    return out


def file_entry(survey: dict[str, Any], file_id: Any) -> dict[str, Any] | None:
    return next((f for f in survey["files"] if f["id"] == file_id), None)
