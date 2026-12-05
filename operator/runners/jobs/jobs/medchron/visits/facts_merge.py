"""A visit's fact rows merged by code. $0, no model.

The fact-list writer asks the model for a visit's medical facts as rows, one
call per packet (``Row``); a visit printed in several files states one fact
several times, and one print states it in full where another names it bare.
``merge`` keeps each fact once, in its fullest row, with every page that
states it. A lost fact is worse than a leftover repeat, so every rule leans
to keeping two rows.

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

Of joined rows the one with more clause words is kept (a tie keeps the
earlier), with its own category and id and every joined row's citations,
deduplicated, in input order; a row that fits several kept rows joins the
fullest.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, replace
from typing import Iterable

from ...stages.visit_check_negation import stem
from ...stages.visit_check_rules import number_keys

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


def _in_order(a: tuple[str, ...], b: tuple[str, ...]) -> bool:
    rest = iter(b)
    return all(w in rest for w in a)


def joins(a: Row, b: Row) -> bool:
    """`a` is the fact `b` states: equal clauses, or `a` inside `b` in one category."""
    vital = a.cat == b.cat == "vital"
    wa, wb = words(a.fact, vital), words(b.fact, vital)
    ta, tb = frozenset(wa), frozenset(wb)
    if a.neg != b.neg or not ta or ta & LATERAL != tb & LATERAL:
        return False
    na, nb = numbers(a.fact), numbers(b.fact)
    if ta == tb:
        return na == nb
    if a.cat != b.cat or not ta < tb or not (na == nb if vital else na <= nb):
        return False
    if len(ta) == 1:
        return wa[0] == wb[0] and not weak(wa[0])
    return _in_order(wa, wb)


def same(a: Row, b: Row) -> bool:
    """One fact, either row the fuller."""
    return joins(a, b) or joins(b, a)


def merge(rows: Iterable[Row]) -> tuple[list[Row], dict[str, int]]:
    """Each fact once, in its fullest row, with every joined row's citations;
    and ``{"rows_in", "rows_out", "merged_groups"}``."""
    kept: list[Row] = []
    grown: set[int] = set()
    n = 0
    for r in rows:
        n += 1
        fits = [i for i, k in enumerate(kept) if same(k, r)]
        if not fits:
            kept.append(r)
            continue
        at = max(fits, key=lambda i: (len(tokens(kept[i].fact)), -i))
        k = kept[at]
        cites = tuple(dict.fromkeys((*k.cites, *r.cites)))
        keep = r if len(tokens(r.fact)) > len(tokens(k.fact)) else k
        kept[at] = replace(keep, cites=cites)
        grown.add(at)
    return kept, {"rows_in": n, "rows_out": len(kept), "merged_groups": len(grown)}


__all__ = ["CATS", "LABELS", "Row", "digits", "joins", "merge", "numbers", "same", "tokens", "weak", "words"]
