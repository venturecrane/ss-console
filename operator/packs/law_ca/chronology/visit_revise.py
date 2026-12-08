"""The visit-facts method's reviser: each entry written from rows read once more against its visit's kept pages,
the printed facts it lacks PROPOSED, and code adding the ones it can verify. The ``revise`` step runs it for a
job of that method; any other passes at no cost.

MEASURED (the workspace's copy B, 2026-12-07): on a firm's five keyed visits (516 key facts) the reviser took
the method from 1.16% of key facts missing to 0.58% (0.23% wrong), and a delivered chronology from 7.4% to
0.36%. This step follows copy B exactly.

THE WORDS. ``revise_v4.txt`` is the measured reviser's system text word for word, only its input and output
lines adapted to the run model (the files under ``inputs/`` and the Write tool), as the fact reading's brief was.

THE RUNS. For each entry written from rows (a prose entry has none and is not revised, as in copy B), the
reviser reads exactly the chunks the fact reading read: each of the visit's packets cut by ``facts.reading.chunks``
(at most 12 pages a chunk, the same boundaries), each chunk's text as the facts run was given it. So a page read
from its picture is shown as its transcription like any kept page, and only a set-aside print stays out (no
packet holds one). One run per chunk (key ``revise:<vid>:<packet>.<chunk>``, the facts run's own name, brief
``revise``), run once more under ``:again`` when it leaves no answer or one that does not parse. Copy B sent up
to three chunks to one call, one answer per chunk; here each chunk is its own run, with the same three inputs
and the same answer, so a chunk is read exactly as it was. Its inputs: ``entry.txt`` (the writer's entry, its
headings and paragraphs, no citation), ``rows.txt`` (the whole row list, one ``R<n>: fact`` line each) and
``pages.txt`` (the chunk). Its answer, ``additions.json``: ``{"additions": [{"heading", "text", "file", "p":
[pages]}]}``. It only proposes.

CODE, after every chunk of the visit:

* the number check: every number an addition states must be printed on a page it cites; if one is not, the
  WHOLE addition is dropped, never sent back and never held. An addition citing a page its chunk did not
  show, or under a heading that is not an existing heading of the entry, is dropped the same way;
* each kept addition is inserted after the last paragraph under its heading, cited to its file and pages by
  code as every citation is;
* duplicates are removed: an addition proposed twice is inserted once, and a paragraph an earlier one already
  holds goes (``repeats``).

The step's result counts, per visit and in all: proposed, dropped (and why), kept and inserted.
"""

from __future__ import annotations

import json
from typing import Any

from packs.law_ca.chronology import common, repeats
from packs.law_ca.chronology.facts import reading as RD, write as FW
from packs.law_ca.chronology.facts.numbers import CITES, cite_text, number_keys
from packs.law_ca.chronology.pagecheck import reading as PR
from packs.law_ca.chronology.facts.rows import Row
from packs.law_ca.chronology.visit_facts import packets_of, row_of
from packs.law_ca.chronology.visit_runs import Failed, Runs
from packs.law_ca.chronology.visit_steps import passing, texts_of
from workrunner.api import Ctx, Done, NeedHelp, Outcome, Retry

ANSWER = "additions.json"
COUNTS: tuple[str, ...] = ("proposed", "dropped_number", "dropped_page", "dropped_heading", "kept", "inserted")


def rows_text(rows: list[Row]) -> str:
    """The whole row list, one ``R<n>: fact`` line each."""
    return "\n".join(f"{r.id}: {r.fact}" for r in rows) + "\n"


def fact_chunks(packets: list[str]) -> list[tuple[str, str]]:
    """(``<packet>.<chunk>``, the chunk's text) for every chunk the fact reading read, in its order."""
    return [(f"{p}.{c}", text) for p, packet in enumerate(packets) for c, text in enumerate(RD.chunks(packet))]


def shown(chunk: str) -> set[tuple[str, int]]:
    """The (file, page) marks a chunk shows."""
    return {(file, p) for file, ps in RD.pages(chunk).items() for p in ps}


def _valid(data: Any, _attempt: int) -> list[Any] | None:
    got = data.get("additions") if isinstance(data, dict) else None
    return got if isinstance(got, list) else None


def _sections(entry: str, hd: FW.Headings) -> tuple[list[str], list[tuple[str, list[str]]]]:
    """(the date and facility, [(heading, paragraphs)]) of an entry in the house form (``facts.write.entry``)."""
    blocks = entry.split("\n\n")
    head = blocks[0].splitlines()
    date, line2 = head[0], head[1] if len(head) > 1 else ""
    facility, _, first = line2.partition("|")
    sections: list[tuple[str, list[str]]] = [(first.strip(), [])]
    for block in blocks[1:]:
        if "\n" not in block.strip() and hd.canon_heading(block) is not None:
            sections.append((block.strip(), []))
        else:
            sections[-1][1].append(block)
    return [date, facility.strip()], sections


def entry_text(entry: str, hd: FW.Headings) -> str:
    """The entry as the reviser reads it: its headings and paragraphs, with no citation and no date or facility
    line (code writes those)."""
    out = []
    for heading, paras in _sections(entry, hd)[1]:
        out += [heading, *(" ".join(CITES.sub(" ", x).split()) for x in paras)]
    return "\n\n".join(out) + "\n"


def judged(raw: Any, shown: set[tuple[str, int]], texts: dict[str, str], headings: set[str], hd: FW.Headings) -> tuple[str, Any]:  # fmt: skip
    """One proposed addition: ("kept", (heading, text, file, pages)) or ("dropped_<why>", None)."""
    pages = raw.get("p") if isinstance(raw, dict) else None
    if not isinstance(raw, dict) or not isinstance(raw.get("file"), str) or not isinstance(pages, list):
        return "dropped_page", None
    cited = tuple(dict.fromkeys((raw["file"], p) for p in pages if type(p) is int))
    text = " ".join(str(raw.get("text") or "").split())
    if not cited or len(cited) != len(pages) or not set(cited) <= shown or not text:
        return "dropped_page", None
    heading = hd.canon_heading(str(raw.get("heading") or ""))
    if heading is None or heading not in headings:
        return "dropped_heading", None  # not an existing heading of the entry
    printed = set().union(*(set(PR.number_keys(texts.get(f"{f}#{p}", ""))) for f, p in cited))
    if not set(number_keys(text)) <= printed:
        return "dropped_number", None  # the whole addition: never sent back, never held
    return "kept", (heading, text, raw["file"], tuple(p for _, p in cited))


def inserted(entry: str, kept: list[tuple[str, str, str, tuple[int, ...]]], hd: FW.Headings) -> str:
    """The entry with each kept addition after the last paragraph under its heading, each cited to its file and
    pages by code."""
    (date, facility), sections = _sections(entry, hd)
    for heading, text, file, pages in kept:
        at = next(s for s in sections if hd.canon_heading(s[0]) == heading)
        at[1].append(f"{text} {cite_text({(file, p) for p in pages})}")
    out = [f"{date}\n{facility} | {sections[0][0]}", *sections[0][1]]
    for heading, paras in sections[1:]:
        out += [heading, *paras]
    return "\n\n".join(out)


def revise_entry(runs: Runs, vid: str, rows: list[Row], entry: str, texts: dict[str, str], hd: FW.Headings, packets: list[str]) -> tuple[str, dict[str, int]]:  # fmt: skip
    """One entry's chunks run, its additions judged, the kept ones inserted; the entry and its counts."""
    counts = dict.fromkeys(COUNTS, 0)
    keep: list[tuple[str, str, str, tuple[int, ...]]] = []
    brief = common.brief("revise", runs.version)
    headings = {h for s, _ in _sections(entry, hd)[1] if (h := hd.canon_heading(s)) is not None}
    for name, chunk in fact_chunks(packets):
        reads = [runs.text_input("entry.txt", entry_text(entry, hd)), runs.text_input("rows.txt", rows_text(rows)),
                 runs.text_input("pages.txt", chunk)]  # fmt: skip
        for raw in runs.run(f"revise:{vid}:{name}", brief, reads, ANSWER, common.VISIT_WRITE_CEILING_MICROS,
                            valid=_valid):  # fmt: skip
            counts["proposed"] += 1
            why, got = judged(raw, shown(chunk), texts, headings, hd)
            counts[why] += 1
            if got is not None and got not in keep:
                keep.append(got)
    out = repeats.entry_without_repeats(inserted(entry, keep, hd))[0] if keep else entry
    counts["inserted"] = sum(1 for _, text, _, _ in keep if text in out)  # a duplicate of a paragraph goes
    return out, counts


def revise_step(ctx: Ctx) -> Outcome:
    if (passed := passing(ctx)) is not None:
        return passed
    planned, cut, merged, written = (ctx.result_of(s) for s in ("pages", "visits", "merge", "write"))
    labelled = ctx.result_of("labels")
    runs = Runs(ctx, planned["briefs"])
    rows_of = {vid: [row_of(r) for r in rs] for vid, rs in json.loads(ctx.kept(merged["rows"])).items()}
    texts, packets = texts_of(ctx, labelled), packets_of(ctx, cut)
    hd = FW.Headings(tuple(written["form"]["headings"]))
    final, counts = dict(written["entry_texts"]), {}
    try:
        for vid, text in written["entry_texts"].items():
            if not rows_of.get(vid):
                continue  # a prose entry: copy B revised only entries written from rows
            if ctx.should_pause():
                return Retry()
            final[vid], counts[vid] = revise_entry(runs, vid, rows_of[vid], text, texts, hd, packets[vid])
    except Failed as exc:
        return NeedHelp("work_failed", tried=f"{exc.key}: {exc.why}")
    total = {k: sum(c[k] for c in counts.values()) for k in COUNTS}
    return Done(
        {**written, "entry_texts": final, "additions": counts, "additions_total": total, "usage_micros": runs.spent}
    )
