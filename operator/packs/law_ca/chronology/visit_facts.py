"""The visit-facts method's fact list: each visit's pages read as rows, then the rows merged by code.

Both steps run only for a job planned with the ``visit_facts`` method; any other passes through at no cost.

``facts`` (agent): one visit at a time, each of its packets (``cut.packets``) cut into chunks of at most 12
pages (``facts.reading.chunks``). Per chunk, in the old route's order (``facts.visit``):

1. the facts run (key ``facts:<vid>:<packet>.<chunk>``, brief ``facts``), its pages as ``inputs/pages.txt``.
   A run that left no usable answer runs once more under ``:again`` (``visit_runs``); when every row it
   returned named a page the chunk does not show, it runs once more with the old route's note added
   (``:reread``), and that answer stands;
2. the gap run on the chunk's pages and the rows found (key ``gap:<vid>:<packet>.<chunk>``, brief ``gap``).
   It only adds rows, so one that leaves no usable answer twice adds none and is listed in the result's
   ``empty``; a facts run that does is not (no rows is a real ending, the no-row rules').

``merge`` (code): each visit's rows, every fact once (``facts.visit.visit_rows``), numbered R1, R2, ... A
visit with no row follows the old rule (``facts.visit.no_row``): rows were dropped, the job goes to help
naming the visit; a page carries care, the visit goes to the old route's prose writer at ``write``
(``visit_prose``); otherwise its pages hold no medical fact, and the review notes list it.
"""

from __future__ import annotations

import json
import re
from dataclasses import asdict
from typing import Any

from packs.law_ca.chronology import common
from packs.law_ca.chronology.cut import kinds
from packs.law_ca.chronology.facts import briefs as FB, reading as RD, visit as FV
from packs.law_ca.chronology.facts.rows import Row
from packs.law_ca.chronology.visit_runs import Failed, Runs
from packs.law_ca.chronology.visit_steps import passing
from workrunner.api import Ctx, Done, NeedHelp, Outcome, Retry


def packets_of(ctx: Ctx, cut: dict[str, Any]) -> dict[str, list[str]]:
    return json.loads(ctx.kept(cut["packets"]))


def _chunk(runs: Runs, key: str, k: int, text: str, version: str) -> dict[str, Any]:
    """One chunk's facts run, its one ``:reread`` when every row was dropped, and its gap run."""
    facts = runs.run(f"facts:{key}", common.brief("facts", version), [runs.text_input("pages.txt", text)],
                     "rows.json", common.FACTS_CEILING_MICROS, valid=RD.valid)  # fmt: skip
    if FV.again(facts, text):
        again = text + FV.AGAIN_NOTE
        facts = runs.run(f"facts:{key}:reread", common.brief("facts", version), [runs.text_input("pages.txt", again)],
                         "rows.json", common.FACTS_CEILING_MICROS, valid=RD.valid)  # fmt: skip
    gap_in = FV.gap_input(text, facts, k)
    gap = runs.run(f"gap:{key}", FB.gap(version), [runs.text_input("pages.txt", gap_in)], "rows.json",
                   common.FACTS_CEILING_MICROS, valid=RD.valid, proposes=True)  # fmt: skip
    return {"facts": facts, "gap": gap if gap is not None else RD.valid({"rows": []})}


def facts_step(ctx: Ctx) -> Outcome:
    if (passed := passing(ctx)) is not None:
        return passed
    planned, cut = ctx.result_of("pages"), ctx.result_of("visits")
    runs = Runs(ctx, planned["briefs"])
    packets = packets_of(ctx, cut)
    replies: dict[str, list[list[dict[str, Any]]]] = {}
    try:
        for v in cut["visits"]:
            if ctx.should_pause():
                return Retry()
            replies[v["vid"]] = [
                [
                    _chunk(runs, f"{v['vid']}:{p}.{c}", c + 1, text, planned["briefs"])
                    for c, text in enumerate(RD.chunks(packet))
                ]
                for p, packet in enumerate(packets[v["vid"]])
            ]
    except Failed as exc:
        return NeedHelp("work_failed", tried=f"{exc.key}: {exc.why}")
    kept = common.keep_json(ctx, "facts.json", replies)
    done = {"method": common.VISIT_FACTS, "replies": common.ref(kept, "facts.json"), "again": runs.again}
    done["empty"] = runs.empty
    return Done({**done, "usage_micros": runs.spent})


def care_on(packet: str) -> bool:
    """A page of the packet carries care (the old route's ``care_on``: a care heading or sentence, a drug or a
    labelled value); the packet's own header lines are not read. A bare "cc" heading alone is a cover sheet's
    carbon-copy line, counted only beside a second care signal."""
    body = "\n".join(x for x in packet.splitlines() if not x.startswith("[visit ") and not RD.headers(x))
    if kinds.blocks(body):
        return True
    hits = {m.group(0).strip().lower() for m in kinds.CARE.finditer(body)}
    return len(hits) > 1 or any(not re.match(r"cc\s*(?::|$)", h) for h in hits)


def row_json(r: Row) -> dict[str, Any]:
    return {**asdict(r), "cites": [list(c) for c in r.cites]}


def row_of(raw: dict[str, Any]) -> Row:
    return Row(**{**raw, "cites": tuple(tuple(c) for c in raw["cites"])})


def _visit(packets: list[str], replies: list[list[dict[str, Any]]]) -> tuple[list[Row], dict[str, int], str | None]:
    got = []
    for p, (packet, chunks) in enumerate(zip(packets, replies, strict=True)):
        texts = RD.chunks(packet)
        made = [FV.Chunk(t, c["facts"], c["gap"]) for t, c in zip(texts, chunks, strict=True)]
        got.append(FV.packet_rows(packet, made, f"p{p}"))
    rows, stats = FV.visit_rows(got)
    ending = None if rows else FV.no_row(stats["unparsed"], any(care_on(t) for t in packets))
    return rows, stats, ending


def merge_step(ctx: Ctx) -> Outcome:
    if (passed := passing(ctx)) is not None:
        return passed
    cut, read = ctx.result_of("visits"), ctx.result_of("facts")
    packets, replies = packets_of(ctx, cut), json.loads(ctx.kept(read["replies"]))
    merged: dict[str, list[dict[str, Any]]] = {}
    no_row: list[dict[str, Any]] = []
    stats: dict[str, dict[str, int]] = {}
    for v in cut["visits"]:
        rows, stats[v["vid"]], ending = _visit(packets[v["vid"]], replies[v["vid"]])
        if ending == FV.HELD:
            where = f"visit {v['vid']} ({v['date'] or 'no date'}, {v['facility'] or 'no facility'})"
            return NeedHelp("work_failed", tried=f"{where}: every row its reading returned was unusable")
        if ending is not None:
            no_row.append({"vid": v["vid"], "why": ending, "pages": v["pages"]})
            continue
        merged[v["vid"]] = [row_json(r) for r in rows]
    kept = common.keep_json(ctx, "rows.json", merged)
    done = {"method": common.VISIT_FACTS, "rows": common.ref(kept, "rows.json"), "no_row": no_row}
    return Done({**done, "stats": stats})
