"""The finisher's fact check: each fact a row brings into its block, and where
it is found.

A fact (a date, dollar figure, number, name or quoted string, read by
``newfacts``) is NEW when its block does not already state it. A new fact is
sourced, with no quote needed, when it is found ANYWHERE in the base document,
the request's own text (quoted history cut, ``asks.own_text``), or a supplied
matter source; the report says which. Only a fact found in none of them needs
the row's ``source``: a quote, word for word in its named file, that carries it.

* a date, dollar figure or number is compared BY VALUE ("3/5/2024" is "March
  5, 2024"; "$1,250" is "1,250.00") against the facts each text states WHOLE
  (``newfacts.read``): a number is never matched by a digit of a date or a
  piece of a money value;
* a name or quoted string is found as a whole word, case insensitive and
  normalised as ``grounding._norm`` normalises.

LABELS. A typed list label that opens a paragraph ("3." "(b)") and continues a
sequence a neighbouring paragraph opens (n-1, n or n+1 of the same kind) is
the list's numbering, not a fact (:func:`strip_label`): renumbering after a
deleted paragraph states no new number.

WHY (2026-11-30, v2 restored). The $0 replay on 22 real good finals and 22
wrong first rounds: wrong facts caused 0 of 20 human redo failures; requiring
a new value to come from the email alone accepted 1 of 22 GOOD finals, because
good revisions copy values from elsewhere in the same document, which code
cannot tell from a transposition. So code proves only that nothing is
fabricated; a moved value is shown in the report's ``values`` (old to new, and
where else it appears) and read by the hold-only model check (``reader.py``).

MARKERS. ``newfacts.read`` drops a ``{{...}}`` marker's contents, so a fact
written inside an ``{{ATTORNEY: ...}}`` marker was never checked. Here a
marker's words are read as text (:func:`unwrap`).
"""

from __future__ import annotations

import re
from typing import Any, Iterable, Mapping

from .. import newfacts
from ..grounding import MIN_QUOTE, _norm
from .edits import Edit, Reason

#: A marker's opening (its label, when it has one) and its close.
_OPEN = re.compile(r"\{\{\s*(?:(?:ATTORNEY|NOT IN RECORD|CLIENT)\s*:?)?")
_CLOSE = re.compile(r"\}\}")
#: A typed label opening a paragraph: "3." "3)" "(3)" "b." "(b)".
_LABEL = re.compile(r"^\s*(?:\((\d{1,3}|[A-Za-z])\)|(\d{1,3}|[A-Za-z])[.)])(?=\s)")
#: An ellipsis splicing a quotation, and the fewest words each spliced piece needs.
_ELLIPSIS = re.compile(r"\s*(?:\.\s?\.\s?\.|\u2026)\s*")
_SPLICE_MIN = 4
_WORD = re.compile(r"[a-z0-9]+")
#: A request's own number in a restated label ("REQUEST NO. 7"); newfacts blanks
#: these before it reads numbers, so a moved one would be invisible.
_REQUEST_NO = re.compile(r"(?i)\bnos?\.?\s*(\d+)\b")


def _words(text: str) -> list[str]:
    return _WORD.findall(unwrap(text).lower())


#: newfacts.read is read a piece at a time: its blanking is per fact, so one
#: piece of a 3 MB source would be quadratic.
_PIECE = 20_000


def unwrap(text: str) -> str:
    """``text`` with each marker's braces and label gone and its words kept."""
    return _CLOSE.sub(" ", _OPEN.sub(" ", text))


def label(text: str) -> tuple[str, int] | None:
    """("d" or "a", its ordinal) of the typed label opening ``text``, or None."""
    m = _LABEL.match(text or "")
    if m is None:
        return None
    v = m.group(1) or m.group(2)
    return ("d", int(v)) if v.isdigit() else ("a", ord(v.lower()) - 96)


def strip_label(text: str, neighbours: Iterable[str]) -> str:
    """``text`` without its opening label when a neighbour opens with the same
    kind of label numbered one less, the same, or one more."""
    mine = label(text)
    if mine is None:
        return text
    near = {label(t) for t in neighbours}
    if any((mine[0], mine[1] + k) in near for k in (-1, 0, 1)):
        return text[_LABEL.match(text).end() :]  # type: ignore[union-attr]
    return text


def new_in_block(text: str, block_text: str) -> list[tuple[str, str]]:
    """(kind, as printed) for each fact ``text`` states that its block does not,
    marker contents read on both sides."""
    found = newfacts.new_facts(unwrap(text), newfacts.known(unwrap(block_text)))
    if _all_capitals(text):
        found = [f for f in found if f[0] != "name"]
    return found


def _all_capitals(text: str) -> bool:
    """A heading written in capitals: its words are not read as names (a
    capitalised ordinary word is not one). Captions are protected regions."""
    letters = [c for c in unwrap(text) if c.isalpha()]
    return len(letters) >= 4 and all(c.isupper() for c in letters)


#: The kinds compared by value.
VALUES = ("date", "dollar figure", "number")


def _pieces(text: str) -> list[str]:
    out, at = [], 0
    while at < len(text):
        end = len(text) if len(text) - at <= _PIECE else text.find("\n", at + _PIECE)
        end = len(text) if end < 0 else end + 1
        out.append(text[at:end])
        at = end
    return out


class Stated:
    """The facts one text states WHOLE, by value (``newfacts.read``): dates,
    month-days, money and whole numbers, never a digit token or a piece of a
    date or a money value. Names and quotations as ``newfacts.known`` reads them."""

    def __init__(self, text: str) -> None:
        t = unwrap(text)
        self.text = t
        self.dates: set[Any] = set()
        self.month_days: set[Any] = set()
        self.money: set[Any] = set()
        self.numbers: set[str] = set()
        for piece in _pieces(t):
            f = newfacts.read(piece)
            self.dates |= {d for d, _ in f.dates}
            self.month_days |= {md for md, _ in f.month_days}
            self.money |= {v for v, _ in f.money}
            self.numbers |= {n for n, _ in f.numbers}
        self.month_days |= {(d.month, d.day) for d in self.dates}
        self._k = newfacts.known(t)

    def has_date(self, d: Any) -> bool:
        return d in self.dates

    def has_month_day(self, md: Any) -> bool:
        return md in self.month_days

    def has_money(self, v: Any) -> bool:
        return v in self.money

    def has_number(self, n: str) -> bool:
        return n in self.numbers

    def has_word(self, w: str) -> bool:
        return self._k.has_word(w)

    def has_quote(self, q: str) -> bool:
        return self._k.has_quote(q)


class Corpus:
    """Where a new fact may already be: the base document, the request's own
    text, each source. Values by value; names and quotations as whole words."""

    def __init__(self, document: str, request: str, sources: Mapping[str, str], *, dates: Iterable[Any] = ()) -> None:
        texts = [("document", document), ("request", request)]
        stamped = sorted({d.strftime("%B %d, %Y") for d in dates})
        if stamped:
            texts.append(("request date", "\n".join(stamped)))
        texts += [(f"source:{name}", text) for name, text in sources.items()]
        self._texts = texts
        self._stated: dict[str, Stated] = {}
        self.places = [(name, _norm(unwrap(t))) for name, t in texts]
        self._words: list[tuple[str, str]] | None = None

    def stated(self, name: str) -> Stated:
        if name not in self._stated:
            self._stated[name] = Stated(dict(self._texts)[name])
        return self._stated[name]

    def where(self, kind: str, raw: str) -> str | None:
        if kind in VALUES:
            return next((n for n, _t in self._texts if not newfacts.new_facts(raw, self.stated(n))), None)
        n = _norm(raw)
        if not n:
            return None
        hit = next((name for name, hay in self.places if f" {n} " in f" {hay} "), None)
        if hit is None and kind == "quoted string":
            hit = self._quote_by_words(raw)
        return hit

    def _quote_by_words(self, raw: str) -> str | None:
        """A quotation whose WORDS are in one text in order (punctuation,
        dashes and spacing aside); one spliced with an ellipsis when each piece
        of at least ``_SPLICE_MIN`` words is."""
        if self._words is None:
            self._words = [(name, f" {' '.join(_words(t))} ") for name, t in self._texts]
        pieces = [p for p in _ELLIPSIS.split(raw) if p.strip()]
        want = [" ".join(_words(p)) for p in pieces]
        if not want or not want[0] or (len(want) > 1 and min(len(w.split()) for w in want) < _SPLICE_MIN):
            return None
        return next((name for name, hay in self._words if all(f" {w} " in hay for w in want)), None)


def _said(facts: list[tuple[str, str]]) -> str:
    return ", ".join(f"{k} {raw!r}" for k, raw in facts)[:300]


def check(
    i: int, e: Edit, text: str, block_text: str, corpus: Corpus, sources: Mapping[str, str]
) -> tuple[list[Reason], dict[str, Any] | None]:
    """(refusals, the row's facts with where each was found) for one row whose
    block will read ``text`` (labels already stripped by the caller); None when
    it brings nothing new."""
    new = new_in_block(text, block_text)
    if not new:
        return [], None
    found = [{"kind": k, "fact": raw, "found_in": corpus.where(k, raw)} for k, raw in new]
    rest = [(f["kind"], f["fact"]) for f in found if f["found_in"] is None]
    out = {"edit": i, "facts": found}
    if not rest:
        return [], out
    src = e.source
    if src is None:
        return [Reason("unsourced_fact", i, f"new facts found nowhere, with no source: {_said(rest)}")], None
    if src.file not in sources:
        return [Reason("source_file_unknown", i, f"no source file {src.file[:80]!r}")], None
    if len(_norm(src.quote)) < MIN_QUOTE:
        return [Reason("source_quote_short", i, "the quote is too short to place in its file")], None
    if f" {_norm(src.quote)} " not in f" {_norm(sources[src.file])} ":
        return [Reason("source_quote_not_in_file", i, f"the quote is not in {src.file[:80]!r}")], None
    with_quote = newfacts.new_facts(unwrap(text), newfacts.Both(newfacts.known(unwrap(block_text)), Stated(src.quote)))
    left = [f for f in rest if f in with_quote]
    if left:
        return [Reason("fact_not_in_quote", i, _said(left))], None
    for f in found:
        if f["found_in"] is None:
            f["found_in"] = f"quote:{src.file}"
    out.update(file=src.file, page=src.page)
    return [], out


# ---- the values a revision changed, made visible ------------------------------------------
def _typed(text: str) -> list[tuple[str, Any, str]]:
    """(kind, value, as printed) for every date, figure, number and name ``text`` states."""
    f = newfacts.read(unwrap(text))
    out: list[tuple[str, Any, str]] = [("date", d, raw) for d, raw in f.dates]
    out += [("date", md, raw) for md, raw in f.month_days]
    out += [("dollar figure", v, raw) for v, raw in f.money]
    out += [("number", n, raw) for n, raw in f.numbers]
    out += [("name", w, raw) for w, raw in f.names]
    out += [("request number", m.group(1), m.group(0)) for m in _REQUEST_NO.finditer(unwrap(text))]
    return list(dict.fromkeys(out))


def _states(s: Stated, kind: str, v: Any) -> bool:
    if kind == "date":
        return s.has_month_day(v) if isinstance(v, tuple) else s.has_date(v)
    if kind == "dollar figure":
        return s.has_money(v)
    if kind == "number":
        return s.has_number(v)
    if kind == "request number":
        return v in {m.group(1) for m in _REQUEST_NO.finditer(s.text)}
    return s.has_word(v)


def changed_values(
    changes: list[dict[str, Any]], blocks: list[str], own: str, quotes: Mapping[int, list[tuple[str, str]]]
) -> list[dict[str, Any]]:
    """Every date, figure, number and name a changed block lost or gained, old
    to new in order within its kind, and where else the new one is:
    ``also`` (the other base blocks, 1-based, that state it), ``from_email``
    (the request's own text states it), ``quoted_from`` (the file of a row's
    quote that states it).

    ``changes``: {"block": 0-based, "before", "after", "inserted"?: bool} per
    touched block; ``blocks``: every base block's text; ``quotes``: per block,
    (file, quote) of its rows' sources. Labels are never values (the caller
    strips them)."""
    email = Stated(own)
    each: dict[int, Stated] = {}

    def at(b: int) -> Stated:
        if b not in each:
            each[b] = Stated(blocks[b])
        return each[b]

    out: list[dict[str, Any]] = []
    for c in changes:
        before, after = _typed(c["before"]), _typed(c["after"])
        old_keys = {(k, v) for k, v, _ in before}
        new_keys = {(k, v) for k, v, _ in after}
        lost = [x for x in before if (x[0], x[1]) not in new_keys]
        got = [x for x in after if (x[0], x[1]) not in old_keys]
        for kind in ("date", "dollar figure", "number", "request number", "name"):
            ls = [x for x in lost if x[0] == kind]
            gs = [x for x in got if x[0] == kind]
            for k in range(max(len(ls), len(gs))):
                o = ls[k][2] if k < len(ls) else ""
                if k >= len(gs):
                    out.append({"block": c["block"] + 1, "kind": kind, "old": o, "new": ""})
                    out[-1].update(also=[], from_email=False, quoted_from=None)
                    continue
                _k, v, raw = gs[k]
                also = [b + 1 for b in range(len(blocks)) if b != c["block"] and _states(at(b), kind, v)]
                src = next((f for f, q in quotes.get(c["block"], []) if _states(Stated(q), kind, v)), None)
                row = {"block": c["block"] + 1, "kind": kind, "old": o, "new": raw, "also": also}
                row.update(from_email=_states(email, kind, v), quoted_from=src)
                if c.get("inserted"):
                    row["inserted"] = True
                out.append(row)
    return out


__all__ = [
    "VALUES",
    "Corpus",
    "Stated",
    "changed_values",
    "check",
    "label",
    "new_in_block",
    "strip_label",
    "unwrap",
]
