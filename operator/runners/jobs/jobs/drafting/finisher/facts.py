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

ROUND 5 (2026-11-30, an independent reviewer's probes). Each of these was
accepted, fabricated, before:

* a heading in capitals: its words are looked up case-insensitively (never
  dropped), and a capitalised word opening a sentence (:func:`initial_words`,
  which ``newfacts`` never reads as a name) is looked up too. Round 6: one
  found nowhere is a POSSIBLE NAME, not a refusal ("PASS" in a heading and a
  revision verb in a capitals note refused 4 real good finals): it is listed
  in ``values`` and the notes and put to the reader, whose "yes, a name"
  holds. A mixed-case name inside a sentence found nowhere is still refused.
  ``newfacts`` itself is unchanged for the other lanes;
* a request number ("No. 77") is checked like a number (``_REQUEST_NO``).
  Round 6: one continuing the set's numbering (n-1 a request number of the
  base or of the rows' own continued numbers, :func:`continue_sets`) or found
  anywhere as a number is sourced; a jump continuing nothing is refused;
* a number written in words ("ninety", "twenty-one") is a number, looked up
  by value (:func:`number_words`; a bare "one" is not read);
* an ellipsis splice keeps its pieces in order and never leaves out a
  negation (round 6 dropped a three-word minimum gap); each accepted splice
  is listed with the words it leaves out (:func:`spliced`). A transcript's
  line numbers opening a SOURCE's lines are cut before its words are read
  (``_LINE_NO``), never a quote's.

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
#: A transcript's line number opening a line ("12", or page:line "34:12"). A
#: deposition quote running across a line break leaves it out, so a SOURCE's
#: words are also read with them cut; a quote's own numbers are never cut, so a
#: number changed inside a quote is still refused.
_LINE_NO = re.compile(r"(?m)^[ \t]*(?:\d{1,4}:\d{1,2}|\d{1,2})(?=[ \t]|$)")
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
    marker contents read on both sides: ``newfacts``' facts, every capitalised
    word opening a sentence (:func:`initial_words`) and every number written in
    words (:func:`number_words`). A heading in capitals is read like any text:
    its words are names, each looked up case-insensitively (round 5: dropping
    them filed "DECLARATION OF" an invented name)."""
    return _new(text, newfacts.known(unwrap(block_text)), [Stated(block_text)])


def _new(text: str, base: Any, stated: list["Stated"]) -> list[tuple[str, str]]:
    """The new facts of ``text`` against ``base`` (a ``newfacts`` index) and the
    ``stated`` texts it holds (for numbers written in words)."""
    found = newfacts.new_facts(unwrap(text), base)
    if _all_capitals(text):
        found = [(POSSIBLE if k == "name" else k, raw) for k, raw in found]
    found += [(POSSIBLE, w) for w in initial_words(text) if not base.has_word(newfacts._word(w))]
    found += [("number", raw) for n, raw in number_words(text) if not any(s.has_number(n) for s in stated)]
    return list(dict.fromkeys(found))


#: A word that may be a name and may be an ordinary word: one in text written
#: in capitals, or a capitalised word opening a sentence. Found nowhere, it is
#: not refused (round 6: "PASS" in a heading and a revision verb in a capitals
#: note were refused on real good finals); it is listed in ``values``, put to
#: the reader as a question (``reader.py``: a yes holds) and printed in the
#: notes. A mixed-case name inside a sentence found nowhere is still refused.
POSSIBLE = "possible name"


def _all_capitals(text: str) -> bool:
    """Text written in capitals (four letters or more, none lower case)."""
    letters = [c for c in unwrap(text) if c.isalpha()]
    return len(letters) >= 4 and all(c.isupper() for c in letters)


def initial_words(text: str) -> list[str]:
    """Each capitalised word (two letters or more) that opens a sentence or a
    line, which ``newfacts`` never reads as a name. Here it is a name
    candidate: "attended. Zanderfell drove." states a name. An ordinary word
    ("The", "He") is found in the document; one found nowhere is refused.
    A month opening a date is the date's."""
    t = newfacts._strip(unwrap(text))
    nodates = newfacts._blank(t, newfacts._dates(t, newfacts.Found()))
    out = []
    for m in newfacts._WORD.finditer(nodates):
        w = m.group(0)
        if len(w) >= 2 and w[0].isupper() and newfacts._initial(t, m.start()):
            out.append(w)
    return list(dict.fromkeys(out))


#: Numbers written in words. A bare "one" is a pronoun as often as a number
#: ("no one", "one of"), so it counts only inside a compound.
_UNITS = {
    w: i
    for i, w in enumerate(
        "zero one two three four five six seven eight nine ten eleven twelve thirteen fourteen fifteen "
        "sixteen seventeen eighteen nineteen".split()
    )
}
_TENS = {w: 10 * i for i, w in enumerate("twenty thirty forty fifty sixty seventy eighty ninety".split(), 2)}
_SCALE = {"hundred": 100, "thousand": 1000}
_NUMWORD = "|".join(sorted([*_UNITS, *_TENS, *_SCALE], key=len, reverse=True))
_NUMWORDS = re.compile(rf"(?i)\b(?:{_NUMWORD})(?:(?:[\s-]+(?:and[\s-]+)?)(?:{_NUMWORD}))*\b")


def _numword_value(raw: str) -> int | None:
    """The value of a run of number words, or None when it is not one number."""
    words = [w for w in re.split(r"[\s-]+", raw.lower()) if w and w != "and"]
    total = current = 0
    for w in words:
        if w in _UNITS:
            current += _UNITS[w]
        elif w in _TENS:
            current += _TENS[w]
        elif w == "hundred":
            current = max(current, 1) * 100
        elif w == "thousand":
            total += max(current, 1) * 1000
            current = 0
        else:
            return None
    return total + current


def number_words(text: str) -> list[tuple[str, str]]:
    """(digits, as printed) for each number written in words ("ninety",
    "twenty-one", "two hundred"); a bare "one" is not read."""
    out = []
    for m in _NUMWORDS.finditer(unwrap(text)):
        raw = m.group(0)
        if raw.lower() == "one":
            continue
        v = _numword_value(raw)
        if v is not None:
            out.append((str(v), raw))
    return out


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
        self.numbers |= {n for n, _ in number_words(t)}
        self.request_numbers = {m.group(1).lstrip("0") or "0" for m in _REQUEST_NO.finditer(t)}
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
        self._words: list[tuple[str, list[str]]] | None = None
        #: New request numbers that continue a set ("No. 10" after the base's "No. 9", or after
        #: another row's "No. 10"): ``continue_sets`` fills it from every row before any check.
        self.continued: set[str] = set()
        #: Each accepted ellipsis splice: where it was found and the words each gap leaves out.
        self.splices: dict[str, dict[str, Any]] = {}

    def stated(self, name: str) -> Stated:
        if name not in self._stated:
            self._stated[name] = Stated(dict(self._texts)[name])
        return self._stated[name]

    def where(self, kind: str, raw: str) -> str | None:
        if kind == "request number":
            n = _request_no(raw)
            if n in self.continued:
                return "continues the set"
            st = [(name, self.stated(name)) for name, _t in self._texts]
            return next((name for name, x in st if n in x.request_numbers or x.has_number(n)), None)
        if kind == "number" and _numword_value(raw) is not None and not any(c.isdigit() for c in raw):
            n = str(_numword_value(raw))
            return next((name for name, _t in self._texts if self.stated(name).has_number(n)), None)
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
        dashes and spacing aside); or one spliced with an ellipsis whose pieces
        (each at least ``_SPLICE_MIN`` words) are in one text IN ORDER, each
        found after the previous one ends, where no gap the ellipsis stands
        for leaves out a negation (round 5: "did ... see" from "did not see"
        was accepted, and so were pieces in reverse order; round 6 dropped the
        three-word minimum gap, which refused a good quote). An accepted splice's left-out words are kept in
        ``splices`` for the report."""
        if self._words is None:
            self._words = [(name, _words(t)) for name, t in self._texts]
            self._words += [
                (name, _words(_LINE_NO.sub("", t)))
                for name, t in self._texts
                if name.startswith("source:") and _LINE_NO.search(t)
            ]
        pieces = [p for p in _ELLIPSIS.split(raw) if p.strip()]
        want = [_words(p) for p in pieces]
        if not want or not want[0] or (len(want) > 1 and min(len(w) for w in want) < _SPLICE_MIN):
            return None
        for name, hay in self._words:
            gaps = _fit(hay, want, 0, 0)
            if gaps is not None:
                if len(want) > 1:
                    self.splices[raw] = {"found_in": name, "omits": [" ".join(g) for g in gaps]}
                return name
        return None


def _request_no(raw: str) -> str:
    m = _REQUEST_NO.search(raw)
    return (m.group(1).lstrip("0") or "0") if m else ""


#: The words an ellipsis may never leave out ("n't" is read in ``_negates``).
_NEGATION = frozenset(
    "not no never nor neither none nothing without cannot deny denied denies dont didnt doesnt cant wont "
    "isnt wasnt arent werent couldnt wouldnt shouldnt hasnt havent hadnt aint".split()
)
#: Occurrences of one piece tried per text, so a common piece cannot make the search explode.
_TRIES = 64


def _negates(hay: list[str], a: int, b: int) -> bool:
    """A negation among ``hay[a:b]``: a negating word, or the "t" of a split "n't"."""
    return any(hay[k] in _NEGATION or (hay[k] == "t" and k > 0 and hay[k - 1].endswith("n")) for k in range(a, b))


def _at(hay: list[str], piece: list[str], start: int) -> Iterable[int]:
    n, tries = len(piece), 0
    first = piece[0]
    for k in range(start, len(hay) - n + 1):
        if hay[k] == first and hay[k : k + n] == piece:
            yield k
            tries += 1
            if tries >= _TRIES:
                return


def _fit(hay: list[str], want: list[list[str]], k: int, start: int) -> list[list[str]] | None:
    """The gaps (left-out words) when ``want[k:]`` are in ``hay`` in order from
    ``start``, each gap allowed; None when they are not."""
    if k == len(want):
        return []
    for at in _at(hay, want[k], start):
        if k > 0 and _negates(hay, start, at):
            continue
        rest = _fit(hay, want, k + 1, at + len(want[k]))
        if rest is not None:
            return ([hay[start:at]] if k > 0 else []) + rest
    return None


def _said(facts: list[tuple[str, str]]) -> str:
    return ", ".join(f"{k} {raw!r}" for k, raw in facts)[:300]


def _new_request_numbers(text: str, block_text: str) -> list[tuple[str, str]]:
    """("request number", as printed) for each request number ("No. 77") ``text``
    states that its block does not: ``newfacts`` blanks them before it reads
    numbers, so without this "No. 7" to "No. 77" was never checked (round 5)."""
    had = Stated(block_text).request_numbers
    out = [
        ("request number", m.group(0)) for m in _REQUEST_NO.finditer(unwrap(text)) if _request_no(m.group(0)) not in had
    ]
    return list(dict.fromkeys(out))


def continue_sets(corpus: "Corpus", document: str, texts: Iterable[tuple[str, str]]) -> None:
    """Mark in ``corpus.continued`` each new request number (``texts``: each
    row's text and its block's) that continues a set: n is continued when n-1
    is a request number of the base ``document`` or a continued new one.
    Round 6: hand finals add follow-up requests numbered on from the set's last
    (194 false refusals across 4 documents); a jump (77 after 9) continues
    nothing and stays refused unless the number is found."""
    have = {int(n) for n in Stated(document).request_numbers}
    new = {int(_request_no(raw)) for text, block in texts for _k, raw in _new_request_numbers(text, block)}
    grew = True
    while grew:
        grew = False
        for n in sorted(new - have):
            if n - 1 in have:
                have.add(n)
                corpus.continued.add(str(n))
                grew = True


def check(
    i: int, e: Edit, text: str, block_text: str, corpus: Corpus, sources: Mapping[str, str]
) -> tuple[list[Reason], dict[str, Any] | None]:
    """(refusals, the row's facts with where each was found) for one row whose
    block will read ``text`` (labels already stripped by the caller); None when
    it brings nothing new. A quotation spliced with an ellipsis carries
    ``omits``: the words each gap leaves out."""
    new = new_in_block(text, block_text) + _new_request_numbers(text, block_text)
    if not new:
        return [], None
    found = [{"kind": k, "fact": raw, "found_in": corpus.where(k, raw)} for k, raw in new]
    for f in found:
        if f["kind"] == "quoted string" and f["fact"] in corpus.splices and f["found_in"] is not None:
            f["omits"] = list(corpus.splices[f["fact"]]["omits"])
    rest = [(f["kind"], f["fact"]) for f in found if f["found_in"] is None and f["kind"] != POSSIBLE]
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
    quoted = Stated(src.quote)
    with_quote = _new(text, newfacts.Both(newfacts.known(unwrap(block_text)), quoted), [Stated(block_text), quoted])
    with_quote += [r for r in _new_request_numbers(text, block_text) if _request_no(r[1]) not in quoted.request_numbers]
    left = [f for f in rest if f in with_quote]
    if left:
        return [Reason("fact_not_in_quote", i, _said(left))], None
    for f in found:
        if f["found_in"] is None and f["kind"] != POSSIBLE:
            f["found_in"] = f"quote:{src.file}"
    out.update(file=src.file, page=src.page)
    return [], out


def possible_names(sourced: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Every possible name found nowhere, from ``check``'s facts: {"block"
    (1-based, when the caller set it), "word"}, once per block and word."""
    out: list[dict[str, Any]] = []
    for row in sourced:
        for f in row.get("facts") or []:
            if f.get("kind") == POSSIBLE and f.get("found_in") is None:
                x = {"block": row.get("block"), "word": f["fact"]}
                if x not in out:
                    out.append(x)
    return out


def spliced(sourced: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Every accepted quotation spliced with an ellipsis, from ``check``'s
    sourced facts: {"quote", "found_in", "omits"} for the notes."""
    out = []
    for row in sourced:
        for f in row.get("facts") or []:
            if f.get("omits"):
                out.append({"quote": f["fact"], "found_in": f["found_in"], "omits": f["omits"]})
    return out


# ---- the values a revision changed, made visible ------------------------------------------
def _typed(text: str, lower: frozenset[str] = frozenset()) -> list[tuple[str, Any, str]]:
    """(kind, value, as printed) for every date, figure, number (in digits or
    in words), request number and name ``text`` states. A capitalised word
    opening a sentence is a name here when ``lower`` (the words the document
    and the email write in lower case) does not hold it: "Zanderfell" is, "The"
    is not."""
    f = newfacts.read(unwrap(text))
    out: list[tuple[str, Any, str]] = [("date", d, raw) for d, raw in f.dates]
    out += [("date", md, raw) for md, raw in f.month_days]
    out += [("dollar figure", v, raw) for v, raw in f.money]
    out += [("number", n, raw) for n, raw in f.numbers]
    out += [("number", n, raw) for n, raw in number_words(text)]
    out += [("name", w, raw) for w, raw in f.names]
    out += [("name", newfacts._word(w), w) for w in initial_words(text) if newfacts._word(w) not in lower]
    out += [("request number", _request_no(m.group(0)), m.group(0)) for m in _REQUEST_NO.finditer(unwrap(text))]
    return list(dict.fromkeys(out))


def _states(s: Stated, kind: str, v: Any) -> bool:
    if kind == "date":
        return s.has_month_day(v) if isinstance(v, tuple) else s.has_date(v)
    if kind == "dollar figure":
        return s.has_money(v)
    if kind == "number":
        return s.has_number(v)
    if kind == "request number":
        return v in s.request_numbers
    return s.has_word(v)


_LOWER = re.compile(r"\b[a-z][a-z'’]*\b")


def changed_values(
    changes: list[dict[str, Any]],
    blocks: list[str],
    own: str,
    quotes: Mapping[int, list[tuple[str, str]]],
    deleted: Iterable[int] = (),
) -> list[dict[str, Any]]:
    """Every date, figure, number and name a changed block lost or gained, old
    to new in order within its kind, and where else each is:
    ``also`` (the other base blocks, 1-based, that state the NEW value),
    ``old_also`` (the other blocks, 1-based, that still state the OLD value
    once every edit is made: edited blocks read as edited, ``deleted`` blocks
    gone), ``from_email`` (the request's own text states the new value),
    ``quoted_from`` (the file of a row's quote that states it).

    ``changes``: {"block": 0-based, "before", "after", "inserted"?: bool} per
    touched block; ``blocks``: every base block's text; ``quotes``: per block,
    (file, quote) of its rows' sources. Labels are never values (the caller
    strips them)."""
    email = Stated(own)
    lower = frozenset(newfacts._word(w) for w in _LOWER.findall("\n".join([*blocks, own])))
    each: dict[int, Stated] = {}
    edited = {c["block"]: c["after"] for c in changes if not c.get("inserted")}
    gone = set(deleted)
    later: dict[int, Stated] = {}

    def at(b: int) -> Stated:
        if b not in each:
            each[b] = Stated(blocks[b])
        return each[b]

    def after(b: int) -> Stated:
        if b not in later:
            later[b] = Stated(edited[b]) if b in edited else at(b)
        return later[b]

    def old_also(block: int, kind: str, v: Any) -> list[int]:
        return [b + 1 for b in range(len(blocks)) if b != block and b not in gone and _states(after(b), kind, v)]

    out: list[dict[str, Any]] = []
    for c in changes:
        before, now = _typed(c["before"], lower), _typed(c["after"], lower)
        old_keys = {(k, v) for k, v, _ in before}
        new_keys = {(k, v) for k, v, _ in now}
        lost = [x for x in before if (x[0], x[1]) not in new_keys]
        gained = [x for x in now if (x[0], x[1]) not in old_keys]
        for kind in ("date", "dollar figure", "number", "request number", "name"):
            ls = [x for x in lost if x[0] == kind]
            gs = [x for x in gained if x[0] == kind]
            for k in range(max(len(ls), len(gs))):
                o = ls[k][2] if k < len(ls) else ""
                was = old_also(c["block"], kind, ls[k][1]) if k < len(ls) else []
                if k >= len(gs):
                    out.append({"block": c["block"] + 1, "kind": kind, "old": o, "new": ""})
                    out[-1].update(also=[], old_also=was, from_email=False, quoted_from=None)
                    continue
                _k, v, raw = gs[k]
                also = [b + 1 for b in range(len(blocks)) if b != c["block"] and _states(at(b), kind, v)]
                src = next((f for f, q in quotes.get(c["block"], []) if _states(Stated(q), kind, v)), None)
                row = {"block": c["block"] + 1, "kind": kind, "old": o, "new": raw, "also": also, "old_also": was}
                row.update(from_email=_states(email, kind, v), quoted_from=src)
                if c.get("inserted"):
                    row["inserted"] = True
                out.append(row)
    return out


__all__ = [
    "POSSIBLE",
    "VALUES",
    "Corpus",
    "Stated",
    "changed_values",
    "check",
    "continue_sets",
    "initial_words",
    "label",
    "new_in_block",
    "number_words",
    "possible_names",
    "spliced",
    "strip_label",
    "unwrap",
]
