"""Where text names a response by its number, read by code: "No. 9", "Nos. 4,
7-9 and 15", "#3", "Response 12.1", "RFP 6", "On 11, ...".

Used twice by the revision of a request's filed responses: an email
instruction's numbers must be the numbers its own quote names
(``instructions.py``), and every number the email names must sit inside a
quote code kept, so nothing the attorney asked about is dropped on the floor.

A number is only ever read after a word that says it is a response number;
a bare figure ("$2,500", "2026", "5 visits") is never one. Two readings widen
that, both from form interrogatory numbering: a series ("the 8 series", "8.x",
"all of 8") is read as ``8.*``, every N.k response of a set that has no
response 8 (``instructions.py`` expands it); and once the text has named a
series or a dotted number, a bare dotted number after it ("Also, 10.1 should
...") is one too.

A bare dotted number, or a run of them ("8.1 through 8.8"), is also read
anywhere in the text when every number in it is a response of a document the
revision has (``known``, from the filed form interrogatory responses): 2026-12-01,
an email asked changes to "8.1 through 8.8" and "10.1" with no lead word, code
read no number in either quote, and the read was refused twice
(``revise_unchecked``). A figure that is no filed response ("1.5 hours") is
still never read.

A number is whole: "No. 482913" is no response 482. One that labels the
matter rather than a response ("Matter No. 7", "Case No. 24-01877", "Claim
#12/3") is not read.
"""

from __future__ import annotations

import re

#: The words that say a number after them is a response number.
_LEAD = (
    r"(?:\bnos?\b\.?|\bnumbers?\b|#|\bresponses?\b(?:\s+(?:to|for))?|\brequests?\b(?:\s+for\s+\w+)?"
    r"|\binterrogator(?:y|ies)\b|\brogs?\b|\bsrogs?\b|\bfrogs?\b|\brfps?\b|\brfas?\b|\bitems?\b)"
)
#: Whole numbers only: no digit (or digit and point) before, no digit after.
_NUM = r"(?<!\d)(?<!\d\.)\d{1,3}(?:\.\d{1,2})?(?!\.?\d)"
_JOIN = r"(?:\s*(?:,|;|&|\band\b|\bor\b|-|–|—|\bthrough\b|\bthru\b|\bto\b)\s*(?:(?:nos?\.?|#)\s*)?)"
_LIST = rf"{_NUM}(?:{_JOIN}{_NUM})*"
#: A lead word, optionally another ("Request No."), then a list of numbers.
MENTION = re.compile(rf"(?i){_LEAD}(?:\s*{_LEAD})*\s*({_LIST})")
#: "On 11, add ..." / "For 9: ..." at the start of a sentence or line.
_ON = re.compile(rf"(?im)(?:^|(?<=[.!?:;\n])\s*)(?:on|for|in|re:?)\s+({_LIST})\s*[,:]")
_RANGE = re.compile(rf"({_NUM})\s*(?:-|–|—|\bthrough\b|\bthru\b|\bto\b)\s*({_NUM})", re.I)
#: The longest range code expands; a longer one is refused as a guess.
MAX_RANGE = 60
#: A series: every N.k response, written ``N.*``.
SERIES = ".*"
_HEAD = r"(?<!\d)(?<!\d\.)(\d{1,3})"
_SERIES = re.compile(
    rf"(?i)(?:{_LEAD}\s*)?(?:{_HEAD}\s*-?\s*series\b|{_HEAD}\.[x*](?![\w*])"
    rf"|\ball\s+of\s+(?:{_LEAD}\s*)?{_HEAD}(?![\d.]))"
)
#: A bare dotted number, read only after a series or a dotted number is named.
_BARE_DOTTED = re.compile(r"(?<![\w$.,/-])(\d{1,3}\.\d{1,2})(?![\w%]|[.,/-]?\d)")
_DOTTED = r"\d{1,3}\.\d{1,2}"
#: A run of bare dotted numbers ("8.1 through 8.8", "10.1 and 10.2"), read when each is a known response.
_BARE_DOTTED_LIST = re.compile(rf"(?<![\w$.,/-])({_DOTTED}(?:{_JOIN}{_DOTTED})*)(?![\w%]|[.,/-]?\d)", re.I)
#: Words that make the number after them the matter's, not a response's.
_NOT_A_RESPONSE = re.compile(r"(?i)\b(?:matter|case|file|claim|policy|docket)\s*$")
_TRAILING_ID = re.compile(r"[-/]\d")
#: Words that make a bare dotted number a citation, a page or an exhibit ("see
#: Section 12.1", "Per \u00a7 17.2"), and a time after it ("at 3.30 pm"): never a response.
_CITED = re.compile(
    r"(?i)(?:\u00a7+|\bsec(?:tion)?s?\.?|\brules?|\bcode|\bpages?|\bpp?\.|\bex(?:hibit)?s?\.?|\bat"
    r"|\bdue|\bdated|\bdeadline(?:\s+(?:is|of))?|\b(?:jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)[a-z]*\.?)\s*$"
)
_TIME = re.compile(r"(?i)\s*[ap]\.?m\b")
#: A unit after a bare dotted number makes it a quantity ("2.5 weeks", "6.2
#: feet"), never a response (review, 2026-12-03); a "$" before it, money.
_UNIT = re.compile(
    r"(?i)\s*(?:%|percent\b|per\s+cent\b|times\b|x\b|(?:day|week|month|year|hour|minute|second|foot|feet|inch|inches"
    r"|pound|lb|mile|mph|yard|meter|kilogram|kg|cm|mm|ft|in|hr|min|yr|mo|wk|dollar|cent)s?\b)"
)


def _expand(listing: str) -> tuple[str, ...]:
    """A listing's numbers in order, ranges expanded ("7-9" is 7, 8, 9;
    "12.1-12.3" is 12.1, 12.2, 12.3). A range code cannot expand is kept as
    its two ends."""
    out: list[str] = []
    rest = listing
    for m in _RANGE.finditer(listing):
        a, b = m.group(1), m.group(2)
        out += _numbers_of(rest[: m.start() - (len(listing) - len(rest))])
        rest = listing[m.end() :]
        out += _span(a, b)
    out += _numbers_of(rest)
    return tuple(dict.fromkeys(out))


def _numbers_of(text: str) -> list[str]:
    return re.findall(_NUM, text)


def _span(a: str, b: str) -> list[str]:
    if "." in a and "." in b and a.split(".")[0] == b.split(".")[0]:
        head, lo, hi = a.split(".")[0], int(a.split(".")[1]), int(b.split(".")[1])
        if lo <= hi and hi - lo <= MAX_RANGE:
            return [f"{head}.{k}" for k in range(lo, hi + 1)]
    if a.isdigit() and b.isdigit() and int(a) <= int(b) and int(b) - int(a) <= MAX_RANGE:
        return [str(k) for k in range(int(a), int(b) + 1)]
    return [a, b]


def series_head(n: str) -> str | None:
    """``"8"`` for the series ``"8.*"``; None for a response number."""
    return n[: -len(SERIES)] if n.endswith(SERIES) else None


def _series(text: str) -> list[tuple[int, int, tuple[str, ...]]]:
    out = []
    for m in _SERIES.finditer(text):
        head = next(g for g in m.groups() if g)
        out.append((m.start(), m.end(), (head + SERIES,)))
    return out


def _dotted_from(found: list[tuple[int, int, tuple[str, ...]]]) -> int | None:
    """Where bare dotted numbers start to be read: the first series or dotted
    number named; None when neither is."""
    at = [s for s, _e, nums in found if any("." in n for n in nums)]
    return min(at) if at else None


def _a_label(text: str, s: int, e: int) -> bool:
    """A number that labels the matter: "Case No. 24-01877", "Claim #12/3"."""
    return bool(_NOT_A_RESPONSE.search(text[max(0, s - 20) : s]) or _TRAILING_ID.match(text, e))


def _cited(text: str, s: int, e: int) -> bool:
    """A bare dotted number that cites a section, rule, code, page or exhibit,
    or tells the time: not a response number."""
    return bool(_CITED.search(text[max(0, s - 12) : s]) or _TIME.match(text, e))


def _known(text: str, known: frozenset[str]) -> list[tuple[int, int, tuple[str, ...]]]:
    """Each run of bare dotted numbers every one of which is a known response."""
    out = []
    for m in _BARE_DOTTED_LIST.finditer(text) if known else ():
        nums = _expand(m.group(1))
        quantity = _UNIT.match(text, m.end(1)) or text[: m.start(1)].rstrip().endswith("$")
        if nums and set(nums) <= known and not quantity and not _cited(text, m.start(1), m.end(1)):
            out.append((m.start(1), m.end(1), nums))
    return out


def mentions(
    text: str, dotted: bool = False, known: frozenset[str] = frozenset()
) -> list[tuple[int, int, tuple[str, ...]]]:
    """Every place ``text`` names response numbers: (start, end, the numbers).
    ``dotted``: read bare dotted numbers from the start (``text`` is a part of
    a longer text that already named a series or a dotted number). ``known``:
    the dotted responses the revision's documents have; a bare run of them is
    read anywhere (module docstring)."""
    text = text or ""
    found = [(m.start(), m.end(), _expand(m.group(1))) for m in MENTION.finditer(text)]
    found += [(m.start(1), m.end(1), _expand(m.group(1))) for m in _ON.finditer(text)]
    found += _series(text)
    found = [f for f in found if not _a_label(text, f[0], f[1])]
    start = 0 if dotted else _dotted_from(found)
    if start is not None:
        found += [
            (m.start(1), m.end(1), (m.group(1),))
            for m in _BARE_DOTTED.finditer(text)
            if m.start() >= start and not _cited(text, m.start(1), m.end(1))
        ]
    found += _known(text, known)
    found.sort(key=lambda f: (f[0], -f[1]))
    out: list[tuple[int, int, tuple[str, ...]]] = []
    for s, e, nums in found:  # an "On 11," inside a lead-word mention is the same mention
        if out and s < out[-1][1]:
            continue
        out.append((s, e, nums))
    return out


def dotted_before(text: str, at: int, known: frozenset[str] = frozenset()) -> bool:
    """Whether ``text`` names a series or a dotted number before ``at``: a part
    of it starting there reads bare dotted numbers (``mentions(dotted=True)``)."""
    start = _dotted_from(mentions(text, known=known))
    return start is not None and start < at


def numbers_in(text: str, dotted: bool = False) -> tuple[str, ...]:
    """Every response number ``text`` names, in order, once each; a series as ``N.*``."""
    return tuple(dict.fromkeys(n for _s, _e, nums in mentions(text, dotted) for n in nums))


__all__ = ["MAX_RANGE", "SERIES", "dotted_before", "mentions", "numbers_in", "series_head"]
