"""A visit's fact rows merged by code. $0, no model.

The fact-list writer asks the model for a visit's medical facts as rows, one
call per packet (``Row``); a visit printed in several files states one fact
several times, and one print states it in full where another names it bare.
``merge`` keeps each fact once, in its fullest row, with every page that
states it.

Row A joins row B (``joins``) when all of these hold:

* the same polarity (``neg``);
* the same laterality words (left, right, bilateral), or neither has one;
* A's numbers are B's (``visit_check_rules.number_keys``: one spelling of a
  date, a time, a spinal level; number words one to twelve as digits): equal
  for equal clauses, a subset when A is inside B;
* the clause: lowercased, punctuation and stop words out, a leading section
  label out (LABELS, a closed list); then equal token sets, or every token of
  A in B. A single token joins a fuller row only when it is a drug or a
  finding word, never a generic one (``strong``: "pain" or "normal" alone
  never vanishes into a fuller line).

The category is never compared: one diagnosis is listed as an impression in
one print and as history in another. Of two joined rows the one with more
clause tokens is kept (a tie keeps the earlier), with its own category and id
and both rows' citations, deduplicated, in input order.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, replace
from typing import Iterable

from ...stages.visit_check_negation import clinical_word, stem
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


def tokens(text: str) -> frozenset[str]:
    """The clause's words: label out, lowercased, punctuation and stop words out."""
    body = LABELS.sub("", digits(text), count=1).lower()
    return frozenset(w for w in re.findall(r"[a-z][a-z'\-]*", body) if w not in STOP)


def strong(word: str) -> bool:
    """A word that is a fact on its own: a drug or a finding word, not a generic one."""
    return word not in WEAK and stem(word) not in WEAK and clinical_word(word)


def joins(a: Row, b: Row) -> bool:
    """`a` is the fact `b` states: equal clauses and numbers, or `a` wholly inside `b`."""
    ta, tb = tokens(a.fact), tokens(b.fact)
    if a.neg != b.neg or not ta or ta & LATERAL != tb & LATERAL:
        return False
    na, nb = numbers(a.fact), numbers(b.fact)
    if ta == tb:
        return na == nb
    return ta < tb and na <= nb and (len(ta) > 1 or strong(next(iter(ta))))


def same(a: Row, b: Row) -> bool:
    """One fact, either row the fuller (the category never counts)."""
    return joins(a, b) or joins(b, a)


def merge(rows: Iterable[Row]) -> tuple[list[Row], dict[str, int]]:
    """Each fact once, in its fullest row, with every joined row's citations;
    and ``{"rows_in", "rows_out", "merged_groups"}``."""
    kept: list[Row] = []
    grown: set[int] = set()
    n = 0
    for r in rows:
        n += 1
        at = next((i for i, k in enumerate(kept) if same(k, r)), None)
        if at is None:
            kept.append(r)
            continue
        k = kept[at]
        cites = tuple(dict.fromkeys((*k.cites, *r.cites)))
        keep = r if len(tokens(r.fact)) > len(tokens(k.fact)) else k
        kept[at] = replace(keep, cites=cites)
        grown.add(at)
    return kept, {"rows_in": n, "rows_out": len(kept), "merged_groups": len(grown)}


__all__ = ["CATS", "LABELS", "Row", "digits", "joins", "merge", "numbers", "same", "strong", "tokens"]
