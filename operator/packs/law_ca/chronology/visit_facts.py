"""The visit-facts method's fact list: each visit's pages read as rows, then the rows merged by code.

Both steps run only for a job planned with the ``visit_facts`` method; any other passes through at no cost.

``facts`` (agent): one visit at a time, each of its packets (``cut.packets``) cut into chunks of at most 12
pages (``facts.reading.chunks``). Per chunk, in the old route's order (``facts.visit``):

1. the facts run (key ``facts:<vid>:<packet>.<chunk>``, brief ``facts``), its pages as ``inputs/pages.txt``.
   A run that left no usable answer runs once more under ``:again`` (``visit_runs``); when every row it
   returned named a page the chunk does not show, it runs once more with the old route's note added
   (``:reread``), and that answer stands. A chunk whose answers cannot be read either time is ``unread``: it has
   no gap run and its visit is written from its pages (``visit_prose``), so one bad answer never ends the job;
2. the gap run on the chunk's pages and the rows found (key ``gap:<vid>:<packet>.<chunk>``, brief ``gap``).
   It only adds rows, so one that leaves no usable answer twice adds none and is listed in the result's
   ``empty``. A facts run the model did not answer at all goes to help, to be asked anew.

``merge`` (code): each visit's rows, every fact once (``facts.visit.visit_rows``), numbered R1, R2, ... A
visit with no row (``facts.visit.no_row``) whose rows were all dropped, or a page of which carries care, goes to
the old route's prose writer at ``write`` (``visit_prose``), as does one with an ``unread`` chunk; otherwise its
pages hold no medical fact, and the review notes list it.
"""

from __future__ import annotations

import json
import re
from dataclasses import asdict
from typing import Any

from packs.law_ca.chronology import common, direct as DR
from packs.law_ca.chronology.cut import kinds
from packs.law_ca.chronology.facts import briefs as FB, packet as PK, reading as RD, visit as FV
from packs.law_ca.chronology.facts.rows import Row
from packs.law_ca.chronology.visit_runs import Failed, Runs, Unread
from workrunner.api import Ctx, Done, NeedHelp, Outcome, Retry


def packets_of(ctx: Ctx, cut: dict[str, Any]) -> dict[str, list[PK.AnyPacket]]:
    """Each visit's packets as the cut kept them (``facts.packet``): structured, or a text a job kept before."""
    return {vid: [PK.load(p) for p in ps] for vid, ps in json.loads(ctx.kept(cut["packets"])).items()}


def _facts(runs: Runs, key: str, chunk: PK.AnyChunk, version: str) -> tuple[dict[str, Any], str]:
    """One chunk's facts run and its one ``:reread`` when every row was dropped: the facts, and the key of the run
    that stands."""
    brief = common.brief("facts", version)
    facts = runs.run(f"facts:{key}", brief, [runs.text_input("pages.txt", chunk.text)], "rows.json",
                     common.FACTS_CEILING_MICROS, valid=RD.valid, cache_inputs=True)  # fmt: skip
    if not FV.again(facts, chunk):
        return facts, f"facts:{key}"
    again = chunk.text + FV.AGAIN_NOTE
    facts = runs.run(f"facts:{key}:reread", brief, [runs.text_input("pages.txt", again)], "rows.json",
                     common.FACTS_CEILING_MICROS, valid=RD.valid, cache_inputs=True)  # fmt: skip
    return facts, f"facts:{key}:reread"


def _gap(runs: Runs, key: str, k: int, chunk: PK.AnyChunk, version: str, facts: dict[str, Any], read: str) -> Any:
    """The chunk's gap run. On direct calls it is a second turn after the facts call that stands (``read``): the
    same pages, a cached prefix, so the chunk is read once at full price, not twice. Else its own session."""
    if runs.direct and read in runs.said:
        task = FV.gap_turn(common.brief("gap", version), chunk, facts, k)
        return runs.follow(f"gap:{key}", read, task, "rows.json", valid=RD.valid, proposes=True)
    gap_in = FV.gap_input(chunk, facts, k)
    return runs.run(f"gap:{key}", FB.gap(version), [runs.text_input("pages.txt", gap_in)], "rows.json",
                    common.FACTS_CEILING_MICROS, valid=RD.valid, proposes=True)  # fmt: skip


def _chunk(runs: Runs, key: str, k: int, chunk: PK.AnyChunk, version: str) -> dict[str, Any]:
    """One chunk's facts run, its one ``:reread`` when every row was dropped, and its gap run."""
    try:
        facts, read = _facts(runs, key, chunk, version)
    except Unread:
        return {"facts": RD.valid({"rows": []}), "gap": RD.valid({"rows": []}), "unread": True}
    gap = _gap(runs, key, k, chunk, version, facts, read)
    return {"facts": facts, "gap": gap if gap is not None else RD.valid({"rows": []})}


def _chunks(packets: dict[str, list[PK.AnyPacket]], visits: list[dict[str, Any]]) -> list[tuple[str, int, PK.AnyChunk]]:  # fmt: skip
    """(``<vid>:<packet>.<chunk>``, the chunk's number from 1, the chunk) for every chunk the step reads, in order."""
    return [(f"{v['vid']}:{p}.{c}", c + 1, chunk) for v in visits for p, packet in enumerate(packets[v["vid"]])
            for c, chunk in enumerate(packet.chunks())]  # fmt: skip


def _prefetch(runs: Runs, packets: dict[str, list[PK.AnyPacket]], visits: list[dict[str, Any]], version: str) -> None:  # fmt: skip
    """The firm's half-price batch, when it batches the fact reading: every chunk's facts call at once, then every
    gap turn at once; the step's own loop then replays each."""
    if "facts" not in runs.batch or not runs.direct:
        return
    chunks = _chunks(packets, visits)
    brief = common.brief("facts", version)
    runs.prefetch([a for key, _k, chunk in chunks for a in runs.asked(
        f"facts:{key}", brief, [runs.text_input("pages.txt", chunk.text)], "rows.json", cache_inputs=True)])  # fmt: skip
    asks = []
    counted = runs.spent  # the step's own loop reads each facts call again and counts it there, once
    for key, k, chunk in chunks:
        try:
            facts, read = _facts(runs, key, chunk, version)
        except Unread:
            continue  # the step's own loop meets it again, free, and lists it
        if read in runs.said:
            task = FV.gap_turn(common.brief("gap", version), chunk, facts, k)
            asks.append((f"gap:{key}", DR.follow_up(runs.requests[read], runs.said[read], task)))
    runs.spent = counted
    runs.prefetch(asks)


def facts_step(ctx: Ctx) -> Outcome:
    planned, cut = ctx.result_of("pages"), ctx.result_of("visits")
    runs = Runs.of(ctx, planned)
    packets = packets_of(ctx, cut)
    replies: dict[str, list[list[dict[str, Any]]]] = {}
    try:
        _prefetch(runs, packets, cut["visits"], planned["briefs"])
        for v in cut["visits"]:
            if ctx.should_pause():
                return Retry()
            replies[v["vid"]] = [
                [
                    _chunk(runs, f"{v['vid']}:{p}.{c}", c + 1, chunk, planned["briefs"])
                    for c, chunk in enumerate(packet.chunks())
                ]
                for p, packet in enumerate(packets[v["vid"]])
            ]
    except Failed as exc:
        return NeedHelp("work_failed", tried=f"{exc.key}: {exc.why}")
    kept = common.keep_json(ctx, "facts.json", replies)
    done = {"method": common.VISIT_FACTS, "replies": common.ref(kept, "facts.json"), "again": runs.again}
    done["empty"] = runs.empty
    return Done({**done, "usage_micros": runs.spent})


def care_on(packet: "str | PK.AnyPacket") -> bool:
    """A page of the packet carries care (the old route's ``care_on``: a care heading or sentence, a drug or a
    labelled value); the packet's own header lines are not read. A bare "cc" heading alone is a cover sheet's
    carbon-copy line, counted only beside a second care signal."""
    body = PK.view_packet(packet).care_text()
    if kinds.blocks(body):
        return True
    hits = {m.group(0).strip().lower() for m in kinds.CARE.finditer(body)}
    return len(hits) > 1 or any(not re.match(r"cc\s*(?::|$)", h) for h in hits)


def row_json(r: Row) -> dict[str, Any]:
    return {**asdict(r), "cites": [list(c) for c in r.cites]}


def row_of(raw: dict[str, Any]) -> Row:
    return Row(**{**raw, "cites": tuple(tuple(c) for c in raw["cites"])})


def _visit(packets: list[PK.AnyPacket], replies: list[list[dict[str, Any]]]) -> tuple[list[Row], dict[str, int], str | None]:  # fmt: skip
    got = []
    for p, (packet, chunks) in enumerate(zip(packets, replies, strict=True)):
        made = [FV.Chunk(t, c["facts"], c["gap"]) for t, c in zip(packet.chunks(), chunks, strict=True)]
        got.append(FV.packet_rows(packet, made, f"p{p}"))
    rows, stats = FV.visit_rows(got)
    if any(c.get("unread") for chunks in replies for c in chunks):
        return rows, stats, FV.PROSE  # the whole visit from its pages: rows of its other chunks are only part of it
    ending = None if rows else FV.no_row(stats["unparsed"], any(care_on(t) for t in packets))
    return rows, stats, ending


def merge_step(ctx: Ctx) -> Outcome:
    cut, read = ctx.result_of("visits"), ctx.result_of("facts")
    packets, replies = packets_of(ctx, cut), json.loads(ctx.kept(read["replies"]))
    merged: dict[str, list[dict[str, Any]]] = {}
    no_row: list[dict[str, Any]] = []
    stats: dict[str, dict[str, int]] = {}
    for v in cut["visits"]:
        rows, stats[v["vid"]], ending = _visit(packets[v["vid"]], replies[v["vid"]])
        if ending is not None:
            no_row.append({"vid": v["vid"], "why": ending, "pages": v["pages"]})
            continue
        merged[v["vid"]] = [row_json(r) for r in rows]
    kept = common.keep_json(ctx, "rows.json", merged)
    done = {"method": common.VISIT_FACTS, "rows": common.ref(kept, "rows.json"), "no_row": no_row}
    return Done({**done, "stats": stats})
