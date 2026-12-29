"""A visit's pages as the fact readers read them: one packet, or its parts in order. $0.

A copy of the old route's packet builder (``tasks.medchron.visits.packets``), its order and thresholds
unchanged; ``facts.reading.chunks`` cuts each packet into runs of at most 12 pages.

A packet holds every kept print of one visit, each section under its own ``=== FILE: <name> (fileId <id>)
===`` header with its ``[p.N]`` marks, so every row names its file and page; and each addendum (the lines
one print adds to another) under the header of the print that carries it, after a marker naming the page it
amends. Its first line names the visit (date of service and facility, as code keys it). Sections are in file
order, except that when every section of the visit prints an encounter id they go by encounter id, then by
the first clock time each prints (a morning ED visit before its evening return, whatever file holds which).

A packet holds at most ``LIMIT`` characters (the old route's share of the writer's output cap, PACKET_SHARE
of 128,000 tokens). A larger visit is split into parts at section-cluster boundaries, sections sharing at
least CLUSTER_SHARE of their shingles kept in one part. The header states the visit's word ceiling
(``pagecheck.words``), as the old route's did: the prose writer reads it as a maximum.

An undated run (pages of care no visit took) is one packet of its own, its header saying no date of service.

The packet is built as a structure (``facts.packet.Packet``: its visit line, then each block's file, id, marker
lines and pages), never as a text a later step parses back; its text, the one the fact readers read, is
``Packet.text()``, byte for byte the text this module printed before 2026-12-10 on ordinary data.
"""

from __future__ import annotations

import re

from packs.law_ca.chronology import values
from packs.law_ca.chronology.cut import signals as S
from packs.law_ca.chronology.cut.cut import Visit
from packs.law_ca.chronology.cut.prints import Addendum
from packs.law_ca.chronology.cut.sections import Lines, Section
from packs.law_ca.chronology.facts.packet import Block as PBlock, Packet, Page

PACKET_SHARE = 0.54
LIMIT = int(PACKET_SHARE * 128_000)
CLUSTER_SHARE = 0.5
CLOCK = re.compile(r"\b([01]?\d|2[0-3]):([0-5]\d)\b")
#: One block of a packet: (the block, its pages).
Block = tuple[PBlock, set[int]]


def header(vid: str, date: str | None, facility: str, part: int, parts: int, words: int | None = None) -> str:
    """The packet's first line; `words` the visit's ceiling, stated last."""
    fac = facility or "no facility named on the letterhead"
    tail = f"; part {part} of {parts}" if parts > 1 else ""
    when = f"date of service {values.us_date(date)}" if date else "no date of service"
    most = f" | the whole entry at most {words} words" if words else ""
    return f"[visit {vid} | {when} | {fac} | every print of this one visit follows{tail}{most}]\n\n"


def render(s: Section, marker: str | None = None, lines: Lines | None = None) -> PBlock:
    """One section (or some of its lines) under its FILE header, with page marks, as a block."""
    pages: list[tuple[int, list[str]]] = []
    for p, _, t in lines if lines is not None else s.lines:
        if not pages or pages[-1][0] != p:
            pages.append((p, []))
        pages[-1][1].append(t)
    head = (marker,) if marker else ()
    return PBlock(s.name, str(s.file["id"]), head, tuple(Page(p, tuple(ts)) for p, ts in pages))


def _blocks(s: Section, marker: str | None, limit: int) -> list[Block]:
    """The section's text (and the pages each block carries), split at page breaks when it alone is over `limit`."""
    whole = render(s, marker)
    if len(whole.text()) <= limit:
        return [(whole, set(s.pages))]
    out: list[Block] = []
    cur: Lines = []
    base = len(render(s, marker, []).text())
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
    sh = [S.shingles(S.clean(s.body())) for s in kept]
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


def marker(ad: Addendum, cover: str) -> str:
    """The line an addendum's lines open with: the print that adds them, and the page they amend."""
    name = ad.section.name
    return f"[addendum: lines {name} adds to {cover} p.{ad.amends[1]}; the rest of {name} repeats it]"


def _parts(v: Visit, room: int) -> list[list[Block]]:
    adds: dict[tuple[str, int], list[Addendum]] = {}
    for ad in v.prints.addenda:
        adds.setdefault(ad.amends, []).append(ad)
    parts: list[list[Block]] = [[]]
    size = 0
    for cluster in _clusters(_order(v.prints.kept)):
        blocks: list[Block] = []
        for s in cluster:
            blocks += _blocks(s, None, room)
            for p in s.pages:
                for ad in adds.pop((s.file_id, p), []):
                    blocks += _blocks(ad.section, marker(ad, s.name), room)
        if parts[-1] and size + sum(len(b[0].text()) for b in blocks) > room:
            parts.append([])
            size = 0
        for blk in blocks:
            if parts[-1] and size + len(blk[0].text()) > room:
                parts.append([])
                size = 0
            parts[-1].append(blk)
            size += len(blk[0].text())
    for ads in adds.values():  # an addendum whose amended page no kept section carries
        for ad in ads:
            parts[-1] += _blocks(ad.section, marker(ad, ad.amends[0]), room)
    return [blks for blks in parts if blks]


def visit_packets(v: Visit, words: int | None = None, limit: int = LIMIT) -> list[Packet]:
    """The visit's packet, or its parts in order when it is over `limit` characters."""
    room = limit - len(header(v.vid, v.date, v.facility, 99, 99, words))
    parts = _parts(v, room)
    n = len(parts)
    heads = [header(v.vid, v.date, v.facility, k, n, words) for k in range(1, n + 1)]
    return [Packet(h, tuple(b[0] for b in blks)) for h, blks in zip(heads, parts, strict=True)]


def undated_packet(vid: str, run: Section, words: int | None = None) -> Packet:
    """An undated run's packet: its pages under its file's header."""
    return Packet(header(vid, None, run.facility or "", 1, 1, words), (render(run),))
