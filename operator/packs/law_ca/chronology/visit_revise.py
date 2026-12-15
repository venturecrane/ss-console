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

* the number check, in the page check's reading (``pagecheck.reading``, as ``pagecheck.rules`` reads a
  paragraph against its pages): every number an addition states must be among the numbers of the pages it
  cites, each page's text as the CHUNK showed it (a page another visit shares vouches only with this visit's
  lines). If one is not, the WHOLE addition is dropped, never sent back and never held. An addition citing a
  page its chunk did not show, or under a heading that is not an existing heading of the entry, is dropped the
  same way;
* each kept addition is inserted after the last paragraph under its heading, cited to its file and pages by
  code as every citation is, and its pages join the entry's cites, so the Source cell names them;
* duplicates are removed: an addition proposed twice is inserted once, and a paragraph an earlier one already
  holds goes (``repeats``).

The reviser only proposes: a chunk whose run leaves no usable answer twice proposes nothing, is counted
(``empty``) and the step goes on. The step's result counts, per visit and in all: proposed, dropped (and why),
kept, inserted and empty runs.
"""

from __future__ import annotations

import json
from collections.abc import Callable
from typing import Any

from packs.law_ca.chronology import common, entry_parts as EP, repeats
from packs.law_ca.chronology.facts import packet as PK, write as FW
from packs.law_ca.chronology.facts.numbers import in_pool
from packs.law_ca.chronology.pagecheck import reading as PR
from packs.law_ca.chronology.facts.rows import Row
from packs.law_ca.chronology.visit_facts import packets_of, row_of
from packs.law_ca.chronology.visit_runs import Failed, Runs
from workrunner.api import Ctx, Done, NeedHelp, Outcome, Retry

ANSWER = "additions.json"
COUNTS: tuple[str, ...] = ("proposed", "dropped_number", "dropped_page", "dropped_heading", "kept", "inserted", "empty")
Kept = tuple[str, str, str, tuple[int, ...]]


def rows_text(rows: list[Row]) -> str:
    """The whole row list, one ``R<n>: fact`` line each."""
    return "\n".join(f"{r.id}: {r.fact}" for r in rows) + "\n"


def fact_chunks(packets: list[Any]) -> list[tuple[str, PK.AnyChunk]]:
    """(``<packet>.<chunk>``, the chunk) for every chunk the fact reading read, in its order; a packet a job kept
    as a text is read by the old reader (``facts.packet.Legacy``)."""
    return [(f"{p}.{c}", chunk) for p, packet in enumerate(map(PK.view_packet, packets))
            for c, chunk in enumerate(packet.chunks())]  # fmt: skip


def _valid(data: Any, _attempt: int) -> list[Any] | None:
    got = data.get("additions") if isinstance(data, dict) else None
    return got if isinstance(got, list) else None


def entry_text(entry: EP.Parts) -> str:
    """The entry as the reviser reads it: its headings and paragraphs, with no citation and no date or facility
    line (code writes those)."""
    out = []
    for sec in entry.sections:
        out += [sec.heading, *(p.words() for p in sec.paras)]
    return "\n\n".join(out) + "\n"


def judged(raw: Any, shown: dict[tuple[str, int], str], headings: set[str], hd: FW.Headings,
           resolve: Callable[[Any], tuple[str, str] | None] | None = None) -> tuple[str, Any]:  # fmt: skip
    """One proposed addition: ("kept", (heading, text, file, pages)) or ("dropped_<why>", None). `shown` is each
    page the chunk showed with its text there; `resolve` names the addition's file as one of the chunk's own
    (``facts.packet.Chunk.resolve``)."""
    pages = raw.get("p") if isinstance(raw, dict) else None
    if not isinstance(raw, dict) or not isinstance(raw.get("file"), str) or not isinstance(pages, list):
        return "dropped_page", None
    named = resolve(raw["file"]) if resolve is not None else None
    file = named[1] if named is not None else raw["file"]
    cited = tuple(dict.fromkeys((file, p) for p in pages if type(p) is int))
    text = " ".join(str(raw.get("text") or "").split())
    if not cited or len(cited) != len(pages) or not set(cited) <= set(shown) or not text:
        return "dropped_page", None
    heading = hd.canon_heading(str(raw.get("heading") or ""))
    if heading is None or heading not in headings:
        return "dropped_heading", None  # not an existing heading of the entry
    printed = set().union(*(PR.key_pool(shown[c]) for c in cited))
    if not all(in_pool(k, printed) for k in PR.number_keys(text)):
        return "dropped_number", None  # the whole addition: never sent back, never held
    return "kept", (heading, text, file, tuple(p for _, p in cited))


def inserted(entry: EP.Parts, kept: list[Kept], hd: FW.Headings) -> EP.Parts:
    """The entry with each kept addition after the last paragraph under its heading, each cited to its file and
    pages by code."""
    sections = [EP.Section(s.heading, list(s.paras), s.block) for s in entry.sections]
    for heading, text, file, pages in kept:
        at = next(s for s in sections if hd.canon_heading(s.heading) == heading)
        at.paras.append(EP.code_para(text, {(file, p) for p in pages}))
    return EP.Parts(entry.date, entry.facility, sections, entry.head)


#: A repair the bar's measure asks for (measure.py): its runs' key, and the facts two readers found missing.
Missed = tuple[str, dict[tuple[str, int], list[str]]]


def _brief(runs: Runs, missed: Missed | None) -> str:
    return common.brief("revise_bar" if missed is not None else "revise", runs.version)


def entry_runs(runs: Runs, vid: str, rows: list[Row], entry: EP.Parts, packets: list[Any], missed: Missed | None = None) -> list[tuple[str, list[Any], PK.AnyChunk]]:  # fmt: skip
    """(key, inputs, chunk) of every run one entry's revision makes, in order: every chunk of the visit, or for the
    bar's repair only the chunks showing a missed page. Each run's inputs depend only on the entry as it was given,
    so the whole list is known before the first run answers (the firm's batch asks it at once)."""
    prefix, facts = missed if missed is not None else ("revise", {})
    out = []
    for name, chunk in fact_chunks(packets):
        shown = chunk.page_texts()
        mine = [f"{file} p.{p}: {fact}" for (file, p), fs in facts.items() if (file, p) in shown for fact in fs]
        if missed is not None and not mine:
            continue
        reads = [runs.text_input("entry.txt", entry_text(entry)), runs.text_input("rows.txt", rows_text(rows)),
                 runs.text_input("pages.txt", chunk.text)]  # fmt: skip
        if mine:
            reads.append(runs.text_input("missed.txt", "\n".join(mine) + "\n"))
        out.append((f"{prefix}:{vid}:{name}", reads, chunk))
    return out


def prefetch(runs: Runs, todo: list[tuple[str, list[Row], EP.Parts, list[Any]]], missed: dict[str, Missed] | None = None) -> None:  # fmt: skip
    """The firm's half-price batch, when it batches revision (``revise``): every run of every entry in ``todo``
    ((vid, rows, entry, packets)) asked at once; ``revise_entry`` then replays each. ``missed``: the bar's repair,
    by visit."""
    if not runs.batches("revise"):
        return
    asks = []
    for vid, rows, entry, packets in todo:
        m = missed.get(vid) if missed is not None else None
        brief = _brief(runs, m)
        for key, reads, _chunk in entry_runs(runs, vid, rows, entry, packets, m):
            asks += runs.asked(key, brief, reads, ANSWER)
    runs.prefetch(asks)


def revise_entry(runs: Runs, vid: str, rows: list[Row], entry: EP.Parts, hd: FW.Headings, packets: list[Any], missed: Missed | None = None) -> tuple[EP.Parts, dict[str, int], list[tuple[str, int]]]:  # fmt: skip
    """One entry's chunks run, its additions judged, the kept ones inserted; the entry, its counts and the pages
    its inserted additions cite. ``missed``: the bar's repair (its key prefix, and each page's facts two readers
    found the entry lacks): only the chunks showing such a page run, under brief ``revise_bar``, given the facts
    as ``missed.txt``; code judges every addition exactly as it judges the reviser's."""
    counts = dict.fromkeys(COUNTS, 0)
    keep: list[Kept] = []
    brief = _brief(runs, missed)
    headings = {h for s in entry.sections if (h := hd.canon_heading(s.heading)) is not None}
    for key, reads, chunk in entry_runs(runs, vid, rows, entry, packets, missed):
        got_all = runs.run(key, brief, reads, ANSWER, common.VISIT_WRITE_CEILING_MICROS, valid=_valid, proposes=True)
        counts["empty"] += got_all is None
        shown = chunk.page_texts()
        for raw in got_all or []:
            counts["proposed"] += 1
            why, got = judged(raw, shown, headings, hd, chunk.resolve)
            counts[why] += 1
            if got is not None and got not in keep:
                keep.append(got)
    out = repeats.parts_without_repeats(inserted(entry, keep, hd))[0] if keep else entry
    shown = EP.render(out)
    went_in = [k for k in keep if k[1] in shown]  # a duplicate of a paragraph goes
    counts["inserted"] = len(went_in)
    return out, counts, list(dict.fromkeys((f, p) for _, _, f, ps in went_in for p in ps))


def _cited(entries: list[dict[str, Any]], added: dict[str, list[tuple[str, int]]]) -> list[dict[str, Any]]:
    """The entries with each inserted addition's pages among their cites, for the Source cell."""
    out = []
    for e in entries:
        have = [(c["file"], c["page"]) for c in e["cites"]]
        more = [{"file": f, "page": p} for f, p in added.get(e["id"], []) if (f, p) not in have]
        out.append({**e, "cites": [*e["cites"], *more]} if more else e)
    return out


def revise_step(ctx: Ctx) -> Outcome:
    planned, cut, merged, written = (ctx.result_of(s) for s in ("pages", "visits", "merge", "write"))
    runs = Runs.of(ctx, planned)
    rows_of = {vid: [row_of(r) for r in rs] for vid, rs in json.loads(ctx.kept(merged["rows"])).items()}
    packets = packets_of(ctx, cut)
    hd = FW.Headings(tuple(written["form"]["headings"]))
    parts = EP.of_result(written, hd, EP.names_of(cut["visits"]))
    final, counts, added = dict(written["entry_texts"]), {}, {}
    try:
        todo = [vid for vid in written["entry_texts"] if rows_of.get(vid)]
        prefetch(runs, [(vid, rows_of[vid], parts[vid], packets[vid]) for vid in todo])
        for vid in written["entry_texts"]:
            if not rows_of.get(vid):
                continue  # a prose entry: copy B revised only entries written from rows
            if ctx.should_pause():
                return Retry()
            parts[vid], counts[vid], added[vid] = revise_entry(runs, vid, rows_of[vid], parts[vid], hd, packets[vid])
            final[vid] = EP.render(parts[vid])
    except Failed as exc:
        return NeedHelp("work_failed", tried=f"{exc.key}: {exc.why}")
    total = {k: sum(c[k] for c in counts.values()) for k in COUNTS}
    return Done(
        {
            **written,
            "entry_texts": final,
            "entry_parts": EP.as_json(parts),
            "entries": _cited(written["entries"], added),
            "additions": counts,
        }
        | {"additions_total": total, "usage_micros": runs.spent}
    )
