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
from typing import Any

from packs.law_ca.chronology import common, repeats
from packs.law_ca.chronology.facts import reading as RD, write as FW
from packs.law_ca.chronology.facts.numbers import CITES, cite_text, in_pool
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


def fact_chunks(packets: list[str]) -> list[tuple[str, str]]:
    """(``<packet>.<chunk>``, the chunk's text) for every chunk the fact reading read, in its order."""
    return [(f"{p}.{c}", text) for p, packet in enumerate(packets) for c, text in enumerate(RD.chunks(packet))]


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


def judged(raw: Any, shown: dict[tuple[str, int], str], headings: set[str], hd: FW.Headings) -> tuple[str, Any]:
    """One proposed addition: ("kept", (heading, text, file, pages)) or ("dropped_<why>", None). `shown` is each
    page the chunk showed with its text there (``facts.reading.page_texts``)."""
    pages = raw.get("p") if isinstance(raw, dict) else None
    if not isinstance(raw, dict) or not isinstance(raw.get("file"), str) or not isinstance(pages, list):
        return "dropped_page", None
    cited = tuple(dict.fromkeys((raw["file"], p) for p in pages if type(p) is int))
    text = " ".join(str(raw.get("text") or "").split())
    if not cited or len(cited) != len(pages) or not set(cited) <= set(shown) or not text:
        return "dropped_page", None
    heading = hd.canon_heading(str(raw.get("heading") or ""))
    if heading is None or heading not in headings:
        return "dropped_heading", None  # not an existing heading of the entry
    printed = set().union(*(PR.key_pool(shown[c]) for c in cited))
    if not all(in_pool(k, printed) for k in PR.number_keys(text)):
        return "dropped_number", None  # the whole addition: never sent back, never held
    return "kept", (heading, text, raw["file"], tuple(p for _, p in cited))


def inserted(entry: str, kept: list[Kept], hd: FW.Headings) -> str:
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


#: A repair the bar's measure asks for (measure.py): its runs' key, and the facts two readers found missing.
Missed = tuple[str, dict[tuple[str, int], list[str]]]


def revise_entry(runs: Runs, vid: str, rows: list[Row], entry: str, hd: FW.Headings, packets: list[str], missed: Missed | None = None) -> tuple[str, dict[str, int], list[tuple[str, int]]]:  # fmt: skip
    """One entry's chunks run, its additions judged, the kept ones inserted; the entry, its counts and the pages
    its inserted additions cite. ``missed``: the bar's repair (its key prefix, and each page's facts two readers
    found the entry lacks): only the chunks showing such a page run, under brief ``revise_bar``, given the facts
    as ``missed.txt``; code judges every addition exactly as it judges the reviser's."""
    counts = dict.fromkeys(COUNTS, 0)
    keep: list[Kept] = []
    prefix, facts = missed if missed is not None else ("revise", {})
    brief = common.brief("revise_bar" if missed is not None else "revise", runs.version)
    headings = {h for s, _ in _sections(entry, hd)[1] if (h := hd.canon_heading(s)) is not None}
    for name, chunk in fact_chunks(packets):
        mine = [f"{file} p.{p}: {fact}" for (file, p), fs in facts.items() if (file, p) in RD.page_texts(chunk) for fact in fs]  # fmt: skip
        if missed is not None and not mine:
            continue
        reads = [runs.text_input("entry.txt", entry_text(entry, hd)), runs.text_input("rows.txt", rows_text(rows)),
                 runs.text_input("pages.txt", chunk)]  # fmt: skip
        if mine:
            reads.append(runs.text_input("missed.txt", "\n".join(mine) + "\n"))
        got_all = runs.run(f"{prefix}:{vid}:{name}", brief, reads, ANSWER, common.VISIT_WRITE_CEILING_MICROS,
                           valid=_valid, proposes=True)  # fmt: skip
        counts["empty"] += got_all is None
        for raw in got_all or []:
            counts["proposed"] += 1
            why, got = judged(raw, RD.page_texts(chunk), headings, hd)
            counts[why] += 1
            if got is not None and got not in keep:
                keep.append(got)
    out = repeats.entry_without_repeats(inserted(entry, keep, hd))[0] if keep else entry
    went_in = [k for k in keep if k[1] in out]  # a duplicate of a paragraph goes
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
    runs = Runs(ctx, planned["briefs"])
    rows_of = {vid: [row_of(r) for r in rs] for vid, rs in json.loads(ctx.kept(merged["rows"])).items()}
    packets = packets_of(ctx, cut)
    hd = FW.Headings(tuple(written["form"]["headings"]))
    final, counts, added = dict(written["entry_texts"]), {}, {}
    try:
        for vid, text in written["entry_texts"].items():
            if not rows_of.get(vid):
                continue  # a prose entry: copy B revised only entries written from rows
            if ctx.should_pause():
                return Retry()
            final[vid], counts[vid], added[vid] = revise_entry(runs, vid, rows_of[vid], text, hd, packets[vid])
    except Failed as exc:
        return NeedHelp("work_failed", tried=f"{exc.key}: {exc.why}")
    total = {k: sum(c[k] for c in counts.values()) for k in COUNTS}
    return Done(
        {**written, "entry_texts": final, "entries": _cited(written["entries"], added), "additions": counts}
        | {"additions_total": total, "usage_micros": runs.spent}
    )
