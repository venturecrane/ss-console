"""A visit's fact rows merged and their words cleaned, by code. $0, no model.

The fact-list writer asks the model for a visit's medical facts as rows, one
call per packet (``Row``); a visit printed in several files states one fact
several times. ``merge`` keeps each fact once, with every page that states it;
``clean_words`` mends a word the reader garbled once when the visit's pages
print its clean spelling often.

Two rows are one fact (``same``) when all of these hold:

* the same polarity (``neg``);
* the same numbers (``visit_check_rules.number_keys``: one spelling of a
  date, a time, a spinal level; number words one to twelve as digits);
* the same laterality words (left, right, bilateral), or neither has one;
* the same clause: lowercased, punctuation and stop words out, a leading
  section label out (LABELS, a closed list), then equal token sets, or the
  smaller (3 tokens or more) inside the larger at 0.9 or more.

The category is never compared: one diagnosis is listed as an impression in
one print and as history in another. The first row in input order is kept and
takes the others' citations, deduplicated, in order.
"""

from __future__ import annotations

import re
from collections import Counter
from dataclasses import dataclass, replace
from typing import Iterable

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
NUMBER_WORDS = {w: str(i) for i, w in enumerate(
    "zero one two three four five six seven eight nine ten eleven twelve".split()) if i}  # fmt: skip
_NUMBER_WORD = re.compile(r"(?i)\b(" + "|".join(NUMBER_WORDS) + r")\b")
CONTAIN = 0.9
MIN_TOKENS = 3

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


def same_clause(a: frozenset[str], b: frozenset[str]) -> bool:
    if a == b:
        return bool(a)
    small, large = (a, b) if len(a) <= len(b) else (b, a)
    return len(small) >= MIN_TOKENS and len(small & large) >= CONTAIN * len(small)


def same(a: Row, b: Row) -> bool:
    """One fact: polarity, numbers, laterality and clause all agree (the category never counts)."""
    if a.neg != b.neg or numbers(a.fact) != numbers(b.fact):
        return False
    ta, tb = tokens(a.fact), tokens(b.fact)
    return ta & LATERAL == tb & LATERAL and same_clause(ta, tb)


def merge(rows: Iterable[Row]) -> tuple[list[Row], dict[str, int]]:
    """Each fact once, the first row kept with every row's citations; and
    ``{"rows_in", "rows_out", "merged_groups"}``."""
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
        kept[at] = replace(k, cites=tuple(dict.fromkeys((*k.cites, *r.cites))))
        grown.add(at)
    return kept, {"rows_in": n, "rows_out": len(kept), "merged_groups": len(grown)}


# ---- words the reader garbled once --------------------------------------------------
_WORD = re.compile(r"[A-Za-z0-9]+")
SHORTEST = 5
TWIN_SEEN = 3
LONG = 8


def distance(a: str, b: str, cap: int) -> int:
    """Levenshtein distance, or ``cap + 1`` once it passes ``cap``."""
    if abs(len(a) - len(b)) > cap:
        return cap + 1
    prev = list(range(len(b) + 1))
    for i, ca in enumerate(a, 1):
        cur = [i]
        for j, cb in enumerate(b, 1):
            cur.append(min(prev[j] + 1, cur[j - 1] + 1, prev[j - 1] + (ca != cb)))
        if min(cur) > cap:
            return cap + 1
        prev = cur
    return prev[-1]


def _shape(model: str, word: str) -> str:
    if model.isupper():
        return word.upper()
    return word[:1].upper() + word[1:].lower() if model[:1].isupper() else word.lower()


def twin(tok: str, seen: Counter[str], known: frozenset[str]) -> str | None:
    """The one clean spelling of a garbled `tok`, or None (a known word, seen
    twice on the pages, a digit in it, no twin, or two)."""
    low = tok.lower()
    if len(tok) < SHORTEST or any(c.isdigit() for c in tok) or low in known or seen[low] > 1:
        return None
    cap = 2 if len(tok) >= LONG else 1
    found = [w for w, c in seen.items() if c >= TWIN_SEEN and w != low and distance(low, w, cap) <= cap]
    return _shape(tok, found[0]) if len(found) == 1 else None


def clean_words(
    rows: Iterable[Row], page_texts: Iterable[str], known_words: Iterable[str]
) -> tuple[list[Row], list[tuple[str, str]]]:
    """Each row with its garbled words mended (``twin``); and the (old, new) pairs replaced."""
    seen = Counter(w.lower() for t in page_texts for w in _WORD.findall(t or ""))
    known = frozenset(w.lower() for w in known_words)
    out: list[Row] = []
    done: list[tuple[str, str]] = []
    for r in rows:
        fix = {t: new for t in dict.fromkeys(_WORD.findall(r.fact)) if (new := twin(t, seen, known))}
        if not fix:
            out.append(r)
            continue
        fact = re.sub(r"[A-Za-z0-9]+", lambda m: fix.get(m.group(0), m.group(0)), r.fact)
        out.append(replace(r, fact=fact))
        done += list(fix.items())
    return out, done


__all__ = ["CATS", "LABELS", "Row", "clean_words", "digits", "merge", "numbers", "same", "tokens", "twin"]
