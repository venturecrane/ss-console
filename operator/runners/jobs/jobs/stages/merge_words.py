"""The collapse's word tables: what a sentence's words must agree on before
one is dropped for another (`merge_falsify.restates_tier`).

2026-12-02 (chron-visit-once-2). The first collapse compared negation as a
set of word forms, so "Denies LOC." and "Denied LOC." were two facts and a
reprint stated twice; it compared no hedge or time word beyond a short list,
so "Fracture of the wrist." could drop onto "Suspicious for fracture of the
wrist.". Here:

* negation is counted per CLASS (the deny family is one class; no, not,
  n't, never and without are one class);
* `canon` applies a closed table of single-meaning equivalences (bp and
  blood pressure; c/o and complains of; the deny family; the tense of an
  attribution verb). "pt" is NOT in it: patient, physical therapy and
  PT-INR all write "PT";
* `markers` are the hedge and time words a dropped sentence and its
  survivor must carry alike, in every tier;
* `EVENTS` are the action verbs whose sentence on two pages is two events
  unless the whole pages are copies;
* `WORD` reads the chart's slash abbreviations as one token each (w/o read
  as "w" and "o" let "with" drop onto "without"; 2026-12-02, second review):
  w/o is a negation, r/o a hedge, h/o and s/p time words.

The falsifier (`merge_lost`) keeps its OWN copy of these tables, written
separately, so an error here fails one side and is caught by the other.
"""

from __future__ import annotations

import re
from collections import Counter

ABBREV = ("w/out", "w/o", "r/o", "s/p", "c/o", "h/o", "f/u", "n/v")
WORD = re.compile(
    r"(?<![a-z0-9/])(?:" + "|".join(re.escape(a) for a in ABBREV) + r")(?![a-z0-9/])"
    r"|(?<![a-z0-9/])w/(?!o(?![a-z0-9]))|[a-z0-9]+"
)

DENY = frozenset("deny denies denied denying".split())
NO = frozenset("no not never without w/o w/out".split())
#: Negations outside the two classes, each its own class.
OTHER_NEG = frozenset("nor non none neither cannot unable".split())

#: (pattern over normalised text, canonical spelling). Only entries with one
#: meaning in a chronology; a doubtful entry keeps two sentences, never one.
EQUIV: tuple[tuple[re.Pattern[str], str], ...] = tuple(
    (re.compile(p), c)
    for p, c in (
        (r"\bblood pressure\b", "bp"),
        (r"\bc/o\b", "complains of"),
        (r"\b(?:deny|denied|denying)\b", "denies"),
        (r"\breported\b", "reports"),
        (r"\bstated\b", "states"),
        (r"\bnoted\b", "notes"),
        (r"\bdescribed\b", "describes"),
    )
)

#: Hedge and time words (and phrases): a survivor and the sentence dropped onto
#: it carry the same ones, in every tier (2026-12-02 bug review, item 5).
MARKER_WORDS = frozenset(
    "suspicious suggestive may might concerning presumed questionable r/o before after ago prior since until "
    "previously h/o s/p".split()
)
MARKER_PHRASES = (
    re.compile(r"\bcannot (?:be )?exclude"),
    re.compile(r"\bconsistent with\b"),
    re.compile(r"\bhistory of\b"),
)

#: Action verbs: a sentence stating one, read on two different pages, is two
#: events unless the pages are copies (2026-12-02 bug review, item 3).
EVENTS = frozenset(
    (
        "administered given ambulated performed applied transferred placed removed started stopped charted "
        "recorded taken infused injected inserted discharged admitted sutured splinted irrigated obtained drawn "
        "completed vomited repositioned restarted resumed held changed"
    ).split()
)


def canon(norm: str) -> tuple[str, bool]:
    """(normalised text with the equivalence table applied, whether any
    entry changed it)."""
    out = norm
    for pat, rep in EQUIV:
        out = pat.sub(rep, out)
    return out, out != norm


def negation_counts(norm: str) -> Counter[str]:
    c: Counter[str] = Counter()
    for w in WORD.findall(norm):
        if w in DENY:
            c["deny"] += 1
        elif w in NO:
            c["no"] += 1
        elif w in OTHER_NEG:
            c[w] += 1
    c["no"] += len(re.findall(r"n['’]t\b", norm))
    return +c


def markers(norm: str) -> frozenset[str]:
    found = {w for w in WORD.findall(norm) if w in MARKER_WORDS}
    return frozenset(found | {p.pattern for p in MARKER_PHRASES if p.search(norm)})


def events(toks: list[str] | tuple[str, ...]) -> bool:
    return any(w in EVENTS for w in toks)
