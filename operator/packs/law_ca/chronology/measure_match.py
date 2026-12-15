"""How the bar's measure matches two readers' findings and numbers an entry's sentences. $0, no model.

A MISSED FACT is a short phrase on a page. Two readers' phrases for one fact are matched by code: the same file
and page, then, when either states a number, the same values in the page check's reading
(``pagecheck.reading.number_keys``: "5 mg" and "5mg", "3/4/24" and "03/04/2024" read alike); a fact with no
number is matched by its words, at least half of the shorter phrase's words in the longer, the record's common
short forms read out ("BP" as "blood pressure"). A pair two readers word apart may go unmatched, which only
under-counts a miss; the planted control (``measure_read``) measures that chain each round.

A SENTENCE is what the pack's own splitter (``facts.negation.sentences``) makes of one paragraph of the entry,
its citations out. Headings are never numbered: only paragraphs are split.
"""

from __future__ import annotations

import re
from collections.abc import Iterable
from typing import Any

from packs.law_ca.chronology.facts import negation as N
from packs.law_ca.chronology.pagecheck.reading import number_keys

#: Words that carry no fact: never counted toward a match.
STOP = frozenset(
    "a an and are as at be by for from has had have in is it of on or per the to was were with no not "
    "patient pt reports reported states stated noted notes".split()
)
_WORD = re.compile(r"[a-z]+")
#: At least this share of the shorter phrase's words in the longer: one fact.
SHARE = 0.5
#: The record's common short forms, read as the words they stand for.
SHORT = {
    "bp": "blood pressure", "hr": "heart rate", "rr": "respiratory rate", "temp": "temperature",
    "rom": "range motion", "sob": "shortness breath", "loc": "loss consciousness", "er": "emergency department",
    "ed": "emergency department", "fx": "fracture", "hx": "history", "dx": "diagnosis", "rx": "prescription",
    "tx": "treatment", "lbp": "low back pain", "nkda": "no known drug allergies",
}  # fmt: skip


def numbers(text: str) -> frozenset[str]:
    """The values a phrase states, in the page check's reading."""
    return frozenset(number_keys(text))


def words(text: str) -> frozenset[str]:
    """The phrase's words that carry a fact: lowercased, short forms read out, stop words and numbers out."""
    said = " ".join(SHORT.get(w) or w for w in _WORD.findall(text.lower()))
    return frozenset(w for w in said.split() if w not in STOP and len(w) > 1)


def share(a: frozenset[str], b: frozenset[str]) -> bool:
    """At least half of the shorter set in the longer (two empty sets share nothing)."""
    short, long_ = (a, b) if len(a) <= len(b) else (b, a)
    return bool(short) and len(short & long_) >= SHARE * len(short)


def same_fact(a: str, b: str) -> bool:
    """Whether two phrases name one fact (their pages are compared by the caller)."""
    na, nb = numbers(a), numbers(b)
    if na or nb:
        return na == nb
    return share(words(a), words(b))


def sentences(paragraphs: Iterable[str]) -> list[str]:
    """Every sentence of the paragraphs, citations out, in order, by the pack's own splitter."""
    return [s for para in paragraphs for s in N.sentences(para)]


def matched(a: list[dict[str, Any]], b: list[dict[str, Any]]) -> list[tuple[dict[str, Any], dict[str, Any]]]:
    """Each finding of ``a`` paired with one of ``b`` on its file and page naming the same fact; each used once."""
    used: set[int] = set()
    pairs = []
    for x in a:
        for n, y in enumerate(b):
            if n in used or (x["file"], x["p"]) != (y["file"], y["p"]) or not same_fact(x["fact"], y["fact"]):
                continue
            used.add(n)
            pairs.append((x, y))
            break
    return pairs


__all__ = ["SHARE", "SHORT", "STOP", "matched", "numbers", "same_fact", "sentences", "share", "words"]
