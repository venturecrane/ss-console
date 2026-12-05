"""Each visit's word ceiling: how long its one entry may be. $0.

WHY (2026-12-04). The real writer's entries ran two to three times the length
of the firm's own hand-written entry for the same visit: a fact stated in
several paragraphs, administrative text written out, page-break copies
restated. Code sets a ceiling per visit, the packet header states it
(``packets.header``), the writer is told to keep within it
(``prompts/map-visit-system.md``), and ``visit_check`` measures the entry:
one over OVER times its ceiling goes to the one repair request, told to
shorten; still over after it is kept and counted, never held.

The ceiling is the lesser of (kept pages x ``levers.visit_words_per_page``)
and the cap for the visit's kind (``levers.visit_words_cap``, by the kind of
its kept sections: ``discharge`` when one is a discharge summary, ``study``
or ``session`` when every one is, else ``own``), never under
``levers.visit_words_floor``. Every number is a lever; the defaults are below.
"""

from __future__ import annotations

import re
from typing import TYPE_CHECKING, Any

from . import signals as S

if TYPE_CHECKING:
    from .cut import Cut, Visit

PER_PAGE = 22
FLOOR = 120
CAPS = {S.PRIMARY_KIND: 1800, S.DISCHARGE_KIND: 2400, S.SECONDARY_KIND: 1000, S.SESSION_KIND: 500}
#: An entry over OVER x its ceiling is asked to shorten (``visit_check``).
OVER = 1.25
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


def over(words: int, limit: int | None) -> bool:
    return bool(limit) and words > OVER * int(limit or 0)
