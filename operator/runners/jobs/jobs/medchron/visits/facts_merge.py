"""A visit's fact rows merged by code. $0, no model.

The fact-list writer asks the model for a visit's medical facts as rows, one
call per packet (``Row``); a visit printed in several files states one fact
several times, and one print states it in full where another names it bare.
``merge`` keeps each fact once, in its fullest row, with every page that
states it. A lost fact is worse than a leftover repeat, so every rule leans
to keeping two rows.

Two rules, either one merges. The WORD rule (``joins``, below) is primary and
applies to every row whatever its concept. The KEY rule (``key_same``) is
narrow: the reader fills a key on each row (concept, site, side, status,
value, when), and the reader's concept is too coarse to name a fact on its own
(a procedure, a study, an organ). So two rows merge by key only when the
concept is non-empty and equal (lowercased, whitespace collapsed), site, side,
status and ``neg`` are equal, BOTH values hold a number and are equal after
number normalisation (``visit_check_rules.number_keys``; a value keeps its unit
words, so 10 mg is not 10 mcg): one reading or one dose printed twice under
different framing. An empty value, or one with no number ("negative"), never
merges by key. Under either rule, two rows whose whens are both filled and
differ (after number normalisation) are two facts.

A clause is the row's words in order: lowercased, punctuation and stop words
out, a leading section label out (LABELS, a closed list), number words one to
twelve as digits. Numbers are ``visit_check_rules.number_keys`` (one spelling
of a date, a time, a spinal level). Row A joins row B (``joins``) when the
polarity (``neg``) and the laterality words (left, right, bilateral) match and:

* EQUAL clauses (as sets) with equal numbers, in any category: one diagnosis
  listed as an admission, a final and a visit diagnosis; or
* A INSIDE B, only within one category: A's words appear in B in the same
  order, and A's numbers are among B's (a vital: equal numbers, since a vital
  with another number or another time is another reading). A one-word A joins
  only as B's first word and never as a generic word (WEAK: "pain" or
  "normal" alone never vanishes into a fuller line); this takes a bare drug
  name into its own full line.

A vital's framing words (triage, sitting, oral and the like; room air unless
the row is an oxygen reading) are dropped before comparing, so one reading
under two frames is one row.

Of joined rows the one with more clause words in ``fact`` is kept (a tie
keeps the earlier), with its own category and id, every joined row's
citations, deduplicated, in input order, and the other's value or when where
its own is empty; a row that fits several kept rows joins the fullest.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, replace
from functools import partial
from typing import Iterable

from ...stages import visit_check_rules as R
from ...stages.visit_check_negation import NEGATION, stem

#: The page check's later number spellings stay out: a held job's saved rows merge as
#: they did when its entries were written (``facts_check`` keeps the same reading).
number_keys = partial(R.number_keys, v1=True)

#: The categories a row may carry.
CATS = ("history", "complaint", "exam", "vital", "result", "impression", "medication", "treatment", "plan")
#: A leading section label, stripped before clauses are compared (a closed list).
LABELS = re.compile(
    r"(?i)^\s*(?:(?:visit|admission|admitting|admit|discharge|final|primary|secondary|principal|working|"
    r"clinical|differential|encounter|chief)\s+(?:diagnos[ie]s|dx|impression)|diagnos[ie]s|dx|"
    r"impression|assessment(?:\s+and\s+plan)?|a/p|plan|ros|review of systems|hpi|"
    r"history of present illness|chief complaint|cc|reason for (?:visit|admission|consult(?:ation)?)|"
    r"triage vitals?|vital signs|vitals|exam(?:ination)?|physical exam(?:ination)?|pe|"
    r"allerg(?:y|ies)|medications?|meds|current medications?|home medications?|instructions?|"
    r"discharge instructions?|follow[- ]up)\s*[:\-]\s*"
)
#: Words a clause comparison drops.
STOP = frozenset(
    "a an the of and or to in on at for with by as per was were is are be been being has have had "
    "this that these those it its his her their patient pt".split()
)
LATERAL = frozenset({"left", "right", "bilateral"})
#: Finding words too general to stand alone as a fact another row could absorb.
WEAK = frozenset(
    "pain painful ache aching tender tenderness normal abnormal stable unremarkable negative positive "
    "injury injuries trauma swelling discomfort soreness sore symptom symptoms complaint".split()
)
NUMBER_WORDS = {w: str(i) for i, w in enumerate(
    "zero one two three four five six seven eight nine ten eleven twelve".split()) if i}  # fmt: skip
_NUMBER_WORD = re.compile(r"(?i)\b(" + "|".join(NUMBER_WORDS) + r")\b")

#: Framing words of a vital reading, dropped before two vitals are compared.
FRAME = frozenset(
    "triage ed er vitals vital signs sitting seated standing supine lying oral tympanic temporal axillary rectal".split()
)
ROOM_AIR = frozenset({"room", "air"})
_OXYGEN = re.compile(r"(?i)\b(?:spo2|o2|sat(?:uration)?s?|pulse ox)\b")

Cite = tuple[str, str, int]


@dataclass(frozen=True)
class Row:
    """One medical fact of a visit as the reader returned it."""

    id: str
    cat: str
    fact: str
    neg: bool
    cites: tuple[Cite, ...] = ()
    concept: str = ""
    site: str = ""
    side: str = ""
    status: str = ""
    value: str = ""
    when: str = ""


def digits(text: str) -> str:
    """Number words one to twelve as digits ("three days" -> "3 days")."""
    return _NUMBER_WORD.sub(lambda m: NUMBER_WORDS[m.group(1).lower()], text or "")


def numbers(text: str) -> frozenset[str]:
    return frozenset(number_keys(digits(text)))


def words(text: str, vital: bool = False) -> tuple[str, ...]:
    """The clause in order: label out, lowercased, punctuation and stop words
    out; a vital's framing words out too."""
    body = LABELS.sub("", digits(text), count=1).lower()
    out = [w for w in re.findall(r"[a-z][a-z'\-]*", body) if w not in STOP]
    if vital:
        drop = FRAME if _OXYGEN.search(text) else FRAME | ROOM_AIR
        out = [w for w in out if w not in drop]
    return tuple(out)


def tokens(text: str) -> frozenset[str]:
    return frozenset(words(text))


def weak(word: str) -> bool:
    """A word too general to stand alone as a fact a fuller row could absorb."""
    return word in WEAK or stem(word) in WEAK


def _in_order(a: tuple[str, ...], b: tuple[str, ...]) -> list[int] | None:
    """The positions in `b` where `a`'s words fall in order (each at its first chance), or None."""
    at, out = 0, []
    for w in a:
        while at < len(b) and b[at] != w:
            at += 1
        if at == len(b):
            return None
        out.append(at)
        at += 1
    return out


def _negation_beside(wa: tuple[str, ...], wb: tuple[str, ...], hits: list[int]) -> bool:
    """`b` negates something `a` does not: a negation word `a` lacks, or an unmatched
    one before or between `a`'s words in `b`."""
    if (frozenset(wb) - frozenset(wa)) & NEGATION:
        return True
    return any(w in NEGATION and i not in hits for i, w in enumerate(wb[: hits[-1]]))


def joins(a: Row, b: Row) -> bool:
    """`a` is the fact `b` states: the same clause word for word in order, or `a`
    inside `b` in one category with no negation in `b` that `a` lacks."""
    vital = a.cat == b.cat == "vital"
    wa, wb = words(a.fact, vital), words(b.fact, vital)
    ta, tb = frozenset(wa), frozenset(wb)
    if a.neg != b.neg or not ta or ta & LATERAL != tb & LATERAL:
        return False
    na, nb = numbers(a.fact), numbers(b.fact)
    if ta == tb:
        return wa == wb and na == nb
    if a.cat != b.cat or not ta < tb or not (na == nb if vital else na <= nb):
        return False
    if len(ta) == 1 and (wa[0] != wb[0] or weak(wa[0])):
        return False
    hits = _in_order(wa, wb)
    return hits is not None and not _negation_beside(wa, wb, hits)


def norm(text: str) -> str:
    return " ".join((text or "").lower().split())


Reading = tuple[tuple[str, ...], tuple[str, ...]]


def reading(text: str, units: bool = True) -> Reading:
    """A value or a when in one spelling: its numbers, and (a value) its unit words."""
    t = digits(text or "")
    keys = tuple(number_keys(t))
    if keys and not units:
        return keys, ()
    return keys, tuple(re.findall(r"[a-z]+", re.sub(r"\d", " ", t.lower())))


def _fits(x: Reading, y: Reading) -> bool:
    return x == y or not any(x) or not any(y)


def key_same(a: Row, b: Row) -> bool:
    """One fact by the reader's key (see the module note)."""
    if not norm(a.concept) or norm(a.concept) != norm(b.concept) or a.neg != b.neg:
        return False
    if any(norm(getattr(a, f)) != norm(getattr(b, f)) for f in ("site", "side", "status")):
        return False
    va = reading(a.value)
    if a.cat != b.cat or not va[0] or va != reading(b.value):
        return False
    vital = a.cat == "vital"
    ta, tb = frozenset(words(a.fact, vital)), frozenset(words(b.fact, vital))
    return ta <= tb or tb <= ta  # nested: the shorter row's words all kept; whens checked by `same`


def same(a: Row, b: Row) -> str:
    """How `a` and `b` are one fact: "words", "key", or "" (two facts). Two
    rows the reader dated or timed differently are never one fact."""
    if not _fits(reading(a.when, units=False), reading(b.when, units=False)):
        return ""
    if joins(a, b) or joins(b, a):
        return "words"
    return "key" if key_same(a, b) else ""


def combine(k: Row, r: Row) -> Row:
    """One row for two that state one fact: the fuller (`k` on a tie), with both
    rows' citations in order and the other's value or when where its own is empty."""
    keep, other = (r, k) if len(tokens(r.fact)) > len(tokens(k.fact)) else (k, r)
    cites = tuple(dict.fromkeys((*k.cites, *r.cites)))
    return replace(keep, cites=cites, value=keep.value or other.value, when=keep.when or other.when)


def merge(rows: Iterable[Row]) -> tuple[list[Row], dict[str, int]]:
    """Each fact once, in its fullest row, with every joined row's citations; and
    ``{"rows_in", "rows_out", "merged_groups", "merged_by_key", "merged_by_words"}``."""
    kept: list[Row] = []
    grown: set[int] = set()
    by = {"key": 0, "words": 0}
    n = 0
    for r in rows:
        n += 1
        fits = [(i, how) for i, k in enumerate(kept) if (how := same(k, r))]
        if not fits:
            kept.append(r)
            continue
        at, how = max(fits, key=lambda f: (len(tokens(kept[f[0]].fact)), -f[0]))
        kept[at] = combine(kept[at], r)
        grown.add(at)
        by[how] += 1
    stats = {"rows_in": n, "rows_out": len(kept), "merged_groups": len(grown)}
    return kept, {**stats, "merged_by_key": by["key"], "merged_by_words": by["words"]}


__all__ = [
    "CATS", "LABELS", "Row", "combine", "digits", "joins", "key_same", "merge", "norm", "numbers", "reading", "same",
    "tokens", "weak", "words",
]  # fmt: skip
