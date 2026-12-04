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
* A file's pages ahead of its first dated heading are one undated section.
  With an index request (``index``: section -> ISO date or None, called once
  per undated section) its date is accepted only when a heading or service
  line of the section prints it; otherwise its pages stay residual.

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

from .signals import shingles
from . import signals as S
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

    @property
    def residual(self) -> list[tuple[str, int]]:
        """(file id, page) of every residual page, read by today's windows."""
        return [(str(fc.file["id"]), p) for fc in self.files for p in sorted(fc.residual_pages)]

    def undated_sections(self) -> int:
        """Sections no date keys (one per file at most): what an index request would date."""
        return sum(1 for fc in self.files if fc.undated is not None)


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


def _printed(sec: Section, date: str) -> bool:
    """`date` is printed on a heading or service line of `sec` (never a signature or a sentence)."""
    lines = [t for _, _, t in sec.lines]
    for i, t in enumerate(lines):
        before = next((b for b in reversed(lines[:i]) if b.strip()), "")
        op = S.opening(t, before, top=True)
        if op is not None and op.date == date:
            return True
        st = t.strip()
        if (
            date in S.dates_in(t)
            and len(st) <= 80
            and not st.endswith((".", ",", ";"))
            and not S.NEVER.search(t)
            and not S.BANNER.search(t)
        ):
            return True
    return False


def cut(
    files: list[dict[str, Any]] | dict[str, str],
    cfg: Any = None,
    read: Callable[[dict[str, Any]], str] | None = None,
    *,
    firm_aliases: dict[str, list[str]] | None = None,
    index: Callable[[Section], str | None] | None = None,
) -> Cut:
    """The unit's files cut into visits."""
    if isinstance(files, dict):
        texts = files
        rows = [{"id": name, "name": name, "ext": ""} for name in texts]
        read = lambda f: texts[f["id"]]  # noqa: E731
    else:
        rows = files
    canon = _canon(cfg, firm_aliases)
    reader = read or (lambda f: Path(f["text_path"]).read_text(encoding="utf-8", errors="replace"))
    fcs = [cut_file(k, f, reader(f), cfg, canon) for k, f in enumerate(rows, 1)]
    if index is not None:
        for fc in fcs:
            if fc.undated is not None:
                got = index(fc.undated)
                if got and _printed(fc.undated, got):
                    fc.promote(fc.undated, got)
    out = Cut(fcs, group([s for fc in fcs for s in fc.sections], fcs), canon)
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
    visits.sort(key=lambda v: (v.date, S.facility_key(v.facility), v.members[0].file_index, v.members[0].start))
    out: dict[tuple[str, str], Visit] = {}
    for n, v in enumerate(visits, 1):
        v.vid = f"v{n:03d}"
        v.prints = choose(v.members)
        if v.key in out:  # two facility-less visits of one date code could not join
            v.alt = f"{v.facility} ({v.vid})".strip()
        out[v.key] = v
    return out


def _join_loose(
    fc: FileCut, s: Section, groups: dict[tuple[str, str], list[Section]], owner: dict[str, tuple[str, str]]
) -> tuple[str, str] | None:
    """The visit of `s`'s date a facility-less section joins, or None."""
    same = [key for key in groups if key[0] == s.date and not key[1].startswith("#")]
    if not same:
        return None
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
    """Visit keys joined: one date, a shared encounter id or JOIN_SHARE of shingles."""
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
                if ids[x] & ids[y] or _share(sh[x], sh[y]) >= JOIN_SHARE:
                    parent[find(y)] = find(x)
    out: dict[tuple[str, str], list[tuple[str, str]]] = {}
    for key in groups:
        out.setdefault(find(key), []).append(key)
    return list(out.values())


def recut(c: Cut, not_this_visit: Any = (), residual_entries: Any = ()) -> Cut:
    """The one re-cut pass. Same-date visits join on a shared encounter id or
    JOIN_SHARE of their shingles, never on facility name words alone. A
    writer's NOT-THIS-VISIT row moves lines only where code finds a heading
    date of another visit on them; every section is already cut at its own
    dated heading, so an undated continuation page stays in its visit and a
    row naming one changes nothing. ``residual_entries`` are the residual
    windows' answers; they are read where they land (``assemble``)."""
    del not_this_visit, residual_entries
    groups: dict[tuple[str, str], list[Section]] = {}
    for v in c.visits.values():
        groups[(v.date, S.facility_key(v.facility) or v.vid)] = list(v.members)
    labels = {(v.date, S.facility_key(v.facility) or v.vid): v.facility for v in c.visits.values()}
    visits = []
    for keys in _join_same_date(groups):
        members = sorted((s for key in keys for s in groups[key]), key=lambda s: (s.file_index, s.start))
        size = {key: sum(s.chars() for s in groups[key]) for key in keys}
        fac = labels[max(keys, key=lambda k: (bool(labels[k]), size[k]))]
        visits.append(Visit("", keys[0][0], fac, members))
    visits.sort(key=lambda v: (v.date, S.facility_key(v.facility), v.members[0].file_index, v.members[0].start))
    out: dict[tuple[str, str], Visit] = {}
    for n, v in enumerate(visits, 1):
        v.vid = f"v{n:03d}"
        v.prints = choose(v.members)
        if v.key in out:
            v.alt = f"{v.facility} ({v.vid})".strip()
        out[v.key] = v
    new = Cut(c.files, out, c.canon)
    check(new)
    return new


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
        for addr in fc.every:
            if seen[addr] != 1:
                out.append(f"{fc.name} p.{addr[0]} line {addr[1] + 1} is in {seen[addr]} places, not one")
        extra = set(seen) - set(fc.every)
        if extra:
            p, i = min(extra)
            out.append(f"{fc.name} p.{p} line {i + 1} is placed but is not a line of the file")
    return out


def check(c: Cut) -> None:
    """The partition invariant, or ``PartitionError`` naming the first broken line."""
    problems = partition_problems(None, c)
    if problems:
        raise PartitionError(f"{problems[0]} ({len(problems)} line(s) in all)")
