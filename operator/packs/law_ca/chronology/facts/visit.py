"""One visit's fact rows from its chunks' replies: the facts run, its one ``:again`` run, the gap run, the
merge, and what a visit with no row comes to. $0, no model.

Ported from the old route's fact-list stage (``runners/tasks/tasks/stages/compose_facts.py``: ``_chunk``,
``extract_all``, ``rows_of_visit``, A VISIT WITH NO ROW), as pure functions a kind's steps call between
runs; the parity test runs both on the same made-up replies until the old route is removed.

THE ORDER, per packet (one visit is one packet or several, each read in ``reading.chunks``):

1. Each chunk's facts run. Its rows are kept only on pages the chunk shows (``reading.on_pages``). When
   every row of the reply was dropped, the chunk runs ONCE more with ``AGAIN_NOTE`` added to its pages
   (``again``); that reply stands.
2. Each chunk's gap run, on ``gap_input``: the chunk's pages and the rows its facts run found. Its rows
   are kept on the chunk's pages too.
3. The packet's rows (``packet_rows``): every chunk's fact rows in chunk order, then every chunk's gap
   rows in chunk order, each file named as one of the packet's own blocks (``packet.Chunk.rows_of``).
4. The visit's rows (``visit_rows``): every packet's rows in packet order, merged so each fact is kept
   once (``rows.merge``), then numbered R1, R2, ... in that order.

A VISIT WITH NO ROW (``no_row``): rows were dropped, a fault, the visit is held; nothing was dropped and
a page carries care (the caller's care test, the cut's), a real note may hold a fact the reading missed,
so it goes to the prose path; nothing was dropped and no page carries care, its pages hold no medical
fact and it is listed as such.
"""

from __future__ import annotations

from dataclasses import dataclass, field, replace
from typing import Any

from packs.law_ca.chronology.facts import packet as PK, reading as RD
from packs.law_ca.chronology.facts.rows import Row, merge

#: Added to a chunk's pages once when every row of its reply was dropped.
AGAIN_NOTE = (
    "\n\n(Read again: every row of the last answer named a page this request does not show or did not parse. "
    "Name each row's file and page exactly as the FILE and PAGE headers print them.)"
)
HELD, PROSE, NO_FACT = "held", "prose", "no_fact"


@dataclass(frozen=True)
class Chunk:
    """One chunk's text and the replies its runs left: the facts run's (after any ``:again`` run) and the
    gap run's, or None when the gap run is off."""

    text: Any  # a ``facts.packet`` chunk, or its text (the old reader's)
    facts: dict[str, Any]
    gap: dict[str, Any] | None = None


@dataclass
class PacketRows:
    """One packet's rows and what its replies carried beside them."""

    rows: list[Row] = field(default_factory=list)
    unparsed: int = 0
    gap: int = 0
    lists: dict[str, list[Any]] = field(default_factory=dict)


def again(reply: dict[str, Any], chunk: Any) -> bool:
    """The chunk's facts run is run once more (``AGAIN_NOTE``): rows came back and every one was dropped."""
    kept, dropped = PK.view(chunk).on_pages(reply.get("rows") or [])
    return bool(dropped) and not kept


def _found(chunk: Any, facts: dict[str, Any], k: int) -> tuple[Any, list[Row]]:
    view = PK.view(chunk)
    kept = {**facts, "rows": view.on_pages(facts.get("rows") or [])[0]}
    return view, view.rows_of(kept, f"c{k}")[0]


def gap_input(chunk: Any, facts: dict[str, Any], k: int) -> str:
    """The gap run's input: chunk `k`'s pages (counted from 1), then the rows its facts run found on them."""
    view, found = _found(chunk, facts, k)
    return RD.gap_request(view.text, found)


#: How the gap task opens as a second turn after the facts call (a direct call, ``visit_facts``): its pages are
#: the facts call's own, above, so only the rows follow.
GAP_TURN = "inputs/pages.txt is the file given in the first message. The rows already listed from it follow.\n\n"


def gap_turn(gap_brief: str, chunk: Any, facts: dict[str, Any], k: int) -> str:
    """The gap task as a second turn on the facts call's pages: its own words, then the rows found on them."""
    return f"{gap_brief.rstrip()}\n\n{GAP_TURN}{RD.listed_rows(_found(chunk, facts, k)[1])}"


def packet_rows(packet: Any, chunks: list[Chunk], label: str) -> PacketRows:
    """The packet's rows from its chunks' replies, in THE ORDER; `label` prefixes each row's id."""
    rows: list[Any] = []
    extra: list[Any] = []
    dropped = 0
    lists: dict[str, list[Any]] = {k: [] for k in RD.LISTS}
    for c in chunks:
        mine, off = PK.view(c.text).on_pages(c.facts.get("rows") or [])
        rows += mine
        dropped += off
        for k in RD.LISTS:
            lists[k] += c.facts.get(k) or []
        if c.gap is not None:
            more, off = PK.view(c.text).on_pages(c.gap.get("rows") or [])
            extra += more
            dropped += off
    got, bad = PK.view_packet(packet).whole().rows_of({"rows": rows + extra}, label)
    return PacketRows(got, bad + dropped, len(extra), lists)


def visit_rows(packets: list[PacketRows]) -> tuple[list[Row], dict[str, int]]:
    """The visit's rows: every packet's, merged (``rows.merge``) and numbered R1, R2, ...; and the counts
    (``rows_in``, ``rows_out``, ``merged_groups``, ``merged_by_key``, ``merged_by_words``, ``unparsed``,
    ``gap_rows``)."""
    merged, stats = merge([r for p in packets for r in p.rows])
    out = [replace(r, id=f"R{n}") for n, r in enumerate(merged, 1)]
    return out, {**stats, "unparsed": sum(p.unparsed for p in packets), "gap_rows": sum(p.gap for p in packets)}


def no_row(unparsed: int, care: bool) -> str:
    """What a visit with no row comes to: ``held`` when rows were dropped, ``prose`` when none was and a page
    carries care, else ``no_fact`` (its pages hold no medical fact)."""
    if unparsed > 0:
        return HELD
    return PROSE if care else NO_FACT


__all__ = ["AGAIN_NOTE", "Chunk", "PacketRows", "again", "gap_input", "no_row", "packet_rows", "visit_rows"]
