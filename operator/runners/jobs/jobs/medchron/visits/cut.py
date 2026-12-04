"""Every visit of a unit cut out of its pages before anything is written. $0, no model.

The visit key is the firm grain (``prompts/entry-grain-standard.md``): one
date of service at one facility. Sections (``sections``) with the same date
and the same letterhead facility are one visit, whichever file prints them.

* A dated section whose page names no facility joins a visit of its date only
  when it sits next to one of that visit's sections in its own file, shares an
  encounter id with it, or shares at least JOIN_SHARE of its 8-word shingles;
  otherwise it is a visit of its own.
* Two visits of one date at differently named facilities are joined only on a
  shared encounter id or JOIN_SHARE of their shingles, never on names alone
  ("Lakeside Urgent Care" and "Lakeside Imaging Associates" stay two).
* Inside each visit, repeat prints are set aside (``prints``).
* A "visit" every page of which is a bill, an EOB or a non-clinical paper (a
  court filing, a fax cover) goes back to the residual (``nonvisits``); then a
  residual care page printing one visit's date joins it (``carry.dated_care``).
* A page with no opening line is decided by its label (``labels``, a reader's
  per-page date, facility and document start, accepted by code): see
  ``sections.cut_file``. Pages no line and no accepted label date keys are
  residual, in runs (``FileCut.undated``).

The partition invariant: every line of every file is in exactly one kept
section, one set-aside section with a named cover, or one residual page
(``partition_problems``). A cut that breaks it raises ``PartitionError``;
``stages/visit_cut`` refuses at $0.

``cut`` takes either the unit's file rows (``units/<unit>.json``, composed
ones, with the firm config) or {file name: text} with the firm's
``providers.aliases`` as {canonical facility: [spellings]}.
"""

from __future__ import annotations

import re
from collections import Counter
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from .signals import same_place, shingles
from . import labels as L, signals as S, switches as SW
from .carry import copies, dated_care
from .nonvisits import demote
from .window_copies import window_copies
from .prints import Addendum, Aside, Prints, choose
from .sections import FileCut, Section, cut_file

JOIN_SHARE = 0.5
NO_FACILITY = ""


class PartitionError(ValueError):
    """A line of a file is in no place, or in more than one."""


@dataclass
class Visit:
    vid: str
    date: str
    facility: str
    #: Every section of the visit, before repeat prints are set aside.
    members: list[Section]
    prints: Prints = field(default_factory=Prints)
    #: The key's second half when two visits of one date code could not join share a facility name.
    alt: str = ""

    @property
    def key(self) -> tuple[str, str]:
        return (self.date, self.alt or self.facility)

    @property
    def label(self) -> str:
        return self.facility

    @property
    def sections(self) -> list[Section]:
        """The kept sections."""
        return self.prints.kept

    @property
    def set_aside(self) -> list[Aside]:
        return self.prints.set_aside

    @property
    def addenda(self) -> list[Addendum]:
        return self.prints.addenda


@dataclass
class Cut:
    files: list[FileCut]
    #: (date, facility) -> visit, in date order.
    visits: dict[tuple[str, str], Visit]
    canon: Any = None
    #: The shortening rules' off-switches this cut was made with (``switches``).
    switches: SW.Switches = SW.ALL_ON

    @property
    def residual(self) -> list[tuple[str, int]]:
        """(file id, page) of every residual page, read by today's windows."""
        return [(str(fc.file["id"]), p) for fc in self.files for p in sorted(fc.residual_pages)]

    def undated_sections(self) -> int:
        """Runs of residual pages that hold words: no line and no accepted label date keys them."""
        return sum(len(fc.undated) for fc in self.files)


class AliasCanon:
    """The firm's facility names, {canonical: [spellings]}, as ``stages/group.Canon`` reads a letterhead."""

    def __init__(self, aliases: dict[str, list[str]]) -> None:
        self.rx = [
            (canon, re.compile(r"(?i)\b" + r"\s+".join(map(re.escape, sp.split())) + r"\b"))
            for canon, spellings in aliases.items()
            for sp in [canon, *spellings]
        ]

    def brand(self, line: str) -> str | None:
        return next((canon for canon, rx in self.rx if rx.search(line or "")), None)

    def __call__(self, name: str) -> str:
        return self.brand(name) or name


def _shingles(sections: list[Section]) -> set[str]:
    return set().union(*(shingles(S.clean(s.body())) for s in sections)) if sections else set()


def _share(a: set[str], b: set[str]) -> float:
    return len(a & b) / min(len(a), len(b)) if a and b else 0.0


def _ids(sections: list[Section]) -> frozenset[str]:
    return frozenset().union(*(S.encounter_ids(s.text) for s in sections)) if sections else frozenset()


def _canon(cfg: Any, firm_aliases: dict[str, list[str]] | None) -> Any:
    if firm_aliases:
        return AliasCanon(firm_aliases)
    if cfg is None:
        return None
    from ...stages.group import Canon

    return Canon(cfg)


def sections(file_text: str, file_id: str, firm_aliases: dict[str, list[str]] | None = None) -> list[Section]:
    """One file's dated sections in file order."""
    f = {"id": file_id, "name": file_id, "ext": ""}
    return cut_file(1, f, file_text, None, _canon(None, firm_aliases)).sections


def cut(
    files: list[dict[str, Any]] | dict[str, str],
    cfg: Any = None,
    read: Callable[[dict[str, Any]], str] | None = None,
    *,
    firm_aliases: dict[str, list[str]] | None = None,
    labels: L.LabelsFor | None = None,
    switches: SW.Switches | None = None,
) -> Cut:
    """The unit's files cut into visits (`switches`: the firm's, ``chronology.visits_off``, when None)."""
    if isinstance(files, dict):
        texts = files
        rows = [{"id": name, "name": name, "ext": ""} for name in texts]
        read = lambda f: texts[f["id"]]  # noqa: E731 - a one-line reader passed straight to the cut, clearer inline than a def
    else:
        rows = files
    canon = _canon(cfg, firm_aliases)
    reader = read or (lambda f: Path(f["text_path"]).read_text(encoding="utf-8", errors="replace"))
    fcs = [cut_file(k, f, reader(f), cfg, canon, labels) for k, f in enumerate(rows, 1)]
    sw = switches if switches is not None else SW.from_cfg(cfg)
    copies(fcs)  # residual pages that copy a kept page join its visit (``carry``)
    if sw.window_copies:
        window_copies(fcs)  # residual pages that copy an earlier residual page are set aside
    visits = list(group([s for fc in fcs for s in fc.sections], fcs).values())
    # a dated bill, filing or fax cover is no visit (``nonvisits``)
    kept = demote(visits, fcs, cfg, sw) if sw.nonvisit_demote else visits
    # a residual care page of one visit's date joins it (``carry``)
    joined = dated_care(kept, fcs, canon) if sw.dated_care_attach else False
    out = Cut(fcs, number(kept) if joined or len(kept) < len(visits) else {v.key: v for v in kept}, canon, sw)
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
        if v.key in out:  # two facility-less visits of one date code could not join
            v.alt = f"{v.facility} ({v.vid})".strip()
        out[v.key] = v
    return out


def _join_loose(
    fc: FileCut, s: Section, groups: dict[tuple[str, str], list[Section]], owner: dict[str, tuple[str, str]]
) -> tuple[str, str] | None:
    """The visit of `s`'s date a facility-less section joins, or None: the one
    whose facility key is the facility the reader gave on its pages (printed or
    not), else a neighbour, a shared encounter id or JOIN_SHARE of shingles."""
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
    ids, sh = S.encounter_ids(s.text), shingles(S.clean(s.body()))
    for key in same:
        if ids & _ids(groups[key]):
            return key
    best = max(same, key=lambda key: _share(sh, _shingles(groups[key])))
    return best if _share(sh, _shingles(groups[best])) >= JOIN_SHARE else None


def _join_same_date(groups: dict[tuple[str, str], list[Section]]) -> list[list[tuple[str, str]]]:
    """Visit keys joined: one date, and facility keys at most two edits apart
    (``signals.near``, an OCR "Northgaet") or one a part of the other once
    department words are dropped (``same_place``), a shared encounter id or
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
                near = named and (S.near(x[1], y[1]) or same_place(x[1], y[1]))
                if near or ids[x] & ids[y] or _share(sh[x], sh[y]) >= JOIN_SHARE:
                    parent[find(y)] = find(x)
    out: dict[tuple[str, str], list[tuple[str, str]]] = {}
    for key in groups:
        out.setdefault(find(key), []).append(key)
    return list(out.values())


def recut(c: Cut, not_this_visit: Any = (), residual_entries: Any = ()) -> Cut:
    """The one re-cut pass (``recut.recut``): a writer's NOT-THIS-VISIT row moves a
    whole section only where code finds a heading date of another visit on it;
    same-date visits join on a shared encounter id or JOIN_SHARE of their
    shingles, never on facility name words alone; a residual entry landing on a
    visit's date and facility brings its undated pages into that visit."""
    from .recut import recut as _recut  # recut imports this module

    return _recut(c, not_this_visit, residual_entries)


def partition_problems(files: Any, c: Cut) -> list[str]:
    """Each line of a file in no place or in more than one (empty: the invariant holds).
    `files` is unused beyond naming: the cut carries every file's line addresses."""
    del files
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
    """Each section of a visit (kept or set aside) keyed or headed by a date other
    than the visit's (empty: every visit holds one date). A section keys by its
    own date line, so a visit never holds two dates (plan, "Sections")."""
    out: list[str] = []
    for v in c.visits.values():
        for s in [*v.prints.kept, *(a.section for a in v.prints.set_aside)]:
            other = sorted(({str(s.date)} | s.heads) - {v.date})
            if other:
                out.append(f"{v.vid} {v.date} holds {s.sid} ({s.name} p.{s.page}) headed {', '.join(other)}")
    return out


def check(c: Cut) -> None:
    """The partition and one-date invariants, or ``PartitionError`` naming the first break."""
    problems = partition_problems(None, c) + date_problems(c)
    if problems:
        raise PartitionError(f"{problems[0]} ({len(problems)} line(s) in all)")
