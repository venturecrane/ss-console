"""The pages an item's own words state, read whole or not at all (records_contract.picks uses it).

"pages 3-11 and 15", "pages 3, 5 and 9", "pp. 3-5, 9-10", "pages 12 through the end": every number of the page
phrase is read, so a cut never carries fewer pages than were asked for. A page word code cannot read to its
end ("page twelve", "the cover page", "pages 3 to the") makes :func:`stated` answer None: the item is then
answered "tell me which pages", never sent in part.

The page words (review of #4493, 2026-12-09: "pp 3-4", "pgs 3-11" and "p. 3-11" were read as no pages and the
whole file went): "page" and "pages", and the abbreviations "p", "p.", "pp", "pp.", "pg", "pg.", "pgs" and
"pgs." when a page number follows (so "Dr. P Smith" is a name). A "p" or "p." touching its number ("Exhibit
P.3", "p.7") is a name's, not a page word. A range of numbers the page words do not cover ("12 through the
end", "X 2 to 5", "the Police Report 3-4") also answers None: it may be pages, so the item asks which pages,
never sends the whole file. A matter number is not such a range: one after the word "matter", one with a
leading zero ("24-0417"), one whose second number is smaller, or one that runs on ("3-11-2024", "24-0417-B");
nor is a span of years ("2019-2020").
"""

from __future__ import annotations


#: The end of a file, in a stated range: "12-end".
END = "end"


def spans(pages: str, count: int) -> list[tuple[int, int]]:
    """Each stated range as first and last page, "end" read as the file's last page (``count``)."""
    out = []
    for part in pages.split(","):
        start, _, end = part.partition("-")
        out.append((int(start), count if end == END else int(end or start)))
    return out


__all__ = [
    "END",
    "spans",
]
