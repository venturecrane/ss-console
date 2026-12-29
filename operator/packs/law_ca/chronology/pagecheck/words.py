"""A visit's word ceiling, and an entry's words, for the page check's length flag. $0, no I/O.

Ported from the old route (``runners/tasks/tasks/medchron/visits/words.py``). The ceiling is a guard, never a
target: the lesser of the visit's kept pages times ``PER_PAGE`` and the cap for the visit's kind (``CAPS``:
``discharge`` when one kept section is a discharge summary, ``study`` or ``session`` when every one is,
else ``own``), never under ``FLOOR``; each number is a firm lever (``visit_words_per_page``,
``visit_words_cap``, ``visit_words_floor``). An entry over ``OVER`` times its ceiling is flagged ``length``:
its one repair is told to remove repeats and administrative text only. A residual entry has no visit, so
its ceiling is the same rule on the pages its citations name, at the ``own`` cap (``cited_ceiling``).
"""

from __future__ import annotations

import re
from typing import Any, Mapping

from packs.law_ca.chronology.facts.numbers import CITES

PER_PAGE = 60
FLOOR = 500
OWN, STUDY, SESSION, DISCHARGE = "own", "study", "session", "discharge"
CAPS = {OWN: 2600, DISCHARGE: 3200, STUDY: 1200, SESSION: 600}
OVER = 1.5
_CITE = CITES  # the one citation pattern (facts/numbers.py)
_WORD = re.compile(r"[A-Za-z0-9][\w'/.%:-]*")


def _levers(levers: Mapping[str, Any] | None) -> tuple[dict[str, int], int, int]:
    got = levers or {}
    caps = {**CAPS, **{str(k): int(n) for k, n in (got.get("visit_words_cap") or {}).items()}}
    per = int(got["visit_words_per_page"]) if got.get("visit_words_per_page") is not None else PER_PAGE
    floor = int(got["visit_words_floor"]) if got.get("visit_words_floor") is not None else FLOOR
    return caps, per, floor


def kind_of(kinds: set[str]) -> str:
    """The visit's kind from its kept sections' kinds."""
    if DISCHARGE in kinds:
        return DISCHARGE
    for k in (STUDY, SESSION):
        if kinds == {k}:
            return k
    return OWN


def ceiling(kept_pages: int, kinds: set[str], levers: Mapping[str, Any] | None = None) -> int:
    """A visit's ceiling from its kept pages and its kept sections' kinds."""
    caps, per, floor = _levers(levers)
    return max(floor, min(kept_pages * per, caps.get(kind_of(kinds), caps[OWN])))


def count(entry_text: str) -> int:
    """An entry's words below its date and provider lines, citations aside."""
    body = "\n".join((entry_text or "").splitlines()[2:])
    return len(_WORD.findall(_CITE.sub(" ", body)))


def cited_pages(entry_text: str) -> int:
    """The pages an entry's citations name, each (source, page) once."""
    seen: set[tuple[str, int]] = set()
    for m in _CITE.finditer(entry_text or ""):
        src, _, spec = m.group(0).rpartition("p.")
        for a, b in re.findall(r"(\d+)(?:\s*-\s*(\d+))?", spec if _ else ""):
            hi = int(b or a)
            seen |= {(src, p) for p in range(int(a), hi + 1)} if hi - int(a) <= 500 else set()
    return len(seen)


def cited_ceiling(entry_text: str, levers: Mapping[str, Any] | None = None) -> int:
    """A residual entry's ceiling: the visit rule on the pages it cites, at the ``own`` cap."""
    caps, per, floor = _levers(levers)
    return max(floor, min(cited_pages(entry_text) * per, caps[OWN]))


def over(words: int, limit: int | None) -> bool:
    return bool(limit) and words > OVER * int(limit or 0)


__all__ = ["CAPS", "FLOOR", "OVER", "PER_PAGE", "ceiling", "cited_ceiling", "count", "kind_of", "over"]
