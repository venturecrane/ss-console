"""Whose a printed party line is, by the matter record (2026-12-03).

A RESPONDING (or PROPOUNDING) line is read against the record's parties, never
split by name grammar first: each known party, our clients and the other
side's, is found in the line with a tolerant match (a middle initial, an
initial for a given name, surname first, a generational or corporate suffix),
and what is left must be words that name no party (``party_words.LINE_FILLER``,
``party_words.LINE_DESCRIBES``: a role word, "a minor", a guardian ad litem).

* only our clients found: ``OURS``;
* a client and an other-side party: ``JOINT`` (one response cannot answer for both);
* only other-side parties: ``THEIRS`` (positive evidence nothing here is ours);
* any word no record party covers, or no party found: ``UNKNOWN`` (SMD checks it).

An initial stands for a given name (never a surname) only when the record's
other side is known; without it, "J. DOE" is no evidence of which Doe. A match
inside a longer match of another record party is that party's words.

The finder (``served_parties``) and ``served.json``'s own check (``served._ours``)
both decide by ``line_sides``, so the two never disagree. A line broken over
two lines is joined before it reaches here (``served_page._value``).
"""

from __future__ import annotations

import re
from collections.abc import Iterable

from records_contract.party_words import LINE_DESCRIBES, LINE_FILLER, _words_all

OURS, JOINT, THEIRS, UNKNOWN = "ours", "joint", "theirs", "unknown"
#: A line ending on "and" or "&": the party after it was not printed where code reads (``UNKNOWN``).
_DANGLING = re.compile(r"(?i)(?:\band|&)\s*$")


def _bare(text: str) -> str:
    for rx in LINE_DESCRIBES:
        text = rx.sub(" ", text)
    return text


def _name_words(name: str) -> tuple[list[str], int]:
    """The record name's words, and which one is its surname (the first word of
    "Doe, John", else the last): a surname is never matched by an initial."""
    bare = _bare(name)
    words = [w for w in _words_all(bare) if w not in LINE_FILLER]
    return words, 0 if re.match(r"\s*[\w'-]+\s*,", bare) else len(words) - 1


def _run(want: list[str], toks: list[str], i: int, initials: frozenset[int]) -> list[int] | None:
    """The token indices from ``i`` that print ``want``: each word as itself, or
    by its initial where ``initials`` allows it; a one-letter word of the
    record's may be absent, and a one-letter token of the line's (a middle
    initial) may sit inside or follow. At least one whole word, so initials
    alone never name a party."""
    used: list[int] = []
    j, k = i, 0
    while k < len(want):
        t = toks[j] if j < len(toks) else ""
        if t and (t == want[k] or (len(t) == 1 and k in initials and t == want[k][0])):
            used.append(j)
            j, k = j + 1, k + 1
        elif len(want[k]) == 1:
            k += 1
        elif used and len(t) == 1:
            used.append(j)
            j += 1
        else:
            return None
    while used and j < len(toks) and len(toks[j]) == 1:  # a trailing initial ("EXAMPLE, GAMMA Q.")
        used.append(j)
        j += 1
    return used if any(len(toks[x]) > 1 for x in used) else None


def _spans(name: str, toks: list[str], initials: bool) -> list[frozenset[int]]:
    """Every place the line prints ``name``, in its order or surname first; an
    initial for a given name only when ``initials``."""
    words, surname = _name_words(name)
    n = len(words)
    out: list[frozenset[int]] = []
    for want, sur in ((words, surname), (words[::-1], n - 1 - surname))[: 2 if n > 1 else n]:
        ok = frozenset(k for k in range(n) if k != sur) if initials else frozenset()
        out += [frozenset(r) for i in range(len(toks)) if (r := _run(want, toks, i, ok))]
    return out


def _found(printed: str, clients: Iterable[str], others: Iterable[str], initials: bool) -> tuple[set[str], bool]:
    """(the sides whose parties the line prints, whether every word is covered).
    A match inside a longer match ("ACME" inside "ACME HOLDINGS CORP.", "JOHN
    DOE" inside "JOHN DOE TRUCKING") is the longer party's: only it counts."""
    toks = [t for t in _words_all(_bare(printed)) if t not in LINE_FILLER]
    hits = [(side, span) for side, names in ((OURS, clients), (THEIRS, others)) for name in names
            for span in _spans(name, toks, initials)]  # fmt: skip
    kept = [(side, span) for side, span in hits if not any(span < longer for _s, longer in hits)]
    covered: set[int] = set().union(*(span for _s, span in kept))
    return {side for side, _span in kept}, len(covered) == len(toks)


def line_sides(printed: str, clients: Iterable[str], others: Iterable[str] = ()) -> str:
    """``OURS``, ``JOINT``, ``THEIRS`` or ``UNKNOWN`` for one printed party line."""
    others = [o for o in others if o.strip()]
    found, whole = _found(printed, clients, others, bool(others))
    if not found or not whole or _DANGLING.search(printed):
        return UNKNOWN
    return found.pop() if len(found) == 1 else JOINT


def names_client(printed: str, clients: Iterable[str]) -> bool:
    """The line prints one of our clients, whatever else it prints: a set our
    client (or a near name of it, "<client> TRUST") may have written is never
    taken as served on us by code."""
    return OURS in _found(printed, clients, (), True)[0]
