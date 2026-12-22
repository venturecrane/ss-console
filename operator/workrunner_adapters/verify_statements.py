"""The statements of a document an independent reader checks against its sources (result_verify.py), each placed on
the pages that may state it.

A STATEMENT is one sentence of a paragraph the sweep reads (result_sweep ``paragraphs``), its legal authority taken
out by the sweep's own pattern (``result_sweep._AUTHORITY``), that carries a value: an amount, a date, a number, a
name, a quoted run or a letter-digit token, each read by result_sweep's own readers. Citation numbers are no value:
a record cite's exhibit, page and line numbers (``Ex. 4 at 12``, ``12:4-9``) are taken out first, and a bare whole
number under 100 is never a value (date fragments, line and page numbers are most of them). A sentence with no value
is kept (``valued`` False) and counted, and is read nowhere. A paragraph the firm's examples or base also
hold, and every header and footer, is no statement: it is the firm's own text.

A PLACE is a page a statement is read on: a passed claim or bill whose value is in the sentence gives a ``claimed``
page, and that is the only kind of place. A sentence no passed claim's value is in is placed nowhere: nothing is
read and nothing is refused (a total the letter added up itself, a sentence of names only).

No name, value, kind of document or matter is typed in here: every value is found by the readers above.
"""

from __future__ import annotations

import functools
import random
import re
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from typing import Any

from packs.law_ca.chronology import values
from packs.law_ca.documents.revise import changes
from workrunner_adapters import result_sweep as rs

#: The source name a request's own text is placed under (no file is named with parentheses round it alone).
#: The parts of a Word file read: headers and footers are the firm's letterhead, never a matter fact.
READ_PARTS = frozenset({"body", "footnote", "endnote"})
#: A whole number below this is no value by itself (a page, line or exhibit number, a day of a month).
SMALL = 100
_QUOTE = re.compile(r"[“\"]([^”\"]{3,})[”\"]")
#: A token of letters and digits together (a claim number, a code): never a bare ordinal such as 3rd.
_CODE = re.compile(r"(?<![\w-])(?=[\w-]*\d)(?=[\w-]*[A-Za-z])[A-Za-z0-9][\w-]*[A-Za-z0-9](?![\w-])")
_ORDINAL = re.compile(r"\d+(?:st|nd|rd|th)", re.I)
#: A record cite's numbers: an exhibit, tab, page, paragraph or line with its numbers, "at 12", and 12:4-9.
_CITE = re.compile(
    r"(?i)\b(?:ex(?:h(?:ibit)?)?s?\.?|tabs?\.?|p{1,2}\.|pages?|paras?\.?|lines?|ll?\.|at|bates)\s*"
    r"[A-Z]?-?\d[\d:,\s–-]*(?:\s*at\s+\d[\d:,–-]*)?|¶+\s*\d[\d,\s–-]*|\b\d+:\d+(?:[–-]\d+)?(?::\d+)?\b"
)
_DOLLARS = re.compile(r"\$\s?\d[\d,]*(?:\.\d{2})?|(?<![\w.$])(?:\d{1,3}(?:,\d{3})+|\d+)\.\d{2}(?!\d)")
_MONTH_NAMES = tuple("January February March April May June July August September October November December".split())


@dataclass(frozen=True)
class Statement:
    """One sentence to read: where it is (file name, Word part, paragraph and sentence number from 1), its words
    with legal authority taken out, the sentence before it in its paragraph (context only), and whether it carries a
    value of its own."""

    file: str
    part: str
    paragraph: int
    sentence: int
    text: str
    before: str
    valued: bool


@dataclass(frozen=True)
class Place:
    """A page a statement is read on: its source file the page number from 1, and how it was
    found (``claimed`` by the document's own passed claim or bill, or ``found`` by the figure it prints)."""

    source: str
    page: int
    how: str


def flat(text: str) -> str:
    return " ".join(str(text or "").split()).lower()


def quotes(text: str) -> list[str]:
    """Each quoted run of the text, flattened."""
    return [q for m in _QUOTE.finditer(text) if (q := flat(m.group(1)))]


def _codes(text: str) -> set[str]:
    return {m.group(0).lower() for m in _CODE.finditer(text) if not _ORDINAL.fullmatch(m.group(0))}


def _numbers(text: str) -> set[str]:
    """The sweep's whole numbers, none of a cite and none below :data:`SMALL`."""
    return {n for n in rs.numbers(text) if not (n.isdigit() and int(n) < SMALL)}


def keys(text: str) -> frozenset[tuple[str, str]]:
    """The values a sentence states, each as code compares it: amounts in cents, dates as ISO, whole numbers, names
    (lower case), letter-digit tokens. A record cite's numbers are taken out first."""
    out = {("c", str(c)) for c in rs.cents(text)} | {("d", d) for d in rs.dates(text)}
    bare = _CITE.sub(" ", text)
    out |= {("n", n) for n in _numbers(bare)} | {("t", t) for t in _codes(bare)}
    return frozenset(out | {("w", w) for w in rs.names(bare, rs.ordinary(text))})


@functools.lru_cache(maxsize=8192)
def page_keys(text: str) -> frozenset[tuple[str, str]]:
    """Every value a page prints, as :func:`keys` gives a sentence's: any word of the page may be a name."""
    out = {("c", str(c)) for c in rs.cents(text)} | {("d", d) for d in rs.dates(text)}
    out |= {("n", n) for n in rs.numbers(text)} | {("t", t) for t in _codes(text)}
    return frozenset(out | {("w", w) for w in rs._words_of([text])})


def valued(text: str) -> bool:
    return bool(keys(text) or quotes(text))


def _firm_paragraphs(firm_texts: Iterable[str]) -> set[str]:
    return {f for t in firm_texts for line in str(t or "").splitlines() if (f := flat(line))}


#: A table cell of at most this many words is a bare value, said with its row and column labels (verify_tables.py);
#: a longer one is a sentence that carries its own subject.
BARE_WORDS = 3


def statements(paragraphs: Sequence[tuple[str, rs.Paragraph]], firm_texts: Sequence[str],
               labels: dict[tuple[str, int], tuple[str, str]] | None = None) -> list[Statement]:  # fmt: skip
    """Every sentence to read of ``paragraphs`` (each a (file name, paragraph) pair, as the sweep reads them): none
    of a header or footer, none of a paragraph the firm's examples or base hold whole, legal authority taken out.
    ``labels``: a body paragraph in a table cell, by (file name, paragraph number), to (row label, column heading); a
    bare value there is said as ``row | column: value``, so a figure is read under the heading it was put under."""
    firm = _firm_paragraphs(firm_texts)
    out: list[Statement] = []
    for name, p in paragraphs:
        if p.part not in READ_PARTS or not flat(p.text) or flat(p.text) in firm:
            continue
        before = ""
        for i, sentence in enumerate(changes.sentences(p.text), 1):
            text = " ".join(rs._AUTHORITY.sub(" ", sentence).split())
            label = " | ".join(x for x in (labels or {}).get((name, p.n), ()) if x) if p.part == "body" else ""
            if label and text and len(p.text.split()) <= BARE_WORDS:
                text = f"{label}: {text}"
            if not re.search(r"[A-Za-z]{2}", text):
                continue
            out.append(Statement(name, p.part, p.n, i, text, before, valued(text)))
            before = text
    return out


# -- placing -----------------------------------------------------------------------------------------------


def _claim_holds(claim: dict[str, Any], text: str, have: frozenset[tuple[str, str]]) -> bool:
    """A passed claim's or bill's value is in the sentence: a bill's amount among its amounts, a claim's values all
    among its values (or its words in the sentence)."""
    if "amount" in claim and "text" not in claim:
        amount = str(claim["amount"])
        cents = rs.cents(amount if "$" in amount else "$" + amount)
        return len(cents) == 1 and ("c", str(next(iter(cents)))) in have
    value = str(claim.get("text") or "")
    want = keys(value)
    return bool(want and want <= have) or bool(flat(value) and flat(value) in flat(text))


def claimed(statement: Statement, claims: Sequence[Any]) -> list[Place]:
    """The pages a passed claim or bill whose value is in the sentence cites, each once. A claim's ``file`` is
    taken as given: result_verify names each by the file's name before placing (a claim may give its id)."""
    have, out = keys(statement.text), []
    for c in claims:
        if not isinstance(c, dict) or not isinstance(c.get("file"), str) or type(c.get("page")) is not int:
            continue
        if _claim_holds(c, statement.text, have):
            place = Place(c["file"], c["page"], "claimed")
            out += [] if place in out else [place]
    return out


#: The part a reader names (verify_reader ``PARTS``) for each kind of value :func:`keys` finds.
_PART = {"c": "amount", "d": "date", "n": "other", "w": "name", "t": "code"}
#: What a claim of words alone (no value code can compare) is cited for.
_WORDS = frozenset({"quote", "action", "other"})


def cited(statement: Statement, claims: Sequence[Any]) -> dict[tuple[str, int], frozenset[str]]:
    """For each page the statement is read on, the parts that page was cited for: a bill's amount, the kinds of
    value in a claim's text (its words alone: a quote or an action). A reader's ``differs`` on any other part is
    about something the author never rested on that page (the same amount there in another role), and refuses
    nothing."""
    have, out = keys(statement.text), {}
    for c in claims:
        if not isinstance(c, dict) or not isinstance(c.get("file"), str) or type(c.get("page")) is not int:
            continue
        if _claim_holds(c, statement.text, have):
            bill = "amount" in c and "text" not in c
            parts = frozenset({"amount"}) if bill else frozenset(_PART[t] for t, _v in keys(str(c.get("text") or "")))
            at = (c["file"], c["page"])
            out[at] = out.get(at, frozenset()) | (parts or _WORDS)
    return out


def place(statement: Statement, claims: Sequence[Any]) -> list[Place]:
    """Where ``statement`` is read: the pages its own passed claims and bills cite, and nowhere else. A sentence no
    claim's value is in is read nowhere and never refused: a page found by search can print the same name or
    amount in another role, and a true sentence must not be refused on a page its author never cited."""
    return claimed(statement, claims) if statement.valued else []


#: A figure or date printed on more pages than this is too common to settle by reading them all: it is not read.
FOUND_MAX = 4


def found(statement: Statement, pages: dict[str, list[str]]) -> tuple[list[Place], frozenset[str]]:
    """(where a statement no claim covers is read, the parts it is read for): every page that prints ALL of its
    amounts and dates, when every saved page has text and those pages are at most :data:`FOUND_MAX`. Every such page
    is read, because only all of them together can show that no page gives the figure the role the sentence gives
    it (result_verify ``decide``). A statement with no amount or date, a figure no page prints (a sum, the date
    written), one printed too widely, or a matter with a page that has no text: read nowhere."""
    want = {k for k in keys(statement.text) if k[0] in "cd"}
    if not want or any(not t.strip() for texts in pages.values() for t in texts):
        return [], frozenset()
    hits = [
        Place(src, n, "found") for src in sorted(pages) for n, t in enumerate(pages[src], 1) if want <= page_keys(t)
    ]
    return (hits, frozenset(_PART[t] for t, _v in want)) if 0 < len(hits) <= FOUND_MAX else ([], frozenset())


# -- the planted control -----------------------------------------------------------------------------------


def _long_date(iso: str) -> str:
    y, m, d = iso.split("-")
    return f"{_MONTH_NAMES[int(m) - 1]} {int(d)}, {y}"


def plants(statement: Statement, page_text: str, seed: Any) -> list[str]:
    """Every control for the statement on the page: one of its amounts or dates replaced by a value of that shape
    the page does NOT print, so the page can never state the control and a reader that answers ``states`` for it
    did not read; each once, in an order fixed by ``seed``."""
    import datetime

    text, rng = statement.text, random.Random(str(seed))
    on_page_cents, on_page_dates = rs.cents(page_text) | rs.cents(text), rs.dates(page_text) | rs.dates(text)
    options: list[tuple[int, int, str]] = []
    for m in _DOLLARS.finditer(text):
        for c in sorted(rs.cents(m.group(0) if "$" in m.group(0) else "$" + m.group(0))):
            for add in rng.sample(range(1_00, 900_00), 2):
                new = c + add
                while new in on_page_cents:
                    new += 1_37
                options.append((m.start(), m.end(), values.money(new)))
    for a, b, iso in values.date_spans(text):
        for days in rng.sample(range(40, 300), 2):
            new = datetime.date.fromisoformat(iso) + datetime.timedelta(days=days)
            while new.isoformat() in on_page_dates:
                new += datetime.timedelta(days=1)
            options.append((a, b, _long_date(new.isoformat())))
    rng.shuffle(options)
    return list(dict.fromkeys(text[:a] + new + text[b:] for a, b, new in options))


def plant(statement: Statement, page_text: str, seed: Any) -> str | None:
    """The first of :func:`plants`; None when the statement holds no amount and no date."""
    return next(iter(plants(statement, page_text, seed)), None)


__all__ = ["READ_PARTS", "Place", "Statement", "cited", "claimed", "found", "keys", "page_keys", "place", "plant", "plants",
           "statements", "valued"]  # fmt: skip
