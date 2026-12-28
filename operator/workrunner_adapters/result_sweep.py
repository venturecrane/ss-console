"""The document's own words, for result_check: every paragraph of a Word file (body, headers, footers, footnotes,
endnotes), and the sweep that reads each one against what the matter gives.

What refuses: a date or a dollar amount no source gives (an amount that is the sum of cited amounts passes; a
date may be the date written, by the firm's clock, or at an offset from it the firm's own example shows). What is
a NOTE for the agent to judge, never a refusal: a name or a number no matter source gives (``name_not_cited``,
``number_not_cited``), and one found only in the firm's examples or base (``only_in_example``), left out when every
one of the firm's examples has it (the firm's own boilerplate: its name, attorneys, address, bar numbers).

Every finding and note names its part and paragraph, never the words. Legal authority is taken out before any of
it is read (``_AUTHORITY``: California's forms of citation only), and the case names it held are sources for the
short forms that follow.
"""

from __future__ import annotations

import datetime as dt
import difflib
import itertools
import re
import zipfile
from collections.abc import Iterable
from dataclasses import dataclass, field
from io import BytesIO
from typing import Any

from packs.law_ca import wordxml
from packs.law_ca.chronology import values
from packs.law_ca.documents.revise import changes

#: The Word parts read, in this order, and the name each finding gives its part.
PARTS = (("word/document.xml", "body"), ("word/header", "header"), ("word/footer", "footer"),
         ("word/footnotes.xml", "footnote"), ("word/endnotes.xml", "endnote"))  # fmt: skip
_MONTHS = [
    str(m) for m in "January February March April May June July August September October November December".split()
]
_MONTH = "|".join(_MONTHS)
_NTH_DAY = re.compile(rf"\b(?:the\s+)?(\d{{1,2}})(?:st|nd|rd|th)?\s+day\s+of\s+({_MONTH}),?\s+(\d{{4}})", re.I)
_MONTH_DAY = re.compile(rf"\b({_MONTH})\s+(\d{{1,2}})(?:st|nd|rd|th)?\b(?!,?\s*\d{{4}})", re.I)
_TITLES = frozenset("mr mrs ms miss dr hon judge esq jr sr".split())
_WORD_NUMBERS = {w: i for i, w in enumerate(
    "zero one two three four five six seven eight nine ten eleven twelve thirteen fourteen fifteen sixteen "
    "seventeen eighteen nineteen".split())} | {w: 10 * (i + 2) for i, w in enumerate(
    "twenty thirty forty fifty sixty seventy eighty ninety".split())}  # fmt: skip
_SCALES = {"hundred": 100, "thousand": 1_000, "million": 1_000_000}
_IN_WORDS = re.compile(
    r"\b((?:(?:%s|hundred|thousand|million|and)[\s-]+)*(?:%s|hundred|thousand|million))\s+dollars\b"
    % ("|".join(_WORD_NUMBERS), "|".join(_WORD_NUMBERS)), re.I)  # fmt: skip
_TOKEN = re.compile(r"(?<![\w.,/])\d[\d,]*(?:\.\d+)?(?:/\d[\d,]*)?(?![\w/])")
_CAPITAL = re.compile(r"\b[A-Z][a-zA-Z'’-]+")
_PLACEHOLDER = re.compile(r"\s*(?:[\[<{(][^\]>})]{0,60}[\]>})]|[_.\s\-–—]*)\s*")
_PARTY = r"[A-Z][\w'.&-]*(?:,?\s+(?:[A-Z][\w'.&-]*|&|of|the|and|Inc\.|LLC|Co\.|Corp\.))*"
_REPORTER = r"\d+\s+(?:Cal\.\s?(?:App\.\s?)?(?:\d(?:th|d|st|nd|rd))?|U\.S\.|F\.\s?(?:\d(?:th|d))?|S\.\s?Ct\.|P\.\s?\d?d?)\s*(?:Supp\.\s*)?\d+"
_CODES = r"(?:CCP|Code\s+Civ\.\s*Proc\.|Code\s+of\s+Civil\s+Procedure|Civ\.\s*Code|Civil\s+Code|Evid\.\s*Code|Evidence\s+Code|Gov\.\s*Code|Veh\.\s*Code|Pen\.\s*Code|Ins\.\s*Code|Bus\.\s*&\s*Prof\.\s*Code|Cal\.\s*Rules\s+of\s+Court|CACI)"
#: California legal authority, which is no matter fact: case names with the year and reporter, In re, supra and
#: Id. short forms, code sections by name or abbreviation (with the numbers beside them), pin cites, CACI.
_AUTHORITY = re.compile(
    rf"(?:\bIn\s+re\s+{_PARTY}|\b{_PARTY}\s+v\.\s+{_PARTY})(?:\s*\(\d{{4}}\))?(?:\s*{_REPORTER})?(?:,?\s*at\s+p+\.\s*\d+)?"
    rf"|\b[A-Z][\w'-]+,\s+supra(?:,\s*{_REPORTER}|,\s*\d+\s+Cal\.[\w.]*)?(?:,?\s*at\s+p+\.\s*\d+)?"
    rf"|\bId\.(?:,?\s*at\s+p+\.\s*\d+)?|{_REPORTER}(?:,?\s*at\s+p+\.\s*\d+)?"
    rf"|\(\s*\d{{4}}\s*\)|{_CODES}\s*,?\s*(?:§+|sections?|rules?|No\.)?\s*[\d.()a-z-]*"
    rf"|(?:§+|\bsections?\b|\brules?\b)\s*\d[\d.()a-z-]*(?:\s*(?:,|and|-|–)\s*\d[\d.()a-z-]*)*"
)


@dataclass
class Sources:
    """What a document's values may come from: ``strict`` (claims' quotes, the request and its thread, the base:
    dates and amounts), ``matter`` (strict plus the prepared matter's text: names and numbers) and ``firm`` (the
    firm's examples and base: a value only there is a note); ``examples`` each example's own text."""

    strict: list[str]
    matter: list[str] = field(default_factory=list)
    firm: list[str] = field(default_factory=list)
    examples: list[str] = field(default_factory=list)
    cited_cents: list[int] = field(default_factory=list)
    today: dt.date | None = None  # the firm's date; None when prepare gave no timezone


@dataclass
class Paragraph:
    part: str
    n: int
    text: str


def firm_today(zone: str) -> dt.date | None:
    """The date by the firm's clock (its IANA timezone, prepared/index.json ``timezone``); None without one,
    never this machine's clock."""
    from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

    try:
        return dt.datetime.now(ZoneInfo(zone)).date() if zone else None
    except (ZoneInfoNotFoundError, ValueError):
        return None


def _placeholder(text: str) -> bool:
    return bool(_PLACEHOLDER.fullmatch(text)) and len(text.split()) <= 6


def paragraphs(data: bytes) -> list[Paragraph] | None:
    """Every paragraph a reader sees, part by part: highlighted runs included unless a run is a placeholder left
    for a person (cited.py ``shown_text`` leaves every highlighted run out); None for a file that is no Word file."""
    try:
        wordxml.read_xml(data)
        names = zipfile.ZipFile(BytesIO(data)).namelist()
    except (wordxml.WordError, zipfile.BadZipFile):
        return None
    out: list[Paragraph] = []
    count: dict[str, int] = {}
    with zipfile.ZipFile(BytesIO(data)) as z:
        for prefix, part in PARTS:
            for name in sorted(n for n in names if n.startswith(prefix) and n.endswith(".xml")):
                xml = z.read(name).decode("utf-8", errors="replace")
                for p in wordxml.spans(xml, "w:p"):
                    text = ""
                    for r in wordxml.spans(xml, "w:r", p.start, p.end):
                        run = xml[r.start : r.end]
                        shown = wordxml.runs_text(run)
                        text += "" if "<w:highlight" in run and _placeholder(shown) else shown
                    count[part] = count.get(part, 0) + 1
                    out.append(Paragraph(part, count[part], text))
    return out


def text_of(data: bytes) -> str:
    return "\n".join(p.text for p in paragraphs(data) or [])


# -- one file beside another -------------------------------------------------------------------------------


@dataclass
class Compared:
    """One Word file beside the one it was made from, a paragraph at a time, by the words a reader sees."""

    kept: int
    was: int  # how many paragraphs each has
    now: int
    left_out: list[Paragraph] = field(default_factory=list)
    changed: list[tuple[Paragraph, Paragraph]] = field(default_factory=list)  # as it was, as it is
    added: list[Paragraph] = field(default_factory=list)

    def lines(self) -> list[str]:
        """Each difference with its words, for a reader to judge."""
        out = [f"LEFT OUT, {p.part} {p.n}: {_said(p)}" for p in self.left_out]
        out += [f"CHANGED, {now.part} {now.n}: {_said(was)}\n  NOW: {_said(now)}" for was, now in self.changed]
        return out + [f"ADDED, {p.part} {p.n}: {_said(p)}" for p in self.added]


def _said(p: Paragraph) -> str:
    return " ".join(p.text.split())


def compared(base: bytes, now: bytes) -> Compared:
    """``now`` beside ``base``. Capitals and the empty paragraphs are layout. A file that is no Word file has none."""
    was, new = ([p for p in paragraphs(data) or [] if _said(p)] for data in (base, now))
    keys = [[(p.part, _said(p).lower()) for p in paras] for paras in (was, new)]
    out = Compared(0, len(was), len(new))
    for tag, i1, i2, j1, j2 in difflib.SequenceMatcher(None, *keys, autojunk=False).get_opcodes():
        if tag == "equal":
            out.kept += i2 - i1
            continue
        both = min(i2 - i1, j2 - j1)
        out.changed += zip(was[i1 : i1 + both], new[j1 : j1 + both], strict=True)
        out.left_out += was[i1 + both : i2]
        out.added += new[j1 + both : j2]
    return out


# -- readers ---------------------------------------------------------------------------------------------


def _in_words(phrase: str) -> int | None:
    total, now = 0, 0
    for w in re.split(r"[\s-]+", phrase.lower()):
        if w in _WORD_NUMBERS:
            now += _WORD_NUMBERS[w]
        elif w == "hundred":
            now *= 100
        elif w in _SCALES:
            total, now = total + now * _SCALES[w], 0
        elif w != "and":
            return None
    return (total + now) * 100


def dates(text: str) -> set[str]:
    """Every date the text gives, ISO; "the Nth day of Month, YYYY" read as the date it is."""
    text = _NTH_DAY.sub(lambda m: f"{m.group(2).title()} {int(m.group(1))}, {m.group(3)}", text)
    return values.dates_in(text)


def month_days(text: str) -> set[tuple[int, int]]:
    """Each month and day the text gives with no year, and those of every full date."""
    out = {(_MONTHS.index(m.group(1).title()) + 1, int(m.group(2))) for m in _MONTH_DAY.finditer(text)}
    return out | {(int(d[5:7]), int(d[8:10])) for d in dates(text)}


def cents(text: str) -> set[int]:
    """Every amount the text gives, in cents: with cents, $ optional (values._AMOUNT), a whole dollar amount with
    its $, and an amount written in words ("one hundred thousand dollars")."""
    out = values.amounts_in(text)
    out |= {int(m.group(1).replace(",", "")) * 100 for m in re.finditer(r"\$\s?(\d[\d,]*)(?![\d.,]*\d)", text)}
    return out | {c for m in _IN_WORDS.finditer(text) if (c := _in_words(m.group(1))) is not None}


def total_wrong(total: object, parts: object, text: str | None) -> str:
    """What is wrong with a total of money: its parts do not come to it, or ``text``, the words of the document it is in
    (None: not a file code reads), does not print it; "" when it holds. A part with a minus or in brackets is taken off."""
    said, worked = values.cents_of(total), [_signed(p) for p in parts] if isinstance(parts, list) else []
    if said is None or not worked or None in worked:
        return "give the total and each of its parts as one amount of money"
    if (come := sum(p for p in worked if p is not None)) != said:
        return f"its parts come to ${come / 100:,.2f}"
    whole = {str(said // 100)} if said % 100 == 0 else set()  # a table's own column prints no $
    return "" if text is None or said in cents(text) or whole & numbers(text) else "it is not printed there"


def _signed(part: object) -> int | None:
    if not isinstance(part, str):
        return values.cents_of(part)
    bare = part.strip().strip("()").lstrip("-\u2013\u2212 ")
    amount = values.cents_of(bare)
    return amount if amount is None or part.strip()[:1] not in tuple("(-\u2013\u2212") else -amount


def _bare(text: str) -> str:
    """The text with its dates and amounts blanked: what is left for the number reader."""
    text = _NTH_DAY.sub(" ", text)
    for a, b, _ in values.date_spans(text):
        text = text[:a] + " " * (b - a) + text[b:]
    text = re.sub(r"\$\s?\d[\d,]*(?:\.\d+)?|" + values._AMOUNT.pattern, " ", text)
    return _IN_WORDS.sub(" ", _MONTH_DAY.sub(" ", text))


def numbers(text: str) -> set[str]:
    """Every number token, whole: "4" is never found inside "2024"."""
    return {m.group(0).rstrip(",").replace(",", "") for m in _TOKEN.finditer(_bare(text))}


def _word(w: str) -> str:
    return re.sub(r"['’]s$", "", w).lower()


def ordinary(*texts: str) -> frozenset[str]:
    """Words that are never names: the papers' common words, titles, months, and any word the texts use in
    lower case."""
    low = {w for t in texts for w in re.findall(r"\b[a-z][a-z'’-]+\b", t or "")}
    return frozenset(low | set(changes._COMMON) | _TITLES | {m.lower() for m in _MONTHS})


def names(text: str, common: frozenset[str]) -> set[str]:
    """Each capitalised word not opening its sentence that is no ordinary word, lower case and 's removed."""
    out = set()
    for sentence in changes.sentences(text):
        body = sentence.lstrip('"“(')
        out |= {w for m in _CAPITAL.finditer(body) if m.start() > 0 and (w := _word(m.group(0))) not in common}
    return out


def _words_of(texts: Iterable[str]) -> set[str]:
    return {_word(w) for t in texts for w in re.findall(r"[A-Za-z][A-Za-z'’-]+", t or "")}


# -- the sweep -------------------------------------------------------------------------------------------


def _offsets(examples: list[str]) -> set[int]:
    """The day offsets between two dates of one firm example (a reply due 30 days after the letter's date)."""
    out = {0}
    for t in examples:
        got = sorted(dt.date.fromisoformat(d) for d in dates(t))
        out |= {(b - a).days for a, b in itertools.combinations(got, 2) if 0 < (b - a).days <= 120}
    return out


def _sums(amounts: list[int]) -> set[int]:
    """The cited amounts' sums: the whole, and any two or three of them."""
    out = {sum(amounts)} if amounts else set()
    for k in (2, 3):
        out |= {sum(c) for c in itertools.combinations(amounts[:24], k)}
    return out


def sweep(where: dict[str, Any], paras: list[Paragraph], src: Sources, *, amounts: bool = True
          ) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:  # fmt: skip
    """(findings, notes) on ``paras``: dates and amounts no source gives refuse; names and numbers are notes."""
    strict_dates = set().union(*(dates(s) for s in src.strict)) if src.strict else set()
    shifts = _offsets(src.examples)
    today = src.today
    written = {(today + dt.timedelta(days=k)).isoformat() for k in shifts} if today is not None else set()
    allowed_md = set().union(*(month_days(s) for s in src.strict)) if src.strict else set()
    allowed_md |= {(int(d[5:7]), int(d[8:10])) for d in written}
    allowed_cents = set().union(*(cents(s) for s in src.strict)) if src.strict else set()
    allowed_cents |= _sums(src.cited_cents)
    matter_nums = set().union(*(numbers(s) for s in [*src.strict, *src.matter])) if src.strict or src.matter else set()
    firm_nums = [numbers(t) for t in src.firm]
    every_nums = set.intersection(*(numbers(t) for t in src.examples)) if src.examples else set()
    matter_words = _words_of([*src.strict, *src.matter])
    firm_words = _words_of(src.firm)
    every_words = set.intersection(*(_words_of([t]) for t in src.examples)) if src.examples else set()
    common = ordinary(*src.strict, *src.matter, *src.firm, *(p.text for p in paras))
    findings, notes = [], []
    for p in paras:
        at = {**where, "part": p.part, "paragraph": p.n}
        cut = [m.group(0) for m in _AUTHORITY.finditer(p.text)]
        text = _AUTHORITY.sub(" ", p.text)
        cases = _words_of(cut)
        if (dates(text) - strict_dates - written) or (month_days(text) - allowed_md):
            findings.append({"code": "date_not_cited", **at})
        if amounts and cents(text) - allowed_cents:
            findings.append({"code": "amount_not_cited", **at})
        for got, in_matter, in_firm, every, code in (
            (numbers(text), matter_nums, set().union(*firm_nums) if firm_nums else set(), every_nums, "number"),
            (names(text, common) - cases, matter_words | cases, firm_words, every_words, "name"),
        ):
            loose = got - in_matter
            if loose - in_firm:
                notes.append({"code": f"{code}_not_cited", **at})
            if (loose & in_firm) - every:
                notes.append({"code": "only_in_example", "class": code, **at})
    return findings, notes


__all__ = ["PARTS", "Compared", "Paragraph", "Sources", "cents", "compared", "dates", "firm_today", "names", "numbers", "paragraphs",
           "sweep", "text_of", "total_wrong"]  # fmt: skip
