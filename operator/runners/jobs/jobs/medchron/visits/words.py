"""Each visit's word ceiling: a guard on how long its one entry may run. $0.

WHY (2026-12-04). The real writer's entries ran two to three times the length
of the firm's own hand-written entry for the same visit: a fact stated in
several paragraphs, administrative text written out, page-break copies
restated. Code sets a ceiling per visit, the packet header states it
(``packets.header``), the writer is told to keep within it
(``prompts/map-visit-system.md``), and ``visit_check`` measures the entry:
one over OVER times its ceiling goes to the one repair request, told to
remove repeats and administrative text only; still over after it is kept and
counted, never held.

THE CEILING IS A GUARD, NOT A TARGET (2026-12-04). Measured on five real
visits: no ceiling kept every medical fact and ran 1.5 to 3 times too long
(repeats and administrative text); a ceiling of 22 words a kept page, floor
120, came out short enough and DROPPED 63 medical facts the firm's own
chronology states (exam by system, review-of-systems positives, history,
plan, care given), the small visits squeezed hardest. So the writer keeps
every medical finding once and stops when they are stated; the ceiling is a
maximum, sized well above what the findings need, and a shortening that
would lose a number, negation, drug or finding word is refused
(``stages/visit_check.keeps``).

The ceiling is the lesser of (kept pages x ``levers.visit_words_per_page``)
and the cap for the visit's kind (``levers.visit_words_cap``, by the kind of
its kept sections: ``discharge`` when one is a discharge summary, ``study``
or ``session`` when every one is, else ``own``), never under
``levers.visit_words_floor``. Every number is a lever; the defaults are below.

A WINDOW'S ENTRY (2026-12-04). An entry written from a residual window (pages
no visit holds) has no visit to size it by, so its ceiling is the same rule on
the pages its citations name, at the ``own`` cap (``cited_ceiling``).
"""

from __future__ import annotations

import re
from typing import TYPE_CHECKING, Any

from . import signals as S

if TYPE_CHECKING:
    from .cut import Cut, Visit

PER_PAGE = 60
FLOOR = 500
CAPS = {S.PRIMARY_KIND: 2600, S.DISCHARGE_KIND: 3200, S.SECONDARY_KIND: 1200, S.SESSION_KIND: 600}
#: An entry over OVER x its ceiling is asked to remove repeats and
#: administrative text (``visit_check``); never to drop a finding.
OVER = 1.5
#: The record key: {visit id: ceiling} in ``visits.json``.
KEY = "words"
_CITE = re.compile(r"\((?:Exhibit \d+[^()]*|FILE:[^()]*)\)")
_WORD = re.compile(r"[A-Za-z0-9][\w'/.%:-]*")


def _lever(cfg: Any, name: str, default: Any) -> Any:
    got = cfg.get("levers", name) if cfg is not None else None
    return default if got is None else got


def kind_of(v: Visit) -> str:
    kinds = {s.kind for s in v.prints.kept}
    if S.DISCHARGE_KIND in kinds:
        return S.DISCHARGE_KIND
    for k in (S.SECONDARY_KIND, S.SESSION_KIND):
        if kinds == {k}:
            return k
    return S.PRIMARY_KIND


def kept_pages(v: Visit) -> int:
    return len({(s.file_id, p) for s in v.prints.kept for p in s.pages})


def ceiling(v: Visit, cfg: Any = None) -> int:
    caps = {**CAPS, **{str(k): int(n) for k, n in (_lever(cfg, "visit_words_cap", {}) or {}).items()}}
    per = int(_lever(cfg, "visit_words_per_page", PER_PAGE))
    floor = int(_lever(cfg, "visit_words_floor", FLOOR))
    return max(floor, min(kept_pages(v) * per, caps.get(kind_of(v), caps[S.PRIMARY_KIND])))


def ceilings(c: Cut, cfg: Any = None) -> dict[str, int]:
    """{visit id: ceiling} for every visit of the cut."""
    return {v.vid: ceiling(v, cfg) for v in c.visits.values()}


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


def cited_ceiling(entry_text: str, cfg: Any = None) -> int:
    """A window entry's ceiling: the visit rule on the pages it cites, at the ``own`` cap."""
    caps = {**CAPS, **{str(k): int(n) for k, n in (_lever(cfg, "visit_words_cap", {}) or {}).items()}}
    per = int(_lever(cfg, "visit_words_per_page", PER_PAGE))
    floor = int(_lever(cfg, "visit_words_floor", FLOOR))
    return max(floor, min(cited_pages(entry_text) * per, caps[S.PRIMARY_KIND]))


def over(words: int, limit: int | None) -> bool:
    return bool(limit) and words > OVER * int(limit or 0)
