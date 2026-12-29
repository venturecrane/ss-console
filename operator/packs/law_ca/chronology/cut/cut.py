"""Every visit of one client's pages cut out before anything is read for facts. $0, no model.

A copy of the old route's ``tasks.medchron.visits.cut``, its rules and thresholds unchanged.

The visit key is one date of service at one facility. Sections (``sections``) with the same date and the
same letterhead facility are one visit, whichever file prints them.

* A dated section whose page names no facility joins a visit of its date only when the reader named that
  visit's facility on its pages, or it sits next to one of that visit's sections in its own file, shares
  an encounter id with it, or shares at least JOIN_SHARE of its 8-word shingles; otherwise it is a visit
  of its own. It never joins on an empty name.
* Two visits of one date join when their facility keys are at most two edits apart or one names the
  other once department words are dropped, or on a shared encounter id or JOIN_SHARE of their shingles,
  never on name words alone ("Lakeside Urgent Care" and "Lakeside Imaging Associates" stay two).
* Inside each visit, repeat prints are set aside (``prints``).
* A "visit" every page of which is a bill or a non-clinical paper goes back to the residual
  (``nonvisits``); then a residual care page printing one visit's date joins it (``carry.dated_care``).

The partition invariant: every line of every page is in exactly one kept section, one set-aside section
with a named cover, or one residual page (``partition_problems``). A cut that breaks it raises
``PartitionError``.
"""

from __future__ import annotations

from collections import Counter
from dataclasses import dataclass, field
from typing import Any

from packs.law_ca.chronology.cut import signals as S, switches as SW
from packs.law_ca.chronology.cut.carry import copies, dated_care
from packs.law_ca.chronology.cut.nonvisits import demote
from packs.law_ca.chronology.cut.prints import Prints, choose
from packs.law_ca.chronology.cut.sections import FileCut, Page, Section, cut_file
from packs.law_ca.chronology.cut.window_copies import window_copies

JOIN_SHARE = 0.5
NO_FACILITY = ""


class PartitionError(ValueError):
    """A line of a page is in no place, or in more than one."""


@dataclass
class Visit:
    vid: str
    date: str
    facility: str
    #: Every section of the visit, before repeat prints are set aside.
    members: list[Section]
    prints: Prints = field(default_factory=Prints)
    #: The key's second half when two visits of one date could not join and share a facility name.
    alt: str = ""

    @property
    def key(self) -> tuple[str, str]:
        return (self.date, self.alt or self.facility)

    @property
    def sections(self) -> list[Section]:
        """The kept sections."""
        return self.prints.kept


@dataclass
class Cut:
    files: list[FileCut]
    #: (date, facility) -> visit, in date order.
    visits: dict[tuple[str, str], Visit]

    @property
    def residual(self) -> list[tuple[str, int]]:
        """(file, page) of every residual page."""
        return [(str(fc.file["id"]), p) for fc in self.files for p in sorted(fc.residual_pages)]


def _shingles(sections: list[Section]) -> set[str]:
    return set().union(*(S.shingles(S.clean(s.body())) for s in sections)) if sections else set()


def _share(a: set[str], b: set[str]) -> float:
    return len(a & b) / min(len(a), len(b)) if a and b else 0.0


def _ids(sections: list[Section]) -> frozenset[str]:
    return frozenset().union(*(S.encounter_ids(s.text) for s in sections)) if sections else frozenset()


def cut(
    files: list[tuple[dict[str, Any], list[Page]]],
    *,
    canon: Any = None,
    classes: Any = (),
    labels: Any = None,
    switches: SW.Switches = SW.ALL_ON,
) -> Cut:
    """The files, each ({"id", "name"}, its pages in order), cut into visits (the module)."""
    fcs = [cut_file(k, f, pages, classes, canon, labels) for k, (f, pages) in enumerate(files, 1)]
    copies(fcs)  # residual pages that copy a kept page join its visit (``carry``)
    if switches.window_copies:
        window_copies(fcs)  # residual pages that copy an earlier residual page are set aside
    visits = list(group([s for fc in fcs for s in fc.sections], fcs).values())
    # a dated bill, filing or fax cover is no visit (``nonvisits``)
    kept = demote(visits, fcs, classes, switches) if switches.nonvisit_demote else visits
    # a residual care page of one visit's date joins it (``carry``)
    joined = dated_care(kept, fcs, canon) if switches.dated_care_attach else False
    out = Cut(fcs, number(kept) if joined or len(kept) < len(visits) else {v.key: v for v in kept})
    check(out)
    return out


def group(secs: list[Section], fcs: list[FileCut]) -> dict[tuple[str, str], Visit]:
    """Sections grouped into visits, numbered and keyed in date order."""
    groups: dict[tuple[str, str], list[Section]] = {}
    label: dict[tuple[str, str], Counter[str]] = {}
    loose: list[Section] = []
    for s in secs:
        if not s.facility:
            loose.append(s)
            continue
        key = (str(s.date), S.facility_key(s.facility))
        groups.setdefault(key, []).append(s)
        label.setdefault(key, Counter())[s.facility] += s.chars()
    owner: dict[str, tuple[str, str]] = {s.sid: key for key, ss in groups.items() for s in ss}
    by_file = {fc.file_index: fc for fc in fcs}
    for s in loose:
        key = _join_loose(by_file[s.file_index], s, groups, owner)
        if key is None:
            key = (str(s.date), f"#{s.file_index}:{s.sid}")  # a visit of its own
            label.setdefault(key, Counter())[NO_FACILITY] += 1
        groups.setdefault(key, []).append(s)
        owner[s.sid] = key
    visits = []
    for keys in _join_same_date(groups):
        members = sorted((s for key in keys for s in groups[key]), key=lambda s: (s.file_index, s.start))
        names: Counter[str] = Counter()
        for key in keys:
            names.update(label.get(key) or {})
        named = [(n, c) for n, c in names.most_common() if n]
        visits.append(Visit("", min(keys)[0], named[0][0] if named else NO_FACILITY, members))
    return number(visits)


def number(visits: list[Visit]) -> dict[tuple[str, str], Visit]:
    """Visits numbered and keyed in date order, each one's prints chosen from its sections."""
    visits.sort(key=lambda v: (v.date, S.facility_key(v.facility), v.members[0].file_index, v.members[0].start))
    out: dict[tuple[str, str], Visit] = {}
    for n, v in enumerate(visits, 1):
        v.vid = f"v{n:03d}"
        v.prints = choose(v.members)
        v.alt = ""
        if v.key in out:  # two facility-less visits of one date could not join
            v.alt = f"{v.facility} ({v.vid})".strip()
        out[v.key] = v
    return out


def _join_loose(
    fc: FileCut, s: Section, groups: dict[tuple[str, str], list[Section]], owner: dict[str, tuple[str, str]]
) -> tuple[str, str] | None:
    """The visit of `s`'s date a facility-less section joins, or None: the one whose facility key is the
    facility the reader gave on its pages (printed or not), else a neighbour, a shared encounter id or
    JOIN_SHARE of shingles."""
    same = [key for key in groups if key[0] == s.date and not key[1].startswith("#")]
    if not same:
        return None
    named = {S.facility_key(lab.facility) for p in s.pages if (lab := fc.labels.get(p)) and lab.facility}
    hits = [key for key in same if key[1] in named]
    if len(named) == 1 and len(hits) == 1:
        return hits[0]
    k = fc.sections.index(s)
    for j in (k - 1, k + 1):
        if 0 <= j < len(fc.sections) and (key := owner.get(fc.sections[j].sid)) in same:
            return key
    ids, sh = S.encounter_ids(s.text), S.shingles(S.clean(s.body()))
    for key in same:
        if ids & _ids(groups[key]):
            return key
    best = max(same, key=lambda key: _share(sh, _shingles(groups[key])))
    return best if _share(sh, _shingles(groups[best])) >= JOIN_SHARE else None


def _join_same_date(groups: dict[tuple[str, str], list[Section]]) -> list[list[tuple[str, str]]]:
    """Visit keys joined: one date, and facility keys at most two edits apart (``signals.near``) or one a
    part of the other once department words are dropped (``signals.same_place``), a shared encounter id or
    JOIN_SHARE of shingles."""
    parent = {key: key for key in groups}

    def find(x: tuple[str, str]) -> tuple[str, str]:
        while parent[x] != x:
            x = parent[x]
        return x

    by_date: dict[str, list[tuple[str, str]]] = {}
    for key in sorted(groups):
        by_date.setdefault(key[0], []).append(key)
    for keys in by_date.values():
        if len(keys) < 2:
            continue
        sh = {key: _shingles(groups[key]) for key in keys}
        ids = {key: _ids(groups[key]) for key in keys}
        for a in range(len(keys)):
            for b in range(a + 1, len(keys)):
                x, y = keys[a], keys[b]
                named = not (x[1].startswith("#") or y[1].startswith("#"))
                near = named and (S.near(x[1], y[1]) or S.same_place(x[1], y[1]))
                if near or ids[x] & ids[y] or _share(sh[x], sh[y]) >= JOIN_SHARE:
                    parent[find(y)] = find(x)
    out: dict[tuple[str, str], list[tuple[str, str]]] = {}
    for key in groups:
        out.setdefault(find(key), []).append(key)
    return list(out.values())


def partition_problems(c: Cut) -> list[str]:
    """Each line of a page in no place or in more than one (empty: the invariant holds)."""
    out: list[str] = []
    for fc in c.files:
        seen: Counter[tuple[int, int]] = Counter((p, i) for p, i, _ in fc.residual)
        for v in c.visits.values():
            for s in v.prints.kept:
                if s.file_index == fc.file_index:
                    seen.update((p, i) for p, i, _ in s.lines)
            for a in v.prints.set_aside:
                if a.section.file_index == fc.file_index:
                    seen.update((p, i) for p, i, _ in a.section.lines)
        for ra in fc.aside:
            seen.update((p, i) for p, i, _ in ra.section.lines)
        for addr in fc.every:
            if seen[addr] != 1:
                out.append(f"{fc.name} p.{addr[0]} line {addr[1] + 1} is in {seen[addr]} places, not one")
        extra = set(seen) - set(fc.every)
        if extra:
            p, i = min(extra)
            out.append(f"{fc.name} p.{p} line {i + 1} is placed but is not a line of the file")
    return out


def date_problems(c: Cut) -> list[str]:
    """Each section of a visit (kept or set aside) keyed or headed by a date other than the visit's (empty:
    every visit holds one date)."""
    out: list[str] = []
    for v in c.visits.values():
        for s in [*v.prints.kept, *(a.section for a in v.prints.set_aside)]:
            other = sorted(({str(s.date)} | s.heads) - {v.date})
            if other:
                out.append(f"{v.vid} {v.date} holds {s.sid} ({s.name} p.{s.page}) headed {', '.join(other)}")
    return out


def check(c: Cut) -> None:
    """The partition and one-date invariants, or ``PartitionError`` naming the first break."""
    problems = partition_problems(c) + date_problems(c)
    if problems:
        raise PartitionError(f"{problems[0]} ({len(problems)} line(s) in all)")
