"""The writer's requests in the visit-first form: one packet per visit, plus residual windows. $0.

A packet holds every kept print of one visit, each section under its own
``=== FILE: <name> (fileId <id>) ===`` header with its ``[p.N]`` marks, so
every citation names its file and page as before, and each addendum under
the header of the print that carries it, after a marker naming the page it
amends. Its first line names the visit (date of service and facility, as
code keys it). Sections are in file order, except that when every section
of the visit prints an encounter id they go by encounter id, then by the
first clock time each prints (a morning ED visit before its evening return,
whatever file holds which).

A packet holds at most ``packet_chars`` characters: PACKET_SHARE of the
writer's output cap in tokens (measured 8,700 characters of record per
16,000 output tokens). A larger visit is split into parts at section-cluster
boundaries, sections sharing at least CLUSTER_SHARE of their shingles kept
in one part; the parts are written in order, each later part with the entry
written so far (``stages/compose_visits``).

The residual (billing pages, non-record pages, undated pages) is read in
windows of at most ``windows.WINDOW_PAGES`` pages of one file, as before.

Code counts the entries in each answer (``entry_count``): a visit packet's
answer is accepted only with exactly one (``accepted``).
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import date as _date
from typing import TYPE_CHECKING, Iterable

from .. import windows as WN
from .signals import shingles
from . import signals as S
from .sections import FileCut, Section

if TYPE_CHECKING:
    from .cut import Cut, Visit

PACKET_SHARE = 0.54
CLUSTER_SHARE = 0.5
VISIT, RESIDUAL = "visit", "residual"
#: An entry opens on a line that is only a date (``text_rules.ENTRY_START``).
ENTRY_LINE = re.compile(r"(?m)^\s*\d{2}/\d{2}/\d{4}\s*$")
CLOCK = re.compile(r"\b([01]?\d|2[0-3]):([0-5]\d)\b")


def packet_chars(max_tokens: int) -> int:
    return int(PACKET_SHARE * max_tokens)


@dataclass
class Packet:
    kind: str
    text: str
    vid: str = ""
    part: int = 1
    parts: int = 1
    sids: list[str] = field(default_factory=list)
    file_ids: list[str] = field(default_factory=list)
    i: int = 0
    #: (file id, page) of every page the packet carries.
    pages: set[tuple[str, int]] = field(default_factory=set)


def us_date(iso: str) -> str:
    d = _date.fromisoformat(iso)
    return f"{d.month:02d}/{d.day:02d}/{d.year:04d}"


def entry_count(answer_text: str) -> int:
    """The entries in an answer's ``## ENTRIES`` block."""
    m = re.search(r"(?ms)^##\s*ENTRIES\s*$(.*?)(?=^##\s|\Z)", answer_text or "")
    return len(ENTRY_LINE.findall(m.group(1))) if m else 0


def accepted(answer_text: str) -> bool:
    return entry_count(answer_text) == 1


def header(v: Visit, part: int, parts: int, words: int | None = None) -> str:
    """The packet's first line; `words` the visit's ceiling (``visits.words``), stated last."""
    fac = v.facility or "no facility named on the letterhead"
    tail = f"; part {part} of {parts}" if parts > 1 else ""
    most = f" | the whole entry at most {words} words" if words else ""
    return (
        f"[visit {v.vid} | date of service {us_date(v.date)} | {fac} | "
        f"every print of this one visit follows{tail}{most}]\n\n"
    )


def _file_header(s: Section) -> str:
    return f"=== FILE: {s.name} (fileId {s.file['id']}) ==="


def render(s: Section, marker: str | None = None, lines: list[tuple[int, int, str]] | None = None) -> str:
    """One section (or some of its lines) under its FILE header, with page marks."""
    out = [_file_header(s)]
    if marker:
        out.append(marker)
    page = None
    for p, _, t in lines if lines is not None else s.lines:
        if p != page:
            out.append(f"[p.{p}]")
            page = p
        out.append(t)
    return "\n".join(out) + "\n\n"


def _blocks(s: Section, marker: str | None, limit: int) -> list[tuple[str, set[int]]]:
    """The section's text (and the pages each block carries), split at page breaks when it alone is over `limit`."""
    whole = render(s, marker)
    if len(whole) <= limit:
        return [(whole, set(s.pages))]
    out: list[tuple[str, set[int]]] = []
    cur: list[tuple[int, int, str]] = []
    base = len(render(s, marker, []))
    size = base
    for ln in s.lines:
        add = len(ln[2]) + 1 + (len(f"[p.{ln[0]}]") + 1 if not cur or ln[0] != cur[-1][0] else 0)
        if cur and ln[0] != cur[-1][0] and size + add > limit:
            out.append((render(s, marker, cur), {p for p, _, _ in cur}))
            cur, size = [], base
        cur.append(ln)
        size += add
    if cur:
        out.append((render(s, marker, cur), {p for p, _, _ in cur}))
    return out


def _order(kept: list[Section]) -> list[Section]:
    """File order, or encounter id then first clock time when every section prints an id."""
    ids = [sorted(S.encounter_ids(s.text)) for s in kept]
    if len(kept) < 2 or not all(ids):
        return list(kept)

    def key(k: int) -> tuple:
        first = ids[k][0]
        m = CLOCK.search(kept[k].text)
        clock = (int(m.group(1)), int(m.group(2))) if m else (99, 99)
        return (int(first) if first.isdigit() else 0, first, clock, kept[k].file_index, kept[k].start)

    return [kept[k] for k in sorted(range(len(kept)), key=key)]


def _clusters(kept: list[Section]) -> list[list[Section]]:
    """Kept sections joined where they share CLUSTER_SHARE of their shingles, in packet order."""
    sh = [shingles(S.clean(s.body())) for s in kept]
    parent = list(range(len(kept)))

    def find(x: int) -> int:
        while parent[x] != x:
            x = parent[x]
        return x

    for a in range(len(kept)):
        for b in range(a + 1, len(kept)):
            if sh[a] and sh[b] and len(sh[a] & sh[b]) / min(len(sh[a]), len(sh[b])) >= CLUSTER_SHARE:
                parent[find(b)] = find(a)
    out: dict[int, list[Section]] = {}
    for k, s in enumerate(kept):
        out.setdefault(find(k), []).append(s)
    return list(out.values())


#: One block of a packet: (section id, file id, text, pages).
Block = tuple[str, str, str, set[int]]


def visit_packets(v: Visit, limit: int, words: int | None = None) -> list[Packet]:
    """One packet for the visit, or its parts in order when it is over `limit`;
    each header states the visit's word ceiling `words` when given."""
    room = limit - len(header(v, 99, 99, words))
    adds: dict[tuple[str, int], list] = {}
    for ad in v.prints.addenda:
        adds.setdefault(ad.amends, []).append(ad)
    parts: list[list[Block]] = [[]]
    size = 0
    for cluster in _clusters(_order(v.prints.kept)):
        blocks: list[Block] = []
        for s in cluster:
            blocks += [(s.sid, s.file_id, b, pg) for b, pg in _blocks(s, None, room)]
            for p in s.pages:
                for ad in adds.pop((s.file_id, p), []):
                    sec = ad.section
                    blocks += [(sec.sid, sec.file_id, b, pg) for b, pg in _blocks(sec, ad.marker, room)]
        total = sum(len(b[2]) for b in blocks)
        if parts[-1] and size + total > room:
            parts.append([])
            size = 0
        for blk in blocks:
            if parts[-1] and size + len(blk[2]) > room:
                parts.append([])
                size = 0
            parts[-1].append(blk)
            size += len(blk[2])
    for ads in adds.values():  # an addendum whose amended page no kept section carries
        for ad in ads:
            sec = ad.section
            parts[-1] += [(sec.sid, sec.file_id, b, pg) for b, pg in _blocks(sec, ad.marker, room)]
    parts = [blks for blks in parts if blks]
    n = len(parts)
    return [
        Packet(
            VISIT,
            header(v, k, n, words) + "".join(b[2] for b in blks),
            v.vid,
            k,
            n,
            list(dict.fromkeys(b[0] for b in blks)),
            list(dict.fromkeys(b[1] for b in blks)),
            pages={(b[1], p) for b in blks for p in b[3]},
        )
        for k, blks in enumerate(parts, 1)
    ]


def packets(visit: Visit, max_chars: int) -> list[Packet]:
    """The visit's packets, none over `max_chars` characters."""
    return visit_packets(visit, max_chars)


def residual_packets(fc: FileCut, limit: int, leave_out: Iterable[tuple[str, int]] = ()) -> list[Packet]:
    """The file's residual pages in windows of at most WINDOW_PAGES pages; a
    page in `leave_out` (an administrative or billing page, ``layout.left_out``)
    is in no window."""
    if not fc.residual:
        return []
    fid = str(fc.file["id"])
    gone = {p for f, p in leave_out if f == fid}
    by_page: dict[int, list[str]] = {}
    for p, _, t in fc.residual:
        if p not in gone:
            by_page.setdefault(p, []).append(t)
    pages = [(p, f"[p.{p}]\n" + "\n".join(ts) + "\n") for p, ts in sorted(by_page.items())]
    hdr = f"=== FILE: {fc.name} (fileId {fid}) ===\n"
    out: list[Packet] = []
    cur: list[tuple[int, str]] = []

    def flush() -> None:
        out.append(Packet(RESIDUAL, hdr + "".join(t for _, t in cur) + "\n", file_ids=[fid],
                          pages={(fid, p) for p, _ in cur}))  # fmt: skip

    for p, t in pages:
        if cur and (len(cur) >= WN.WINDOW_PAGES or len(hdr) + sum(len(x) for _, x in cur) + len(t) > limit):
            flush()
            cur = []
        cur.append((p, t))
    if cur:
        flush()
    return out


def build(
    c: Cut,
    max_tokens: int,
    skip: Iterable[str] = (),
    leave_out: Iterable[tuple[str, int]] = (),
    words: dict[str, int] | None = None,
) -> list[Packet]:
    """Every request of the unit, numbered: visit packets in visit order, then
    residual windows. A visit in `skip` (a HISTORY visit, ``relation``, whose
    short entry code writes) is sent to no writer, nor is a residual page in
    `leave_out` (``layout.left_out``: administrative and billing pages).
    `words` is each visit's word ceiling (``visits.words``), stated in its headers."""
    limit = packet_chars(max_tokens)
    gone = set(skip)
    out_pages = set(leave_out)
    ceil = words or {}
    out = [p for v in c.visits.values() if v.vid not in gone for p in visit_packets(v, limit, ceil.get(v.vid))]
    out += [p for fc in c.files for p in residual_packets(fc, limit, out_pages)]
    for i, p in enumerate(out, 1):
        p.i = i
    return out
