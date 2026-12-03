"""`visit_once`, the last step of one visit before its checks: drop a composed
sentence that repeats another word for word. Code, no model call.

Measured 12-03 on the A&P redo (10 visits replayed from saved answers): 6 of 10
fell back "the words grew", and the growth was the same facts stated twice: a
merge that returned about one sentence per fact, repair sentences repeating
them, and union paragraphs put back whole beside composed sentences saying the
same thing; new detail was 98 words.

Two sentences repeat when, under the same heading, their words are the same
words in the same order, ignoring only "a", "an" and "the", case, punctuation
and how a date is spelled; a number is one word whole ("1/2", "1.2", "10:30").
Nothing looser: a second review on 12-03 showed that dropping "by", "to",
"from", "or", "was" or "that" merges different facts ("rear-ended by the other
driver" and "rear-ended the other driver"). A first, a bag-of-words rule was reviewed on 12-03 and dropped
"Fracture of the left wrist." into "Ruled out fracture of the left wrist.",
"Morphine 4 mg given." into "Ondansetron 4 mg and morphine 2 mg given.", and
"Right knee pain." into "Left knee pain and right shoulder pain." Then:

- between composed sentences, the later one is dropped and the first takes its
  pages and fact ids. A line with a value ("Pain 7/10.", "GCS 15.") stated in the
  same words on many pages of one visit is written once with every page cited:
  the A&P redo's largest visit carried 235 such repeats (CHRON-COLLAPSE3, 12-03);
- a composed sentence repeated by a sentence of a put-back paragraph, inside the
  part of that paragraph whose citation names every page the sentence cites, is
  dropped (the paragraph is the record's own words, cited on those pages).

`states_once` says whether a merged entry already says nothing twice in this
sense; a visit whose composed text came out longer keeps such an entry
(``visit_once_compose._accept``), since it is then the shorter text that states
each thing once.

It runs after repair and the reader, so every request the stage made is the
same and a resume reuses every saved answer.
"""

from __future__ import annotations

import re
from dataclasses import replace
from typing import TYPE_CHECKING

from . import visit_once_check as C

if TYPE_CHECKING:
    from .visit_once_compose import Sent

_SPLIT = re.compile(r"(?<=[.!?])\s+")
_TOKEN = re.compile(r"\d+(?:[./:,\-]\d+)*|[a-z]+")
_ARTICLES = frozenset({"a", "an", "the"})


def content(t: str) -> tuple[str, ...]:
    """The sentence's words in order, articles out (citations out, dates in one spelling)."""
    return tuple(w for w in _TOKEN.findall(C.prep(t).lower()) if w not in _ARTICLES)


def collapse(sents: list[Sent]) -> list[Sent]:
    """Each composed sentence repeating an earlier one under its heading, dropped
    into that one (which takes its pages and ids)."""
    out: list[Sent] = []
    for s in sents:
        key = content(s.text)
        for k, o in enumerate(out):
            if o.heading == s.heading and content(o.text) == key:
                out[k] = replace(o, pages=o.pages | s.pages, ids=o.ids + s.ids)
                break
        else:
            out.append(s)
    return out


def drop_said(sents: list[Sent], back: list[C.Para]) -> list[Sent]:
    """The composed sentences no put-back paragraph repeats under its heading."""
    said = [(p.heading, content(q), pages) for p in back for q, pages in _stretches(p.raw)]
    return [
        s
        for s in sents
        if not any(h == s.heading and key == content(s.text) and s.pages <= pages for h, key, pages in said)
    ]


def _stretches(raw: str) -> list[tuple[str, frozenset[C.Page]]]:
    """Each sentence of a paragraph with the pages of the citation that closes it."""
    out, start = [], 0
    for m in C._CITES.finditer(raw):
        pages = frozenset(C.cites_of(m.group(0)).pages)
        out += [(q, pages) for q in _SPLIT.split(raw[start : m.start()]) if content(q)]
        start = m.end()
    return out


def states_once(entry: C.Entry) -> bool:
    """No sentence of `entry` repeats another under the same heading."""
    seen: set[tuple[str, tuple[str, ...]]] = set()
    for p in entry.paras:
        for q, _ in _stretches(p.raw):
            k = (p.heading, content(q))
            if k in seen:
                return False
            seen.add(k)
    return True
