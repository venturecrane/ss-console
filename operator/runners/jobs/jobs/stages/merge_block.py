"""Same block: two sentences citing pages that differ as whole pages but carry
one block of text, printed once in each exhibit (`same_block`).

WHY (2026-12-02, chron-visit-once-2). On a real 287-entry job 70 to 76% of
the repeats crossed pages whose text differs: the same ED vitals block or
medication list reprinted under another fax header, in another exhibit. The
whole-page copy test (`merge_collapse.same_source`) never matched them, and a
dose, vital or lab may drop only between copies, so every one was kept twice.

The test, for sentence `b` (the one that would drop) and `a`:

* each number of `b` is found in the page text of the pages `b` cites and of
  the pages `a` cites; a span runs from 12 tokens before the first to 12
  after the last, so every number of the sentence sits in ONE span per side;
  a sentence with no number anchors on three of its rarer words instead;
* the two spans match when every digit-bearing token of one equals the other's
  in order, and their letter tokens differ by at most 10%;
* each span occurs exactly once in its own exhibit, counted with the same
  matcher (a block a file prints twice is two events as often as one);
* a sentence stating an action (`merge_words.EVENTS`) matches only when both
  sentences state the same clock time ("Morphine 4 mg IV given." at 0800 and
  at 1200 is two doses).

A match says the two sentences were read off one block; it lifts the
clinical-values rule and opens the copy tier (`merge_falsify.restates_tier`,
`block=True`), never onto a survivor with extra content words.
"""

from __future__ import annotations

import re
from collections import Counter
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from difflib import SequenceMatcher

from ..medchron.update import values as V
from . import merge_falsify as mf, merge_words as W

TOK = re.compile(r"\d+(?:[./:]\d+)*|[a-z]+")
WIN = 12
#: how far (tokens) from the first anchor another anchor may sit in one block
REACH = 60
LETTERS = 0.9
TIME_TOK = re.compile(r"^\d{1,2}:\d{2}$|^\d{4}$")

Page = tuple[int, int]


@dataclass(frozen=True)
class Hit:
    """A matched block: where it sits on each side, and the clock time
    nearest it on each page ("" when the page states none)."""

    b_page: Page
    a_page: Page
    b_time: str
    a_time: str


def _digit(t: str) -> bool:
    return any(ch.isdigit() for ch in t)


class Texts:
    """Page tokens, read once per page."""

    def __init__(self, pages: Mapping[int, Sequence[str]]) -> None:
        self.pages = pages
        self._tok: dict[Page, list[str]] = {}

    def tokens(self, q: Page) -> list[str]:
        if q not in self._tok:
            texts = self.pages.get(q[0]) or []
            t = texts[q[1] - 1] if 0 < q[1] <= len(texts) else ""
            self._tok[q] = TOK.findall((t or "").lower())
        return self._tok[q]

    def exhibit(self, ex: int) -> list[Page]:
        return [(ex, i) for i in range(1, len(self.pages.get(ex) or []) + 1)]


def _spans(toks: list[str], anchors: list[str]) -> list[tuple[int, int]]:
    """Every span of `toks` holding all `anchors`, one per occurrence of the
    first anchor: the nearest occurrence of each other anchor within REACH."""
    out = []
    for i, t in enumerate(toks):
        if t != anchors[0]:
            continue
        idx = [i]
        for x in anchors[1:]:
            near = [j for j in range(max(0, i - REACH), min(len(toks), i + REACH + 1)) if toks[j] == x]
            if not near:
                break
            idx.append(min(near, key=lambda j: abs(j - i)))
        else:
            out.append((max(0, min(idx) - WIN), min(len(toks), max(idx) + WIN + 1)))
    return out


def match(s1: list[str], s2: list[str]) -> bool:
    if [t for t in s1 if _digit(t)] != [t for t in s2 if _digit(t)]:
        return False
    l1, l2 = [t for t in s1 if not _digit(t)], [t for t in s2 if not _digit(t)]
    return SequenceMatcher(None, l1, l2, autojunk=False).ratio() >= LETTERS


def _once(tx: Texts, ex: int, span: list[str], anchors: list[str]) -> bool:
    n = 0
    for q in tx.exhibit(ex):
        toks = tx.tokens(q)
        n += sum(1 for lo, hi in _spans(toks, anchors) if match(toks[lo:hi], span))
        if n > 1:
            return False
    return n == 1


def _anchors(b: str, pages: list[list[str]]) -> list[str]:
    toks = TOK.findall(mf.CITE.sub("", b).lower())
    nums = list(dict.fromkeys(t for t in toks if _digit(t)))
    if nums:
        return nums
    freq = Counter(t for p in pages for t in p)
    words = [t for t in dict.fromkeys(toks) if t not in mf.FUNCTION_WORDS and len(t) > 2 and freq[t]]
    return sorted(words, key=lambda w: (freq[w], w))[:3] if len(words) >= 3 else []


def _nearest_time(toks: list[str], lo: int, hi: int) -> str:
    best, dist = "", None
    for j, t in enumerate(toks):
        cued = ":" in t or (j and toks[j - 1] == "at") or (j + 1 < len(toks) and toks[j + 1] in ("h", "hr", "hrs"))
        if TIME_TOK.match(t) and cued:
            d = 0 if lo <= j < hi else min(abs(j - lo), abs(j - hi))
            if dist is None or d < dist:
                best, dist = t, d
    return best


def same_block(
    b: str, a: str, b_pages: frozenset[Page] | None, a_pages: frozenset[Page] | None, tx: Texts | None
) -> Hit | None:
    """The matched block `b` and `a` were read off, or None (see the module
    docstring). Fails toward None: no page text, no anchor, no match, a block
    printed twice in its exhibit, an action with no equal stated time."""
    if tx is None or not b_pages or not a_pages:
        return None
    if W.events(mf.WORD.findall(mf.norm_text(b))) or W.events(mf.WORD.findall(mf.norm_text(a))):
        tb = V.clock_times(b)
        if not tb or tb != V.clock_times(a):
            return None
    sides_b = sorted(b_pages)
    sides_a = sorted(a_pages)
    anchors = _anchors(b, [tx.tokens(q) for q in sides_b + sides_a])
    if not anchors:
        return None
    for qb in sides_b:
        tb_ = tx.tokens(qb)
        for lo, hi in _spans(tb_, anchors):
            sb = tb_[lo:hi]
            for qa in sides_a:
                ta_ = tx.tokens(qa)
                for lo2, hi2 in _spans(ta_, anchors):
                    sa = ta_[lo2:hi2]
                    if not match(sb, sa):
                        continue
                    if _once(tx, qb[0], sb, anchors) and _once(tx, qa[0], sa, anchors):
                        return Hit(qb, qa, _nearest_time(tb_, lo, hi), _nearest_time(ta_, lo2, hi2))
    return None
