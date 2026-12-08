"""The rules the records kind holds a selection to, from the one place they are decided: records_contract.

* ``verbatim``: an item's ``asked`` is a run of the request's own words (``records_contract.asked``);
* ``internal``: a file is one of the firm's or SMD's internal papers, by its name or its folder, unless
  the item's own words name it (``records_contract.internal``, with the firm's marks);
* ``real_phrase`` and ``relates``: an item's words name a document, and a chosen file's name or folder
  shares a word with them (``records_contract.relate``, the lane's ranking words);
* the limits: one file emailed whole, a source cut from, a cut's pages, and what one request's replies
  carry (``records_contract.limits``).

The old records lane and the seat's send read the same functions, so the kind fails a job early on the
very rule the seat holds it to at send. :class:`Rules` stays a seam so a test can hold one rule fixed.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from records_contract import asked, batches, internal, limits, relate

#: (asked, request text) -> is ``asked`` a run of the request's own words.
Verbatim = Callable[[str, str], bool]
#: (file name, folder path, the item's own words, the firm's marks) -> is the file internal.
Internal = Callable[[str, str, str, dict[str, Any]], bool]
#: (the item's own words) -> are they enough to name a document.
Phrase = Callable[[str], bool]
#: (file name, folder path, the item's own words) -> does the file share a word with them.
Relates = Callable[[str, str, str], bool]
#: (the rows to attach, each with its name and size) -> do they pack into the replies one request may take.
FitsReplies = Callable[[list[dict[str, Any]]], bool]


@dataclass(frozen=True)
class Rules:
    verbatim: Verbatim
    internal: Internal
    real_phrase: Phrase
    relates: Relates
    fits_replies: FitsReplies
    max_file_bytes: int
    max_source_bytes: int
    max_cut_pages: int
    max_files: int
    max_total_bytes: int
    max_items: int


def _internal(name: str, folder: str, asked_words: str, marks: dict[str, Any]) -> bool:
    firm = internal.Marks(tuple(marks.get("words") or ()), tuple(marks.get("folders") or ()))
    return internal.internal(name, {"asked": asked_words}, firm, folder)


def _fits_replies(rows: list[dict[str, Any]]) -> bool:
    try:
        batches.batches(rows)
    except batches.BatchesRefused:
        return False
    return True


def from_contract() -> Rules:
    """The rules as records_contract holds them."""
    return Rules(
        verbatim=asked.own_words,
        internal=_internal,
        real_phrase=relate.real_phrase,
        relates=relate.relates,
        fits_replies=_fits_replies,
        max_file_bytes=limits.MAX_FILE_BYTES,
        max_source_bytes=limits.MAX_SOURCE_BYTES,
        max_cut_pages=limits.MAX_EXTRACT_PAGES,
        max_files=limits.MAX_FILES,
        max_total_bytes=limits.MAX_TOTAL_BYTES,
        max_items=asked.MAX_ITEMS,
    )
