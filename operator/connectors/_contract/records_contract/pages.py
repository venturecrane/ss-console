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

import re

#: "page" or "pages", not a page count ("the 17-page declaration") and not "all pages" (the whole file); or an
#: abbreviation with its number after it: "pp 3", "pp.3", "pgs. 3", "pg 4", "p. 3", "p 3" (but not "p.3").
_WORD = re.compile(r"(?<![\w-])(?<!\d[\s-])(?:pages?\b|(?:pp|pgs?)\b\.?(?=\s*\d)|p(?:\.\s+|\s+)(?=\d))", re.I)
_WHOLE_BEFORE = re.compile(r"\b(?:all|every|whole|entire|the\s+full)\s+$", re.I)
_NUM = re.compile(r"\s*(\d{1,5})\b")
_TO = re.compile(r"\s*(?:-|–|to\b|through\b|thru\b)", re.I)
_LIST = re.compile(r"\s*(?:,\s*(?:and\b|&)?|and\b|&)", re.I)
_END = re.compile(r"\s*(?:the\s+)?end\b", re.I)
#: The end of a file, in a stated range: "12-end".
END = "end"


def _phrase(text: str, at: int) -> tuple[list[str], int] | None:
    """The ranges of one page phrase starting at ``at``, and where it stops; None when it is not read whole."""
    first = _NUM.match(text, at)
    if first is None:
        return None
    ranges, start, at = [], first.group(1), first.end()
    while True:
        to = _TO.match(text, at)
        if to is not None:
            end = _NUM.match(text, to.end()) or _END.match(text, to.end())
            if end is None:
                return None
            ranges.append(f"{int(start)}-{int(end.group(1)) if end.re is _NUM else END}")
            at = end.end()
        else:
            ranges.append(str(int(start)))
        more = _LIST.match(text, at)
        following = _NUM.match(text, more.end()) if more else None
        if following is None:
            return ranges, at
        start, at = following.group(1), following.end()


#: A range of numbers standing on its own: "3-4", "2 to 5", "12 through the end"; never one that runs on.
_RANGE = re.compile(
    r"(?<![\w/.#-])(\d{1,5})\s*(?:-|–|\bto\b|\bthrough\b|\bthru\b)\s*(\d{1,5}|(?:the\s+)?end\b)(?![\w/.-]*\d|\w)",
    re.I,
)
#: "matter 24-0417", "matter no. 23-1111", "matter #23-1111": the matter, never pages.
_MATTER = re.compile(r"\bmatter\s*[:#]?\s*(?:(?:no\.?|number)\s*[:#]?\s*)?[\w./-]*\d[\w./-]*", re.I)


def _loose_range(text: str) -> bool:
    """Is there a range of numbers the page words did not cover that could be pages (not a matter number)?"""
    for m in _RANGE.finditer(_MATTER.sub(" ", text)):
        start, end = m.group(1), m.group(2)
        if start.startswith("0") or end.startswith("0"):
            continue  # "24-0417": a matter number's shape, never a page
        if end[0].isdigit() and (int(end) < int(start) or all(1900 <= int(n) <= 2100 for n in (start, end))):
            continue  # not a range of pages, or a span of years ("the 2019-2020 tax returns")
        return True
    return False


def stated(asked: str) -> str | None:
    """The pages the item's own words state, as "3-11,15" or "12-end"; "" when they state none; None when a
    page word is there but code cannot read every page it names, or a range of numbers no page word covers
    could be pages."""
    ranges: list[str] = []
    rest, at = [], 0
    for word in _WORD.finditer(asked):
        if _WHOLE_BEFORE.search(asked[: word.start()]):
            continue
        read = _phrase(asked, word.end())
        if read is None:
            return None
        ranges += read[0]
        rest.append(asked[at : word.start()])
        at = read[1]
    rest.append(asked[at:])
    if _loose_range(" ".join(rest)):
        return None
    return ",".join(ranges)


def spans(pages: str, count: int) -> list[tuple[int, int]]:
    """Each stated range as first and last page, "end" read as the file's last page (``count``)."""
    out = []
    for part in pages.split(","):
        start, _, end = part.partition("-")
        out.append((int(start), count if end == END else int(end or start)))
    return out


__all__ = ["END", "spans", "stated"]
