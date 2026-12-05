"""A visit entry written from its fact list, checked against that list by code. $0, no model.

* ``missing_rows``: a row the entry does not state. A row is stated when
  every number of it is in the entry and at least half its content words are
  in one sentence of the entry; a negated row's sentence must also carry a
  negation cue (``visit_check_negation``'s cues).
* ``stray_numbers``: a number of the entry no row states (durations in words
  count: "three days" is 3), compared in ``visit_check_rules``' one spelling
  of dates, times and spinal levels. Citations ("(Exhibit N - p. X-Y)",
  "(FILE: name, p. N)") never count; `ignore` names what else does not
  (the header lines, citation page numbers).
* ``repeats``: paragraphs repeating an earlier paragraph's number of three
  digits or more, or a run of five words (dates and `ignore` out).
* ``words`` and ``ceiling``: the entry's length without citations and its two
  header lines, and the length its rows allow.
"""

from __future__ import annotations

import math
import re
from typing import Iterable

from ...stages.visit_check_negation import BACKWARD, FORWARD, content, key
from ...stages.visit_check_rules import CITES, in_pool, negated_in, number_keys, only_negated, sentences
from .facts_merge import LATERAL, Row, digits, weak

#: Words a sentence must repeat to state a row that has them: its side, and its
#: severity or degree (a fact with "severe" dropped is a lost fact).
DEGREE = frozenset(
    "mild mildly moderate moderately severe severely minimal marked significant acute chronic worsening "
    "worsened improving improved resolved resolving persistent intermittent constant partial complete".split()
)
MUST_MATCH = LATERAL | DEGREE
WORDS_PER_ROW = 9.5
RUN = 5
#: A date in any common spelling (a visit's own dates never make a repeat).
_DATE = re.compile(
    r"(?i)\b(?:\d{1,2}[/-]\d{1,2}[/-]\d{2,4}|\d{4}-\d{2}-\d{2}|"
    r"(?:jan|feb|mar|apr|may|jun|jul|aug|sep|sept|oct|nov|dec)[a-z]*\.?\s+\d{1,2},?\s+\d{4})\b"
)


def _plain(text: str, ignore: Iterable[str] = ()) -> str:
    """Citations out, then each `ignore` string out, number words as digits."""
    t = CITES.sub(" ", text or "")
    for s in sorted({str(x) for x in ignore if str(x).strip()}, key=len, reverse=True):
        t = t.replace(s, " ")
    return digits(t)


def _plain_words(text: str) -> set[str]:
    return set(re.findall(r"[a-z]+", (text or "").lower()))


def _negated(sentence: str) -> bool:
    return bool(FORWARD.search(sentence) or BACKWARD.search(sentence))


def _anchor(row: Row) -> set[str]:
    """The row's own words a sentence holding its numbers must name: its concept and
    site words, else its content words; generic words ("pain") out."""
    words = [*content(row.concept), *content(row.site)] or content(digits(row.fact))
    return {w for w in words if not weak(w)}


def anchored(row: Row, sents: list[str]) -> bool:
    """Every number of the row (fact and value) in a sentence that also names one of
    its own words (``_anchor``): another row's sentence never lends its numbers."""
    nums = {*number_keys(digits(row.fact)), *number_keys(digits(row.value))}
    anchor = _anchor(row)
    for k in nums:
        homes = [s for s in sents if in_pool(k, set(number_keys(digits(s))))]
        if not any(not anchor or anchor & set(content(s)) for s in homes):
            return False
    return True


def polarity(row: Row, text: str) -> bool:
    """`text` states the row with its polarity: a negated row's key words (fact and
    site) inside one sentence's negation; a positive row's finding words not ONLY
    inside negation (unless the row's own wording carries the negation)."""
    if row.neg:
        objs = tuple(dict.fromkeys((*key(row.fact), *key(row.site))))
        return _negated(text) and (not objs or negated_in(objs, text))
    if _negated(row.fact):
        return True
    finding = content(row.concept) or content(digits(row.fact))
    present = [w for w in dict.fromkeys(finding) if w in set(content(text))]
    return not present or not all(only_negated(w, text) for w in present)


def stated(row: Row, entry_sentences: list[str], pool: set[str]) -> bool:
    """Every number of `row` in the entry, each in a sentence naming the row's own
    words (``anchored``); and in one sentence, with the row's polarity
    (``polarity``), the row's value numbers, if it has a value, and either every
    content word of its concept or half its content words; and every side or
    degree word of the row (MUST_MATCH) and every content word of its filled site
    (stemmed: "spines" states "spine") in that sentence."""
    fact = digits(row.fact)
    if not all(in_pool(k, pool) for k in number_keys(fact)) or not anchored(row, entry_sentences):
        return False
    want = set(content(fact))
    concept = set(content(row.concept))
    site = set(content(row.site))
    value = number_keys(digits(row.value))
    must = _plain_words(row.fact) & MUST_MATCH
    for s in entry_sentences:
        if not polarity(row, s) or not must <= _plain_words(s):
            continue
        have = set(content(s))
        if not site <= have:
            continue
        if not all(in_pool(k, set(number_keys(digits(s)))) for k in value):
            continue
        if not want or (concept and concept <= have) or 2 * len(want & have) >= len(want):
            return True
    return False


def missing_rows(rows: Iterable[Row], entry_text: str) -> list[Row]:
    """The rows `entry_text` does not state (``stated``)."""
    text = _plain(entry_text)
    sents = sentences(text)
    pool = set(number_keys(text))
    return [r for r in rows if not stated(r, sents, pool)]


def stray_numbers(rows: Iterable[Row], entry_text: str, ignore: Iterable[str] = ()) -> list[str]:
    """The numbers of `entry_text` (citations and `ignore` out) no row's fact states."""
    allowed = {k for r in rows for k in number_keys(digits(r.fact))}
    skip = {str(x).strip() for x in ignore}
    return [k for k in number_keys(_plain(entry_text, ignore)) if not in_pool(k, allowed) and k not in skip]


def _paragraphs(entry_text: str) -> list[str]:
    return [p for p in re.split(r"\n\s*\n", entry_text or "") if p.strip()]


def _marks(para: str, ignore: Iterable[str]) -> set[str]:
    """A paragraph's numbers of three digits or more and its five-word runs."""
    t = _DATE.sub(" ", _plain(para, ignore))
    nums = {f"n {k}" for k in number_keys(t) if len(re.sub(r"\D", "", k)) >= 3}
    w = re.findall(r"[a-z0-9']+", t.lower())
    return nums | {"w " + " ".join(w[i : i + RUN]) for i in range(len(w) - RUN + 1)}


def repeats(entry_text: str, ignore: Iterable[str] = ()) -> int:
    """Paragraphs sharing a number of three digits or more, or five words in a
    row, with an earlier paragraph."""
    ignore = list(ignore)
    seen: set[str] = set()
    n = 0
    for p in _paragraphs(entry_text):
        m = _marks(p, ignore)
        n += bool(m & seen)
        seen |= m
    return n


def words(entry_text: str) -> int:
    """The entry's words, citations and its two header lines out."""
    lines = [ln for ln in (entry_text or "").splitlines() if ln.strip()]
    return len(re.findall(r"\S+", CITES.sub(" ", "\n".join(lines[2:]))))


def ceiling(rows: Iterable[Row], words_per_row: float = WORDS_PER_ROW) -> int:
    """The words an entry of these rows may run to."""
    return math.ceil(len(list(rows)) * words_per_row)


__all__ = ["ceiling", "missing_rows", "repeats", "stated", "stray_numbers", "words"]
