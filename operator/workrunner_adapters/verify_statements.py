"""The statements of a document an independent reader checks against its sources (result_verify.py), each placed on
the pages that may state it.

A STATEMENT is one sentence of a paragraph the sweep reads (result_sweep ``paragraphs``), its legal authority taken
out by the sweep's own pattern (``result_sweep._AUTHORITY``), that carries a value: an amount, a date, a number, a
name, a quoted run or a letter-digit token, each read by result_sweep's own readers. Citation numbers are no value:
a record cite's exhibit, page and line numbers (``Ex. 4 at 12``, ``12:4-9``) are taken out first, and a bare whole
number under 100 is never a value (date fragments, line and page numbers are most of them). A sentence with no value
is kept as a rider (``valued`` False): it is read on the pages its paragraph's other sentences were placed on, and
can be refused only when both readers say the page says otherwise. A paragraph the firm's examples or base also
hold, and every header and footer, is no statement: it is the firm's own text.

A PLACE is a page a statement is read on: a passed claim or bill whose value is in the sentence gives a ``claimed``
page; otherwise the three pages whose values the sentence shares most (``searched``), among every saved page of
every unwalled file and the request's own texts (as the file :data:`REQUEST`). A sentence no page shares a value
with is placed nowhere: nothing is read and nothing is refused (a total the letter added up itself).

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
REQUEST = "(request)"
#: The parts of a Word file read: headers and footers are the firm's letterhead, never a matter fact.
READ_PARTS = frozenset({"body", "footnote", "endnote"})
#: How many searched pages a statement is read on at most.
SEARCHED = 3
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
    """A page a statement is read on: its source file (or :data:`REQUEST`), the page number from 1, and how it was
    found (``claimed`` or ``searched``)."""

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


def statements(paragraphs: Sequence[tuple[str, rs.Paragraph]], firm_texts: Sequence[str]) -> list[Statement]:
    """Every sentence to read of ``paragraphs`` (each a (file name, paragraph) pair, as the sweep reads them): none
    of a header or footer, none of a paragraph the firm's examples or base hold whole, legal authority taken out."""
    firm = _firm_paragraphs(firm_texts)
    out: list[Statement] = []
    for name, p in paragraphs:
        if p.part not in READ_PARTS or not flat(p.text) or flat(p.text) in firm:
            continue
        before = ""
        for i, sentence in enumerate(changes.sentences(p.text), 1):
            text = " ".join(rs._AUTHORITY.sub(" ", sentence).split())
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


def _score(want: frozenset[tuple[str, str]], said: list[str], page: str) -> int:
    if not page.strip():
        return 0
    return len(want & page_keys(page)) + sum(q in flat(page) for q in said)


def place(
    statement: Statement, claims: Sequence[Any], pages_by_file: dict[str, list[str]], request_texts: Sequence[str]
) -> list[Place]:
    """Where ``statement`` is read (module doc): its claimed pages, else its three best searched pages, else none."""
    if not statement.valued:
        return []
    found = claimed(statement, claims)
    if found:
        return found
    want, said = keys(statement.text), quotes(statement.text)
    pool = [(name, n, t) for name, pages in pages_by_file.items() for n, t in enumerate(pages, 1)]
    pool += [(REQUEST, n, t) for n, t in enumerate(request_texts, 1)]
    scored = [(s, i, name, n) for i, (name, n, t) in enumerate(pool) if (s := _score(want, said, t)) > 0]
    return [Place(name, n, "searched") for _s, _i, name, n in sorted(scored, key=lambda x: (-x[0], x[1]))[:SEARCHED]]


# -- the planted control -----------------------------------------------------------------------------------


def _long_date(iso: str) -> str:
    y, m, d = iso.split("-")
    return f"{_MONTH_NAMES[int(m) - 1]} {int(d)}, {y}"


def plants(statement: Statement, page_text: str, seed: Any) -> list[str]:
    """Every control the page offers for the statement (one of its amounts or dates swapped for another value of
    that shape the same page prints), each once, in an order fixed by ``seed``."""
    text = statement.text
    other_cents = sorted(rs.cents(page_text) - rs.cents(text))
    other_dates = sorted(rs.dates(page_text) - rs.dates(text))
    options: list[tuple[int, int, str]] = []
    for m in _DOLLARS.finditer(text):
        options += [(m.start(), m.end(), values.money(c)) for c in other_cents]
    for a, b, _iso in values.date_spans(text):
        options += [(a, b, _long_date(d)) for d in other_dates]
    random.Random(str(seed)).shuffle(options)
    return list(dict.fromkeys(text[:a] + new + text[b:] for a, b, new in options))


def plant(statement: Statement, page_text: str, seed: Any) -> str | None:
    """The control: the statement with one of its amounts or dates swapped for another value of that shape the same
    page prints, chosen by ``seed``; None when the page prints no other value of a shape the statement holds."""
    return next(iter(plants(statement, page_text, seed)), None)


__all__ = ["READ_PARTS", "REQUEST", "Place", "Statement", "claimed", "keys", "page_keys", "place", "plant", "plants",
           "statements", "valued"]  # fmt: skip
