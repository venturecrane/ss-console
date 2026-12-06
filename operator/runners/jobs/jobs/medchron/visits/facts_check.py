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
from functools import partial
from typing import Iterable

from ...stages import visit_check_rules as R
from ...stages.visit_check_negation import BACKWARD, FORWARD, carried, content, key
from ...stages.visit_check_rules import CITES, in_pool, sentences
from .facts_merge import LATERAL, Row, digits, weak

# The page check's later readings (a list's last item, a label naming the place, a
# loosely spaced score) stay out of here: a held job's written entries keep the verdicts
# they were written against (``tests/test_visit_facts_check_pinned.py``).
number_keys = partial(R.number_keys, v1=True)
parts = partial(R.parts, v1=True)
negated_in = partial(R.negated_in, v1=True)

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


#: What ends a negated list: a semicolon or "but" ("No fever, but neck stiffness").
_LIST_END = re.compile(r";|\bbut\b", re.I)


def _item_negated(segs: list[tuple[str, bool]], i: int) -> bool:
    """Segment `i` (a negation's scope, ``parts``) is negated: a cue's list ("No fever,
    chills, or neck stiffness") covers every item, unless a later item of the same list
    carries its own cue ("No fever, neck stiffness, and no nausea."): then only the items
    right after a cue are. A scope with nothing before it (a trailing cue, "neck stiffness
    absent") is negated."""
    before = next((seg for seg, neg in reversed(segs[:i]) if not neg), "")
    if not before.strip() or FORWARD.search(before):
        return True
    for seg, neg in segs[i + 1 :]:
        if neg:
            continue
        if _LIST_END.search(seg):
            return True
        if FORWARD.search(seg):
            return False
    return True


#: A negated list's last item that ``parts`` leaves outside the scope: ", or neck stiffness".
_LAST_ITEM = re.compile(r"\s*,?\s*(?:or|and|nor)\s+(?P<item>.*?)\s*(?:;|\bbut\b|$)", re.I | re.S)


def _last_item(segs: list[tuple[str, bool]], i: int) -> str:
    """Segment `i`'s text that is the last item of the negated list before it, else "" (``parts``
    alternates, so a segment after the first follows a negation's scope)."""
    m = _LAST_ITEM.match(segs[i][0])
    if not m or i == 0 or FORWARD.search(m["item"]):
        return ""
    return m["item"]


def _only_negated(word: str, text: str) -> bool:
    """`text` states `word`, and every time inside a negated list item (``_item_negated``),
    a list's last item after ", or" counted as one."""
    seen = False
    for s in carried(sentences(text)):
        segs = parts(s)
        for i, (seg, neg) in enumerate(segs):
            if word not in content(seg):
                continue
            item = seg if neg else _last_item(segs, i)
            if not (word in content(item) and _item_negated(segs, i)):
                return False
            seen = True
    return seen


#: A negated row's own wording that carries its negation without a cue word ("low suspicion for fracture").
HEDGE = re.compile(
    r"(?i)\b(?:low (?:suspicion|probability|likelihood|concern)|unlikely|less likely|doubtful|improbable)\b"
)


def _own_polarity(row: Row) -> bool:
    """The row's wording decides its polarity: a positive row worded with a cue ("without
    fracture"), a negated row worded with a hedge (``HEDGE``)."""
    return bool(HEDGE.search(row.fact)) if row.neg else _negated(row.fact)


def polarity(row: Row, text: str) -> bool:
    """`text` states the row with its polarity: a negated row's key words (fact and
    site) inside one sentence's negation; a positive row's finding words not ONLY
    negated (``_only_negated``). A row whose own wording decides its polarity
    (``_own_polarity``) needs its words only."""
    if _own_polarity(row):
        return True
    if row.neg:
        objs = tuple(dict.fromkeys((*key(row.fact), *key(row.site))))
        return _negated(text) and (not objs or negated_in(objs, text))
    finding = content(row.concept) or content(digits(row.fact))
    present = [w for w in dict.fromkeys(finding) if w in set(content(text))]
    return not present or not all(_only_negated(w, text) for w in present)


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


def in_paragraph(row: Row, para: str) -> bool:
    """`row` stated across one paragraph (the strict rule): every number of it in a sentence naming
    the row's own words (``anchored``), every side, site and degree word of it in `para` and half its
    content words, with its polarity (``polarity``)."""
    text = digits(CITES.sub(" ", para))
    return loose_in(row, text) and anchored(row, sentences(text)) and polarity(row, text)


def loose_in(row: Row, para: str) -> bool:
    """`row`'s words across one paragraph, nothing anchored and polarity aside: every number of its
    fact in `para`, every side, site and degree word of it and half its content words."""
    text = digits(CITES.sub(" ", para))
    pool = set(number_keys(text))
    if not all(in_pool(k, pool) for k in number_keys(digits(row.fact))):
        return False
    if not _plain_words(row.fact) & MUST_MATCH <= _plain_words(text):
        return False
    have, want = set(content(text)), set(content(digits(row.fact)))
    return set(content(row.site)) <= have and 2 * len(want & have) >= len(want)


def _flipped(row: Row, text: str) -> bool:
    """The row's finding words in `text` only with the opposite polarity: a positive row's only
    negated (``polarity``); a negated row's present, but in no sentence carrying a negation cue
    (a negated row worded with a hedge, "low suspicion for fracture", is never flipped)."""
    if not row.neg or _own_polarity(row):
        return not polarity(row, text)
    finding = set(content(row.concept)) or set(content(digits(row.fact)))
    homes = [s for s in sentences(text) if finding & set(content(s))]
    return bool(homes) and not any(_negated(s) for s in homes)


def _swapped(row: Row, text: str, rows: Iterable[Row]) -> bool:
    """A number of the row sits only in sentences naming another row's words and none of this
    row's, each side's words counted only where the other side lacks them ("minute" names neither
    of a pulse and a breathing rate). Whole sentences: a list ("L4-5 bulge 3 mm, L5-S1 bulge 4 mm")
    or a scale ("7 on a 0 to 10 scale, worse with sitting") keeps its numbers with its words."""
    others = set().union(*(_anchor(r) for r in rows if r.id != row.id))
    own = _anchor(row) - others
    others -= _anchor(row)
    for k in {*number_keys(digits(row.fact)), *number_keys(digits(row.value))}:
        homes = [set(content(s)) for s in sentences(text) if in_pool(k, set(number_keys(digits(s))))]
        if own and homes and all(not own & h and others & h for h in homes):
            return True
    return False


VERDICTS = ("stated", "absent", "polarity", "number", "loose")


def verdict(row: Row, paragraphs: list[str], rows: Iterable[Row] = ()) -> str:
    """How `paragraphs` (an entry's paragraph texts) carry `row`, `rows` being the entry's rows:
    ``stated`` (one sentence, ``stated``, or one paragraph, ``in_paragraph``); ``absent`` (no
    paragraph has even its words, ``loose_in``); ``polarity`` (its words only with the opposite
    polarity); ``number`` (a number of it only in another row's sentences: a swap); ``loose``
    (its words are there, by pronoun, across sentences or in a list). A swap the strict checks
    pass on a shared word ("minute") is still ``number``; a swap inside one sentence that names
    both rows is not caught (``_swapped`` reads whole sentences)."""
    rows = list(rows)
    if not missing_rows([row], "\n\n".join(paragraphs)) or any(in_paragraph(row, p) for p in paragraphs):
        whole = digits(CITES.sub(" ", "\n\n".join(paragraphs)))
        return "number" if _swapped(row, whole, rows) else "stated"
    texts = [digits(CITES.sub(" ", p)) for p in paragraphs if loose_in(row, p)]
    if not texts:
        return "absent"
    kept = [t for t in texts if not _flipped(row, t)]
    if not kept:
        return "polarity"
    return "number" if all(_swapped(row, t, rows) for t in kept) else "loose"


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


__all__ = [
    "VERDICTS",
    "ceiling",
    "in_paragraph",
    "loose_in",
    "missing_rows",
    "repeats",
    "stated",
    "stray_numbers",
    "verdict",
    "words",
]
