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
from .cut import JOIN_SHARE, Cut, Visit, _join_same_date, check
from .prints import choose
from .sections import FileCut, Section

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
    date of another visit of the cut; None when code finds none."""
    if want:
        return want if want != own and _printed(s, want) else None
    for d in sorted({d for _, _, t in s.lines for d in S.dates_in(t)} & dates):
        if d != own and _printed(s, d):
            return d
    return None


def _copy(s: Section) -> Section:
    return replace(s, lines=list(s.lines), dates=set(s.dates), heads=set(s.heads))


def _residual_section(fc: FileCut, pages: Iterable[int], date: str, facility: str) -> Section | None:
    """The undated residual pages `pages` of `fc`, out of the residual, as one section of `date`."""
    take = sorted({int(p) for p in pages if fc.residual_pages.get(int(p)) == "undated"})
    lines = [ln for ln in fc.residual if ln[0] in take]
    if not lines:
        return None
    fc.residual = [ln for ln in fc.residual if ln[0] not in take]
    for p in take:
        fc.residual_pages.pop(p, None)
    gone = {(p, i) for p, i, _ in lines}
    left = [replace(u, lines=[ln for ln in u.lines if (ln[0], ln[1]) not in gone]) for u in fc.undated]
    fc.undated = [u for u in left if any(t.strip() for _, _, t in u.lines)]
    sec = Section(fc.file_index, fc.file, date, "residual", facility or None, lines, {date}, heads={date})
    sec.sid = f"f{fc.file_index:03d}r{take[0]:04d}"
    sec.furniture = next((s.furniture for s in fc.sections), frozenset())
    return sec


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
    by_index = {fc.file_index: fc for fc in files}
    home: dict[str, str] = {}
    groups: dict[tuple[str, str], list[Section]] = {}
    labels: dict[tuple[str, str], str] = {}
    gkey: dict[str, tuple[str, str]] = {}
    for v in c.visits.values():
        k = (v.date, S.facility_key(v.facility) or v.vid)
        if k in groups:  # two visits of one date and name the cut could not join stay two
            k = (v.date, f"{k[1]}#{v.vid}")
        groups[k] = [_copy(s) for s in v.members]
        labels[k] = v.facility
        for s in groups[k]:
            home[s.sid] = v.vid
        gkey[v.vid] = k
    dates = {v.date for v in c.visits.values()}
    for row in not_this_visit:
        v = _visit_of(c, row)
        if v is None:
            continue
        k = gkey[v.vid]
        for s in list(groups[k]):
            if s.file_id != str(row.get("file_id") or s.file_id) or (row.get("sid") and s.sid != row["sid"]):
                continue
            if row.get("page") is not None and int(row["page"]) not in s.pages:
                continue
            d = _other_date(s, v.date, row.get("date"), dates)
            if d is None:
                log.refused.append({"vid": v.vid, "sid": s.sid, "why": "no heading date of another visit"})
                continue
            groups[k].remove(s)
            s.date = d
            s.dates.add(d)
            s.heads = {d}  # re-keyed by the heading date of another visit the move found printed on it
            to = (d, S.facility_key(s.facility or v.facility) or f"#{s.sid}")
            groups.setdefault(to, []).append(s)
            labels.setdefault(to, s.facility or v.facility)
            log.moved.append({"sid": s.sid, "from": v.vid, "to_date": d})
    for row in residual_entries:
        want = (str(row.get("date") or ""), S.facility_key(_canon_name(c, str(row.get("provider") or ""))))
        v = next((v for v in c.visits.values() if (v.date, S.facility_key(v.facility)) == want and v.facility), None)
        fc = next((f for f in files if str(f.file["id"]) == str(row.get("file_id"))), None)
        if v is None or fc is None:
            continue
        sec = _residual_section(by_index[fc.file_index], row.get("pages") or [], v.date, v.facility)
        if sec is not None:
            groups[gkey[v.vid]].append(sec)
            home[sec.sid] = v.vid
            log.residual_joined.append({"vid": v.vid, "file_id": fc.file["id"], "pages": list(sec.pages)})
    groups = {k: ss for k, ss in groups.items() if ss}
    built = []
    for keys in _join_same_date(groups):
        members = sorted((s for k in keys for s in groups[k]), key=lambda s: (s.file_index, s.start))
        size = {k: sum(s.chars() for s in groups[k]) for k in keys}
        fac = labels[max(keys, key=lambda k: (bool(labels[k]), size[k]))]
        if len(keys) > 1:
            log.joined.append(sorted({home.get(s.sid, "new") for s in members}))
        built.append(Visit("", keys[0][0], fac, members))
    _number(built, home, c)
    built.sort(key=lambda v: (v.date, S.facility_key(v.facility), v.members[0].file_index, v.members[0].start))
    out: dict[tuple[str, str], Visit] = {}
    for v in built:
        v.prints = choose(v.members)
        if v.key in out:
            v.alt = f"{v.facility} ({v.vid})".strip()
        out[v.key] = v
    new = Cut(files, out, c.canon)
    check(new)
    return new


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
