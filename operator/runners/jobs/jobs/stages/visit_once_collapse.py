"""`visit_once`, the last step of one visit before its checks: drop a composed
sentence the visit already says elsewhere. Code, no model call.

Measured 12-03 on the A&P redo (10 visits replayed from saved answers): 6 of 10
fell back "the words grew", and the growth was the same facts stated twice: a
merge that returned about one sentence per fact, repair sentences repeating
them, and union paragraphs put back whole beside composed sentences saying the
same thing (about 3,950 of 4,900 extra words); new detail was 98 words.

A sentence B is said by text A when every content word of B is in A, every
value B states is in A, A and B carry the same negation and hedge words, and
every side word of B is in A ("knee pain" is said by "left knee pain"; "pain"
is never said by "no pain"). Then:

- between composed sentences, B is dropped and A takes B's pages and fact ids
  (of two that say each other, the later one goes);
- a composed sentence said by one sentence of a put-back paragraph that cites
  every page B cites is dropped (the paragraph is the record's own words).

It runs after repair and the reader, so every request the stage made is the
same and a resume reuses every saved answer.
"""

from __future__ import annotations

import re
from dataclasses import replace
from typing import TYPE_CHECKING

from . import merge_falsify as mf, visit_once_check as C

if TYPE_CHECKING:
    from .visit_once_compose import Sent

_SPLIT = re.compile(r"(?<=[.!?;])\s+")


def _content(t: str) -> frozenset[str]:
    return frozenset(mf.tokens(C.prep(t)) - mf.FUNCTION_WORDS)


def says(a: str, b: str) -> bool:
    """Text `a` states everything sentence `b` states."""
    wa, wb = C.watched(a), C.watched(b)
    return (
        _content(b) <= _content(a)
        and C.key_pool(b) <= C.key_pool(a)
        and wa & C.NEGATION == wb & C.NEGATION
        and wa & C.HEDGE == wb & C.HEDGE
        and wb & C.SIDE <= wa & C.SIDE
    )


def collapse(sents: list[Sent]) -> list[Sent]:
    """Each composed sentence another composed sentence already says, dropped
    into that one (which takes its pages and ids)."""
    out = list(sents)
    alive = [True] * len(out)
    size = [len(_content(s.text)) for s in out]
    for i in sorted(range(len(out)), key=lambda k: (size[k], -k)):
        for j in range(len(out)):
            if j != i and alive[j] and says(out[j].text, out[i].text):
                out[j] = replace(out[j], pages=out[j].pages | out[i].pages, ids=out[j].ids + out[i].ids)
                alive[i] = False
                break
    return [s for s, a in zip(out, alive) if a]


def drop_said(sents: list[Sent], back: list[C.Para]) -> list[Sent]:
    """The composed sentences no put-back paragraph already says."""
    paras = [([q for q in _SPLIT.split(mf.split_cited(p.raw)[0]) if q.strip()], frozenset(p.cites.pages)) for p in back]
    return [s for s in sents if not any(s.pages <= pages and any(says(q, s.text) for q in qs) for qs, pages in paras)]
