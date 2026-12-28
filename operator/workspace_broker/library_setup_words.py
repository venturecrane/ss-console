"""How a person names a document on a "set up our ..." list, other than by its number (``library_setup_choose``).

The question names no words to answer with, so the reader takes the ones people use: the date the list printed, the
matter's number, "the second one", "number two", "the newest one", "the one you recommend".

A NAME IS A CHOICE ONLY WHEN NOTHING ELSE IS SAID WITH IT. Past the name, the words beside it must be choosing words
(:data:`_CHOOSING`). "The second one is wrong", "is the second one signed?" and "give me 2 days" name a document or a
number and choose nothing, whatever their words, so there is no list here of words that spoil a choice. The person is
asked again, which costs a reply; a wrong pick makes the firm's file from the wrong document.
"""

from __future__ import annotations

import re
from typing import Any

_MONTHS = ("jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec")
_MONTH = r"(jan(?:uary)?|feb(?:ruary)?|mar(?:ch)?|apr(?:il)?|may|june?|july?|aug(?:ust)?|sept?(?:ember)?|oct(?:ober)?|nov(?:ember)?|dec(?:ember)?)\.?"
_DAY = r"(\d{1,2})(?:st|nd|rd|th)?"
_YEAR = r"(?:,?\s+(\d{4}))?"
_DATES: tuple[tuple[re.Pattern[str], str], ...] = (
    (re.compile(rf"(?i)\b{_MONTH}\s+{_DAY}\b{_YEAR}"), "mdy"),
    (re.compile(rf"(?i)\b(?:the\s+)?{_DAY}\s+(?:of\s+)?{_MONTH}{_YEAR}(?!\w)"), "dmy"),
    (re.compile(r"(?<![\w/.-])(\d{1,2})/(\d{1,2})(?:/(\d{4}|\d{2}))?(?![\w/-])"), "mdy"),
    (re.compile(r"(?<![\w/.@-])(\d{4})-(\d{2})-(\d{2})(?![\w/@-])"), "ymd"),
)
#: A date as it is carried through the line, year 0000 when they gave none.
_CARRIED = re.compile(r"@(\d{4})-(\d{2}-\d{2})@")
_COUNTS = ("one", "two", "three", "four", "five", "six", "seven", "eight", "nine", "ten")
_ORDINALS = ("first", "second", "third", "fourth", "fifth", "sixth", "seventh", "eighth", "ninth", "tenth")
_THING = r"(?:one|document|file|item|option|choice)\b"
_ORD = rf"({'|'.join(_ORDINALS)}|\d{{1,2}}(?:st|nd|rd|th))"
_NTH = re.compile(rf"(?i)\bthe\s+{_ORD}\b|\b{_ORD}(?=\s+{_THING})|^[^\w\x00]*{_ORD}[^\w\x00]*$")
_COUNT = re.compile(
    rf"(?i)\b(?:number|no\.|item|option)\s+({'|'.join(_COUNTS)})\b|^[^\w\x00]*({'|'.join(_COUNTS)})[^\w\x00]*$"
)
#: A bare number: not part of a date, a decimal, an id or a longer number.
_NUMBER = re.compile(r"(?i)(?:\bno\.?\s*|#\s*)?(?<![\w.,/:@-])(\d{1,3})(?![\w/:@-]|[.,]\d)")
_BY_AGE = re.compile(r"(?i)\b(most\s+recent|newest|latest|oldest)\b")
_RECOMMENDED = re.compile(r"(?i)\brecommend(?:ed|ation|ations)?\b")
_TOKEN = re.compile(r"[\w.-]*\d[\w.-]*")
#: What people say around the name of the document they choose.
_CHOOSING = frozenset(
    "a ahead all and any as be base best choice choose dated do document documents each every fine file files firm firm's for "
    "from go going good great happy i i'd i'll in is it item just kind kinds let's lets like looks make matter me my number of "
    "ok okay on one one's ones option our perfect pick please prefer right saved so sure take template thank thanks that the them "
    "then these think this to us use using want we we'd we'll with works would yeah yep yes you your you've".split()
)
_YES = frozenset({"yes", "yep", "yeah", "ok", "okay", "sure"})
_CHOSEN = "\x00"
_CLAUSE_END = re.compile(r"[,;!]|(?<=\?)|\.(?=\s|$)|\s[-\u2013\u2014]+\s")
#: Whether a piece of a line says which document, or to leave the kind alone.
CHOOSES = re.compile(
    rf"(?i)\d|{_NTH.pattern[4:]}|{_COUNT.pattern[4:]}|{_BY_AGE.pattern[4:]}|\brecommend|\bkeep\b|\bleave\b"
)
#: The number they gave is on no list.
UNLISTED = -1


def _carried(match: re.Match[str], order: str) -> str:
    got = dict(zip(order, match.groups(), strict=True))
    month = got["m"].lower()[:3]
    m = _MONTHS.index(month) + 1 if month in _MONTHS else int(month)
    year = got["y"] or "0000"
    if not (1 <= m <= 12 and 1 <= int(got["d"]) <= 31):
        return match.group(0)
    return f" @{'20' + year if len(year) == 2 else year}-{m:02d}-{int(got['d']):02d}@ "


def with_dates(line: str) -> str:
    """``line`` with each date outside quotes carried whole, so no part of one is read as a number on the list."""
    pieces = re.split(r"([\"\u201c][^\"\u201d\n]*[\"\u201d])", line)
    for pattern, order in _DATES:
        pieces[0::2] = [pattern.sub(lambda m, o=order: _carried(m, o), x) for x in pieces[0::2]]
    return "".join(pieces)


#: Said beside a choice, these take it back or limit it. "Bar No. 0123" says none of them.
_DOUBT = re.compile(
    r"(?i)\b(?:no\b(?!\.?\s*#?\d)|not|never|but|wait|except|unless|until|actually|instead|hold|check|wrong)\b|n['\u2019]t\b"
)


def doubted(line: str) -> bool:
    """Whether ``line`` holds a word that takes a choice back or limits it."""
    return _DOUBT.search(line) is not None


def chosen(line: str, candidates: list[dict[str, Any]]) -> set[int]:
    """The listed documents ``line`` chooses, by index; empty when it chooses none, two or more when it does not say
    which one, and :data:`UNLISTED` for a number past the end of the list."""
    picked: set[int] = set()
    saved = [str(c.get("saved_on") or "")[:10] for c in candidates]

    def take(match: re.Match[str], fits: set[int]) -> str:
        picked.update(fits)
        return f" {_CHOSEN} " if fits else match.group(0)

    def dated(m: re.Match[str]) -> str:
        want = m.group(2) if m.group(1) == "0000" else f"{m.group(1)}-{m.group(2)}"
        return take(m, {i for i, day in enumerate(saved) if day.endswith(want)})

    def token(m: re.Match[str]) -> str:
        word = m.group(0).strip(".").lower()
        if re.fullmatch(r"\d{1,3}", word):  # that short is a number on the list
            return m.group(0)
        return take(m, {i for i, c in enumerate(candidates) if str(c.get("matter_number") or "").lower() == word})

    def numbered(m: re.Match[str]) -> str:
        n = int(m.group(1))
        return take(m, {n - 1 if 1 <= n <= len(candidates) else UNLISTED})

    def ordinal(m: re.Match[str]) -> str:
        word = next(g for g in m.groups() if g).lower()
        n = _ORDINALS.index(word) if word in _ORDINALS else int(word[:-2]) - 1
        return take(m, {n if 0 <= n < len(candidates) else UNLISTED})

    def counted(m: re.Match[str]) -> str:
        n = _COUNTS.index(next(g for g in m.groups() if g).lower())
        return take(m, {n if n < len(candidates) else UNLISTED})

    def aged(m: re.Match[str]) -> str:
        end = (min if m.group(1).lower() == "oldest" else max)(saved) if saved and all(saved) else None
        return take(m, {i for i, day in enumerate(saved) if day == end})

    for i, c in enumerate(candidates):
        fid = str(c.get("file_id") or "")
        if fid:
            line = re.sub(rf"(?<![\w-]){re.escape(fid)}(?![\w-])", lambda m, i=i: take(m, {i}), line)
    line = _CARRIED.sub(dated, with_dates(line).replace("\u2019", "'"))
    for pattern, read in ((_NTH, ordinal), (_COUNT, counted), (_BY_AGE, aged), (_TOKEN, token), (_NUMBER, numbered)):
        line = pattern.sub(read, line)
    if candidates and not picked:
        line = _RECOMMENDED.sub(lambda m: take(m, {0}), line)
    beside = [c for c in _CLAUSE_END.split(_RECOMMENDED.sub(" ", line)) if _CHOSEN in c]
    said = {w.strip(".:'\"()").lower() for c in beside for w in re.findall(r"[^\s\x00]+", c)} - {"", "#"}
    if len(candidates) == 1 and not picked and "?" not in line:
        spoken = {w.strip(".,;:!").lower() for w in line.split()}
        return {0} if spoken & _YES and not spoken - _CHOOSING else set()  # a yes to a list of one is that one
    return set() if any("?" in c for c in beside) or said - _CHOOSING or doubted(line) else picked


__all__ = ["CHOOSES", "UNLISTED", "chosen", "doubted", "with_dates"]
