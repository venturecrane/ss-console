"""What the page check reads and records: a visit's entry, the visit's pages, and the result. $0, no I/O.

Ported from the old route (``runners/tasks/tasks/stages/visit_check.py``). An entry is its blocks: the date
line, the provider line, then its headings and paragraphs, every paragraph ending in its citation
(``(Exhibit N - p. M)`` or ``(FILE: name, p. M)``). A page is keyed (exhibit number, or file name when it has
none, page). ``RESIDUAL`` names the pages no visit kept, which a residual entry (an undated group's) cites.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

from packs.law_ca.chronology.facts.numbers import CITES, Key


# ---- the stage's inputs ($0) -----------------------------------------------------------
@dataclass
class Entry:
    blocks: list[str]
    file: str
    vid: str = ""
    #: A HISTORY visit's entry, written by code from its own lines (``layout``): never checked or repaired.
    code: bool = False

    @property
    def text(self) -> str:
        return "\n\n".join(self.blocks)

    def paras(self) -> list[int]:
        return [i for i, b in enumerate(self.blocks) if i and CITES.search(b)]

    @property
    def iso(self) -> str:
        m = re.match(r"(\d{2})/(\d{2})/(\d{4})", self.blocks[0] if self.blocks else "")
        return f"{m.group(3)}-{m.group(1)}-{m.group(2)}" if m else ""

    @property
    def provider(self) -> str:
        lines = self.blocks[0].splitlines() if self.blocks else []
        return lines[1].split("|")[0].strip() if len(lines) > 1 else ""


@dataclass
class VisitPages:
    vid: str
    date: str
    facility: str
    pages: dict[Key, str] = field(default_factory=dict)
    names: dict[Key, str] = field(default_factory=dict)  # page key -> its file name
    #: The visit's set-aside and addendum pages: a citation may name them; no text.
    also: set[Key] = field(default_factory=set)
    #: The word ceiling its packets stated (``words``); 0 when none was set.
    words: int = 0
    #: Pages no visit kept that print this visit's date (2026-12-05: the cut left some of a visit's own
    #: pages in the residual; its entry cites them truly). A citation of one counts as the visit's own.
    near: dict[Key, str] = field(default_factory=dict)
    #: Under RESIDUAL: each page and the pages one writer request (a packet) carried with it, what a
    #: residual entry's held value may widen to (``visit_check_rules.near``, 2026-12-07).
    reach: dict[Key, set[Key]] = field(default_factory=dict)


RESIDUAL = "residual"


# ---- one visit's check and repair ----------------------------------------------------------
@dataclass
class Result:
    problems: list[dict] = field(default_factory=list)
    missed: list[tuple[str, str]] = field(default_factory=list)
    widened: int = 0
    repaired: bool = False
    accepted: int = 0
    rejected: int = 0
    #: The entry's words, and the ceiling it is over (0: within it, or none set).
    words: int = 0
    long: int = 0
    dropped: int = 0
    #: Paragraphs with a held flag the repair removed: no page of the visit states them.
    removed: int = 0
    #: The repair request was too large for the model and never sent: the entry stands as code checked it.
    unsent: bool = False


__all__ = ["RESIDUAL", "Entry", "Result", "VisitPages"]
