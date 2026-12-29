"""Repeat prints inside one visit: which sections are set aside, section against section. $0.

A copy of the old route's ``tasks.medchron.visits.prints``, its rules and thresholds unchanged.

A section B is set aside only when the kept sections of the SAME visit hold everything it says
(``contained.holds``). The kept print is the one with the most text, ties by file order, and the sections
are tried in that order. A set-aside only saves reading, so when in doubt a section is kept whole.

An addendum: one print B shares at least ADDENDUM_SHARE of its 8-word shingles with a kept print A,
prints every line A prints, and prints lines A does not, every one of them on a page that otherwise
repeats A (a report reprinted with an "ADDENDUM" line). A is kept, B is set aside with A as its cover, and
B's new lines are kept, each with the one line before it as context, cited to B. When B is the longer
print the same holds: the report is stated once from A, the addendum from B. Lines on pages of their own
are no addendum: that print is kept whole.

A copy (a residual page ``carry.copies`` matched to a kept page of the visit) is tried last, against the
kept print it shares the most with: when the visit holds everything it says, or it shares ADDENDUM_SHARE
of its shingles with that print, it is set aside with that print as its cover, and the lines it prints
that the cover does not are kept as an addendum. Otherwise it is kept whole.

Each comparison drops the furniture of every file of the visit and what ``signals.clean`` drops, on both
sides alike.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

from packs.law_ca.chronology.cut import contained, signals as S
from packs.law_ca.chronology.cut.carry import COPY
from packs.law_ca.chronology.cut.sections import Lines, Section

ADDENDUM_SHARE = 0.8


@dataclass
class Aside:
    """A section set aside, and the kept section that covers it."""

    section: Section
    cover: Section

    @property
    def lines(self) -> Lines:
        return self.section.lines


@dataclass
class Addendum:
    """The lines one print adds to a kept print (with one line of context each)."""

    section: Section  # those lines, as a section of the print that carries them
    #: (file id, page) of the kept page they amend.
    amends: tuple[str, int]


@dataclass
class Prints:
    kept: list[Section] = field(default_factory=list)
    set_aside: list[Aside] = field(default_factory=list)
    addenda: list[Addendum] = field(default_factory=list)


class _Words:
    """Each section's words for comparing prints, without the furniture of every file of the visit."""

    def __init__(self, sections: list[Section]) -> None:
        self.furn = frozenset().union(*(s.furniture for s in sections)) if sections else frozenset()
        self._text: dict[int, str] = {}
        self._sh: dict[int, set[str]] = {}

    def text(self, s: Section) -> str:
        if id(s) not in self._text:
            self._text[id(s)] = S.clean(s.body(self.furn))
        return self._text[id(s)]

    def shingles(self, s: Section) -> set[str]:
        if id(s) not in self._sh:
            self._sh[id(s)] = S.shingles(self.text(s))
        return self._sh[id(s)]

    def facts(self, s: Section) -> contained.Facts:
        return contained.facts(s.file_index, self.text(s))

    def norms(self, s: Section) -> set[str]:
        return {n for ln in self.text(s).split("\n") if (n := _norm(ln))}


def _norm(line: str) -> str:
    return " ".join(re.findall(r"[a-z]+|\d+", line.lower()))


def _cover(s: Section, kept: list[Section], w: _Words) -> Section:
    mine = w.shingles(s)
    return max(kept, key=lambda k: (len(mine & w.shingles(k)), -kept.index(k)))


def _added(b: Section, a: Section, w: _Words) -> list[int] | None:
    """Indices of B's lines that add to A, when B is A plus an addendum; else None."""
    mine = w.shingles(b)
    if not mine or len(mine & w.shingles(a)) / len(mine) < ADDENDUM_SHARE:
        return None
    have, clean = w.norms(a), w.norms(b)
    if not have <= clean:
        return None  # B changes lines of A, not only adds to it: a different print, kept whole
    new = [k for k, (_, _, t) in enumerate(b.lines) if (n := _norm(t)) and n in clean and n not in have]
    if not new:
        return None
    pages_new = {b.lines[k][0] for k in new}
    shared = {p for p, _, t in b.lines if (n := _norm(t)) and n in clean and n in have}
    if not pages_new <= shared:
        return None  # lines on pages of their own: more of the note, not an addendum
    return new


def _copy_added(b: Section, a: Section, kept: list[Section], w: _Words) -> list[int] | None:
    """Indices of copy B's lines that cover A does not print ([] when the visit holds B), or None when B is
    no copy of A (it is kept whole)."""
    if contained.holds(w.facts(b), [w.facts(k) for k in kept]):
        return []
    mine = w.shingles(b)
    if not mine or len(mine & w.shingles(a)) / len(mine) < ADDENDUM_SHARE:
        return None
    have, clean = w.norms(a), w.norms(b)
    return [k for k, (_, _, t) in enumerate(b.lines) if (n := _norm(t)) and n in clean and n not in have]


def _addendum(b: Section, a: Section, new: list[int]) -> Addendum:
    keep = sorted({j for k in new for j in (k - 1, k) if j >= 0})
    part = Section(b.file_index, b.file, b.date, b.kind, b.facility, [b.lines[k] for k in keep], set(b.dates))
    part.sid, part.furniture, part.heads = b.sid + "a", b.furniture, set(b.heads)
    page = a.pages[-1]
    ctx = _norm(b.lines[keep[0]][2])
    for p, _, t in a.lines:
        if _norm(t) == ctx:
            page = p
    return Addendum(part, (a.file_id, page))


def _held(s: Section, out: Prints, w: _Words) -> None:
    """`s`, which the kept prints hold, set aside; or kept in place of its cover when the cover is `s` plus
    an addendum."""
    cover = _cover(s, out.kept, w)
    new = _added(cover, s, w)
    if new is None or any(a.section is cover for a in out.set_aside):
        out.set_aside.append(Aside(s, cover))
        return
    # The kept print is this one plus an addendum: keep this one, the addendum from the other.
    out.kept[out.kept.index(cover)] = s
    for a in out.set_aside:
        if a.cover is cover:
            a.cover = s
    for ad in out.addenda:
        if ad.amends[0] == cover.file_id and ad.amends[1] in cover.pages:
            ad.amends = (s.file_id, s.pages[-1])
    out.set_aside.append(Aside(cover, s))
    out.addenda.append(_addendum(cover, s, new))


def choose(sections: list[Section]) -> Prints:
    """Every section of one visit: kept, set aside with its cover, or set aside with an addendum."""
    w = _Words(sections)
    order = sorted(sections, key=lambda s: (s.kind == COPY, -len(w.text(s)), s.file_index, s.start))
    out = Prints()
    for s in order:
        if not out.kept:
            out.kept.append(s)
            continue
        if s.kind == COPY and (new := _copy_added(s, cover := _cover(s, out.kept, w), out.kept, w)) is not None:
            out.set_aside.append(Aside(s, cover))
            if new:
                out.addenda.append(_addendum(s, cover, new))
            continue
        if contained.holds(w.facts(s), [w.facts(k) for k in out.kept]):
            _held(s, out, w)
            continue
        best = _cover(s, out.kept, w)
        new = _added(s, best, w)
        if new is None:
            out.kept.append(s)
            continue
        out.set_aside.append(Aside(s, best))
        out.addenda.append(_addendum(s, best, new))
    out.kept.sort(key=lambda s: (s.file_index, s.start))
    return out
