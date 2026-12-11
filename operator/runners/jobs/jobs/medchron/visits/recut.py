"""The one re-cut pass, run inside ``map`` after the writer has answered. $0.

Three inputs move sections between visits, and only these (plan, "Cutting"):

(a) A writer's ``NOT-THIS-VISIT`` row, or a packet answer holding more than
    one entry (its own date lines, found by code): a whole section moves, and
    only when code finds a heading date of another visit printed on that
    section (``_printed``: a heading or service line, never a sentence or
    a signature). A row naming an undated continuation page moves nothing;
    the lines stay in the visit and in its coverage.
(b) Two visits of one date join only on a shared encounter id or at least
    JOIN_SHARE of their 8-word shingles, never on facility name words alone.
(c) A residual window's entry whose date and provider (the firm canon's
    spelling) are a visit's date and facility: the undated residual pages it
    cites join that visit as one section. Billing and non-record pages never
    move.

A visit keeps its id when it keeps most of its text, so a packet the re-cut
did not change renders the same bytes, keeps its sha and is not paid for
again (``stages/compose_visits``). The new cut must hold the partition
invariant (``cut.check``).
"""

from __future__ import annotations

from collections import Counter
from dataclasses import dataclass, field, replace
from typing import Any, Iterable

from . import signals as S
from .carry import residual_section
from .cut import JOIN_SHARE, Cut, Visit, _join_same_date, check
from .prints import choose
from .sections import Section

__all__ = ["JOIN_SHARE", "Moves", "recut"]


@dataclass
class Moves:
    """What the re-cut did, for the log and ``visit_recut.json``."""

    moved: list[dict[str, Any]] = field(default_factory=list)
    refused: list[dict[str, Any]] = field(default_factory=list)
    residual_joined: list[dict[str, Any]] = field(default_factory=list)
    joined: list[list[str]] = field(default_factory=list)


def _key(row: dict[str, Any]) -> tuple[str, str] | None:
    k = row.get("visit")
    return (str(k[0]), str(k[1])) if isinstance(k, (list, tuple)) and len(k) == 2 else None


def _visit_of(c: Cut, row: dict[str, Any]) -> Visit | None:
    k = _key(row)
    if k is not None and k in c.visits:
        return c.visits[k]
    vid = row.get("vid")
    return next((v for v in c.visits.values() if v.vid == vid), None) if vid else None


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


def _other_date(s: Section, own: str, want: str | None, dates: set[str]) -> str | None:
    """A heading date of another visit printed on `s`: `want` when given, else a
    date of another visit of the cut; None when code finds none. `want` must be
    a date some visit of the cut has: a history date a re-print carries (a
    problem-list "09/20/2018") is no visit, and moving the section there wrote
    a twin of the real visit under a date nothing happened on (2026-12-06)."""
    if want:
        return want if want != own and want in dates and _printed(s, want) else None
    for d in sorted({d for _, _, t in s.lines for d in S.dates_in(t)} & dates):
        if d != own and _printed(s, d):
            return d
    return None


def _copy(s: Section) -> Section:
    return replace(s, lines=list(s.lines), dates=set(s.dates), heads=set(s.heads))


def recut(
    c: Cut,
    not_this_visit: Iterable[dict[str, Any]] = (),
    residual_entries: Iterable[dict[str, Any]] = (),
    moves: Moves | None = None,
) -> Cut:
    """The re-cut of `c`. ``not_this_visit`` rows: {"visit": (date, facility) or
    "vid", "file_id", "page" (optional), "sid" (optional), "date" (optional,
    the writer's)}; ``residual_entries``: {"date", "provider", "file_id",
    "pages"}. `c` is left as it was."""
    log = moves if moves is not None else Moves()
    files = [replace(fc, residual=list(fc.residual), residual_pages=dict(fc.residual_pages), undated=list(fc.undated))
             for fc in c.files]  # fmt: skip
    g = _groups(c)
    _move_out(c, g, not_this_visit, log)
    _join_residual(c, g, files, residual_entries, log)
    new = Cut(files, _build(c, g, log), c.canon, c.switches)
    check(new)
    return new


@dataclass
class _Groups:
    """The re-cut's working state: sections by (date, facility key), each
    group's label, each section's old visit, and each old visit's group."""

    groups: dict[tuple[str, str], list[Section]] = field(default_factory=dict)
    labels: dict[tuple[str, str], str] = field(default_factory=dict)
    home: dict[str, str] = field(default_factory=dict)
    gkey: dict[str, tuple[str, str]] = field(default_factory=dict)


def _groups(c: Cut) -> _Groups:
    g = _Groups()
    for v in c.visits.values():
        k = (v.date, S.facility_key(v.facility) or v.vid)
        if k in g.groups:  # two visits of one date and name the cut could not join stay two
            k = (v.date, f"{k[1]}#{v.vid}")
        g.groups[k] = [_copy(s) for s in v.members]
        g.labels[k] = v.facility
        for s in g.groups[k]:
            g.home[s.sid] = v.vid
        g.gkey[v.vid] = k
    return g


def _named(s: Section, row: dict[str, Any]) -> bool:
    """The row names this section (its file, its sid when given, its page when given)."""
    if s.file_id != str(row.get("file_id") or s.file_id) or (row.get("sid") and s.sid != row["sid"]):
        return False
    return row.get("page") is None or int(row["page"]) in s.pages


def _move_out(c: Cut, g: _Groups, not_this_visit: Iterable[dict[str, Any]], log: Moves) -> None:
    """Each named section moved to the visit of another heading date printed on it."""
    dates = {v.date for v in c.visits.values()}
    for row in not_this_visit:
        v = _visit_of(c, row)
        if v is None:
            continue
        k = g.gkey[v.vid]
        for s in [s for s in g.groups[k] if _named(s, row)]:
            d = _other_date(s, v.date, row.get("date"), dates)
            if d is None:
                log.refused.append({"vid": v.vid, "sid": s.sid, "why": "no heading date of another visit"})
                continue
            g.groups[k].remove(s)
            s.date = d
            s.dates.add(d)
            s.heads = {d}  # re-keyed by the heading date of another visit the move found printed on it
            to = (d, S.facility_key(s.facility or v.facility) or f"#{s.sid}")
            g.groups.setdefault(to, []).append(s)
            g.labels.setdefault(to, s.facility or v.facility)
            log.moved.append({"sid": s.sid, "from": v.vid, "to_date": d})


def _join_residual(
    c: Cut, g: _Groups, files: list[Any], residual_entries: Iterable[dict[str, Any]], log: Moves
) -> None:
    """Each residual entry's pages joined to the visit of its date and provider."""
    by_index = {fc.file_index: fc for fc in files}
    for row in residual_entries:
        want = (str(row.get("date") or ""), S.facility_key(_canon_name(c, str(row.get("provider") or ""))))
        v = next((v for v in c.visits.values() if (v.date, S.facility_key(v.facility)) == want and v.facility), None)
        fc = next((f for f in files if str(f.file["id"]) == str(row.get("file_id"))), None)
        if v is None or fc is None:
            continue
        sec = residual_section(by_index[fc.file_index], row.get("pages") or [], v.date, v.facility)
        if sec is not None:
            g.groups[g.gkey[v.vid]].append(sec)
            g.home[sec.sid] = v.vid
            log.residual_joined.append({"vid": v.vid, "file_id": fc.file["id"], "pages": list(sec.pages)})


def _build(c: Cut, g: _Groups, log: Moves) -> dict[tuple[str, str], Visit]:
    """The visits the groups make: same-date groups joined, numbered, ordered."""
    groups = {k: ss for k, ss in g.groups.items() if ss}
    built = []
    for keys in _join_same_date(groups):
        members = sorted((s for k in keys for s in groups[k]), key=lambda s: (s.file_index, s.start))
        size = {k: sum(s.chars() for s in groups[k]) for k in keys}
        fac = g.labels[max(keys, key=lambda k: (bool(g.labels[k]), size[k]))]
        if len(keys) > 1:
            log.joined.append(sorted({g.home.get(s.sid, "new") for s in members}))
        built.append(Visit("", keys[0][0], fac, members))
    _number(built, g.home, c)
    built.sort(key=lambda v: (v.date, S.facility_key(v.facility), v.members[0].file_index, v.members[0].start))
    out: dict[tuple[str, str], Visit] = {}
    for v in built:
        v.prints = choose(v.members)
        if v.key in out:
            v.alt = f"{v.facility} ({v.vid})".strip()
        out[v.key] = v
    return out


def _canon_name(c: Cut, name: str) -> str:
    try:
        return c.canon(name) if c.canon is not None and name else name
    except Exception:  # noqa: BLE001 - a canon that cannot read the name leaves it as written
        return name


def _number(built: list[Visit], home: dict[str, str], c: Cut) -> None:
    """Each visit keeps the id of the old visit most of its text came from;
    a visit that id is taken by (or a wholly new one) gets the next free id."""
    want = []
    for n, v in enumerate(built):
        chars: Counter[str] = Counter()
        for s in v.members:
            if s.sid in home:
                chars[home[s.sid]] += s.chars()
        best = chars.most_common(1)
        want.append((-(best[0][1] if best else 0), n, best[0][0] if best else ""))
    used: set[str] = set()
    top = max((int(v.vid[1:]) for v in c.visits.values() if v.vid[1:].isdigit()), default=0)
    for _, n, vid in sorted(want):
        if vid and vid not in used:
            built[n].vid = vid
        else:
            top += 1
            built[n].vid = f"v{top:03d}"
        used.add(built[n].vid)
