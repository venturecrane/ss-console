"""The pages an item's own words state, read whole or not at all (records_contract.picks uses it).

"pages 3-11 and 15", "pages 3, 5 and 9", "pp. 3-5, 9-10", "pages 12 through the end": every number of the page
phrase is read, so a cut never carries fewer pages than were asked for. A page word code cannot read to its
end ("page twelve", "the cover page", "pages 3 to the") makes :func:`stated` answer None: the item is then
answered "tell me which pages", never sent in part. A bare "p." is not read as a page word: "Exhibit P.3" is a
name, not page 3.
"""

from __future__ import annotations

import re

#: "page", "pages" or "pp.", not a page count ("the 17-page declaration") and not "all pages" (the whole file).
_WORD = re.compile(r"(?<![\w-])(?<!\d[\s-])(?:pages?\b|pp\.)", re.I)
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


def stated(asked: str) -> str | None:
    """The pages the item's own words state, as "3-11,15" or "12-end"; "" when they state none; None when a
    page word is there but code cannot read every page it names."""
    ranges: list[str] = []
    for word in _WORD.finditer(asked):
        if _WHOLE_BEFORE.search(asked[: word.start()]):
            continue
        read = _phrase(asked, word.end())
        if read is None:
            return None
        ranges += read[0]
    return ",".join(ranges)


def spans(pages: str, count: int) -> list[tuple[int, int]]:
    """Each stated range as first and last page, "end" read as the file's last page (``count``)."""
    out = []
    for part in pages.split(","):
        start, _, end = part.partition("-")
        out.append((int(start), count if end == END else int(end or start)))
    return out


__all__ = ["END", "spans", "stated"]
