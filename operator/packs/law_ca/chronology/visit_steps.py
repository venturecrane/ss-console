"""The visit-facts method's first two steps: every page of the client's labelled, then cut into visits by code.

Both run only for a job planned with the ``visit_facts`` method (common.method); a job of any other method
passes through them at no cost, holding only its method, and reads nothing.

``labels`` (agent), over the pages ``whose`` gave the client, in file and page order:

1. A page with no text layer is transcribed first, about TRANSCRIBE pictures a run (key ``transcribe:<n>``,
   brief ``transcribe``: the old route's transcription words), as the old route did before labelling: the
   cut and the fact reader read text. A page whose run left it out reads as ``[page transcription failed]``
   and keys nothing; a reply that does not say ``handwriting: no`` marks the page handwritten, as the old
   route did (a model that drops the field was not asked an optional question).
2. Every record page (a billing or non-record page is never labelled: the cut leaves it residual whole) is
   labelled, BATCH consecutive record pages of one file a run (key ``labels:<n>``, brief ``labels``: the old
   route's ``visit-label-system.md``), its pages as ``inputs/pages.txt`` in the old route's form. A reply
   that is not the label shape labels nothing (the old route's ``Invalid``): those pages are cut by their own
   heading lines and page titles alone.

The page texts are kept once (``texts.json``) and the labels are the result, ``{file#page: row}``: exactly
what ``cut.visits`` takes. The pages whose transcription failed are listed (``failed_pages``) for the notes.

``visits`` (code) is the cut (``cut.cut_records``): the client's visits, each with its pages and its packet,
then the runs of undated care pages no visit took, each a visit with no date; and the residual pages: each
page no visit holds whole, with why ("billing", "nonrecord", "undated"), and each page some of whose lines no
visit holds ("partial"). ``left_out`` gives the review notes every one but a billing page (the bills are read
for the worksheet), and every page whose transcription failed.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from packs.law_ca.chronology import common, pages
from packs.law_ca.chronology import cut as CUT
from packs.law_ca.chronology.cut import signals as CS
from packs.law_ca.chronology.visit_runs import Failed, Runs
from workrunner.api import Ctx, Done, NeedHelp, Outcome, Retry

#: Pictures per transcription run; record pages per label run (the old route's ``labels.BATCH``).
TRANSCRIBE, BATCH = 20, 10
FAILED_PAGE = "[page transcription failed]"
HANDWRITTEN = "[handwritten]"


def _matter(ctx: Ctx) -> dict[str, Any]:
    return {"matter": ctx.inputs()["matter"]}


def passing(ctx: Ctx) -> Outcome | None:
    """Done holding only the method for a job not planned with visit_facts; None for one that is."""
    method = common.method(ctx.result_of("pages"))
    return None if method == common.VISIT_FACTS else Done({"method": method})


def client_pages(planned: dict[str, Any], held: dict[str, Any]) -> list[pages.Page]:
    """The pages ``whose`` gave the client, in file and page order."""
    mine = {k for k, v in held["verdicts"].items() if v["verdict"] == "client"}
    return [p for f in planned["files"] for p in map(pages.from_json, f["pages"]) if p.key in mine]


def _transcribed(raw: dict[str, Any]) -> str:
    text = str(raw.get("text") or "")
    return text if str(raw.get("handwriting") or "").strip().lower() == "no" else f"{HANDWRITTEN}\n{text}"


def _valid_transcripts(data: Any, _attempt: int) -> dict[str, str] | None:
    got = data.get("pages") if isinstance(data, dict) else None
    if not isinstance(got, list):
        return None
    out = {}
    for p in got:
        if isinstance(p, dict) and isinstance(p.get("file"), str) and type(p.get("page")) is int:
            out[pages.key(p["file"], p["page"])] = _transcribed(p)
    return out


def _transcribe(ctx: Ctx, runs: Runs, folder: Path, images: list[pages.Page]) -> dict[str, str]:
    brief = common.brief("transcribe", runs.version)
    out: dict[str, str] = {}
    for n, g in enumerate(range(0, len(images), TRANSCRIBE)):
        group = images[g : g + TRANSCRIBE]
        refs, listed = [], []
        for i, page in enumerate(group):
            data, suffix = pages.picture(ctx, folder, page)
            refs.append(common.ref(dict(ctx.keep(f"images/{i:05d}{suffix}", data))))
            listed.append({"file": page.file, "page": page.page, "image": refs[-1]["name"]})
        reads = [common.ref(common.keep_json(ctx, "pages.json", listed), "pages.json"), *refs]
        got = runs.run(f"transcribe:{n}", brief, reads, "transcripts.json", common.TRANSCRIBE_CEILING_MICROS,
                       valid=_valid_transcripts)  # fmt: skip
        out |= {p.key: got.get(p.key, FAILED_PAGE) for p in group}
    return out


def _batches(record: list[pages.Page]) -> list[list[pages.Page]]:
    """BATCH consecutive record pages of one file a run (pages between them may be billing pages)."""
    out: list[list[pages.Page]] = []
    for page in record:
        if out and out[-1][0].file == page.file and len(out[-1]) < BATCH:
            out[-1].append(page)
        else:
            out.append([page])
    return out


def render(batch: list[pages.Page], texts: dict[str, str]) -> str:
    """One label run's pages in the old route's form: the file header and each page under its mark."""
    head = f"=== FILE: {batch[0].file} (fileId {batch[0].file}) ===\n"
    return head + "".join(f"[p.{p.page}]\n{texts[p.key].strip()}\n" for p in batch)


def _valid_labels(data: Any, _attempt: int) -> dict[int, dict[str, Any]] | None:
    rows = data.get("pages") if isinstance(data, dict) else None
    if not isinstance(rows, list):
        return None
    out: dict[int, dict[str, Any]] = {}
    for row in rows:
        if isinstance(row, dict) and type(row.get("page")) is int:
            out.setdefault(row["page"], row)
    return out


def _label(ctx: Ctx, runs: Runs, mine: list[pages.Page], texts: dict[str, str]) -> dict[str, dict[str, Any]]:
    record = [p for p in mine if not CS.residual_page(texts[p.key], ())]
    brief = common.brief("labels", runs.version)
    out: dict[str, dict[str, Any]] = {}
    for n, batch in enumerate(_batches(record)):
        if ctx.should_pause():
            raise _Pause
        reads = [runs.text_input("pages.txt", render(batch, texts))]
        try:
            got = runs.run(f"labels:{n}", brief, reads, "labels.json", common.LABEL_CEILING_MICROS,
                           valid=_valid_labels)  # fmt: skip
        except Failed as exc:
            if exc.why.startswith("no usable"):
                continue  # labels nothing: these pages are cut by their own heading lines, as the old route
            raise
        out |= {p.key: got[p.page] for p in batch if p.page in got}
    return out


class _Pause(Exception):
    """The runner asked the step to pause between runs."""


def labels_step(ctx: Ctx) -> Outcome:
    if (passed := passing(ctx)) is not None:
        return passed
    planned = ctx.result_of("pages")
    mine = client_pages(planned, ctx.result_of("whose"))
    folder = Path(str(ctx.read("records", _matter(ctx))["path"]))
    runs = Runs(ctx, planned["briefs"])
    texts = {p.key: pages.text(folder, p) for p in mine if p.has_text}
    try:
        texts |= _transcribe(ctx, runs, folder, [p for p in mine if not p.has_text])
        labels = _label(ctx, runs, mine, texts)
    except _Pause:
        return Retry()
    except Failed as exc:
        return NeedHelp("work_failed", tried=f"{exc.key}: {exc.why}")
    kept = common.keep_json(ctx, "texts.json", texts)
    done = {"method": common.VISIT_FACTS, "texts": common.ref(kept, "texts.json"), "labels": labels}
    done |= {"pages": len(mine), "transcribed": sum(not p.has_text for p in mine), "again": runs.again}
    done["text_pages"] = [p.key for p in mine if p.has_text]
    done["failed_pages"] = [p.key for p in mine if texts[p.key] == FAILED_PAGE]
    return Done({**done, "usage_micros": runs.spent})


def left_out(ctx: Ctx) -> list[dict[str, Any]]:
    """The client's pages the method's chronology does not hold, for the review notes' "Pages left out", each
    {"file", "page", "code"}: a page whose transcription failed, then the cut's residual pages (a non-record or
    undated page no visit holds, a page with lines no visit holds), never a billing page. Nothing for a gist job."""
    if common.method(ctx.result_of("pages")) != common.VISIT_FACTS:
        return []
    failed = list(ctx.result_of("labels").get("failed_pages") or [])
    out = [{"file": k.rpartition("#")[0], "page": int(k.rpartition("#")[2]), "code": "transcription_failed"}
           for k in failed]  # fmt: skip
    out += [{"file": f, "page": p, "code": why} for f, p, why in ctx.result_of("visits")["residual"]
            if why != "billing" and f"{f}#{p}" not in failed]  # fmt: skip
    return out


def bills_to_visits(ctx: Ctx, lines: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Each billed line tied to its visit BY CODE (its ``entry``, the visit's id): the one dated visit of the
    line's date whose facility key is the bill page's letterhead facility's, or one place with it
    (``cut.signals.same_place``). A line no visit, or more than one, matches stays unmatched (None), as a gist
    line the reader tied to no entry does. A gist job's lines are returned as they are."""
    if common.method(ctx.result_of("pages")) != common.VISIT_FACTS:
        return lines
    texts = texts_of(ctx, ctx.result_of("labels"))
    dated = [v for v in ctx.result_of("visits")["visits"] if v["date"]]
    out = []
    for line in lines:
        key = CS.facility_key(CS.facility(texts.get(f"{line['file']}#{line['page']}", ""), None))
        hits = [v["vid"] for v in dated if v["date"] == line["date"] and key and v["key"]
                and (v["key"] == key or CS.same_place(v["key"], key))]  # fmt: skip
        out.append({**line, "entry": hits[0] if len(hits) == 1 else None})
    return out


def texts_of(ctx: Ctx, labelled: dict[str, Any]) -> dict[str, str]:
    return json.loads(ctx.kept(labelled["texts"]))


def _visit_json(v: CUT.Visit, ctx: Ctx) -> dict[str, Any]:
    spans = [[s.file, s.page, s.first, s.last] for s in v.spans]
    aside = [[s.file, s.page, s.first, s.last] for s in v.set_aside]
    out = {"vid": v.vid, "date": v.date, "facility": v.facility, "key": v.key, "spans": spans, "set_aside": aside}
    out |= {"pages": [list(p) for p in v.pages], "cited": [list(p) for p in v.cited], "words": v.words}
    out["kept_pages"] = [list(k) for k in dict.fromkeys((part.file, p) for part in v.kept for p in part.pages)]
    return out


def visits_step(ctx: Ctx) -> Outcome:
    if (passed := passing(ctx)) is not None:
        return passed
    planned, labelled = ctx.result_of("pages"), ctx.result_of("labels")
    texts = texts_of(ctx, labelled)
    mine = client_pages(planned, ctx.result_of("whose"))
    given = [{"file": p.file, "page": p.page, "text": texts[p.key]} for p in mine]
    try:
        got = CUT.cut_records(given, labelled["labels"], ctx.inputs().get("client_birth_date"))
    except CUT.PartitionError as exc:
        return NeedHelp("work_failed", tried=f"visits: {str(exc)[:300]}")
    packets = common.keep_json(ctx, "packets.json", {v.vid: list(v.packets) for v in got.visits})
    near = {v.vid: [list(k) for k in got.printing(v.date)] for v in got.visits if v.date}
    visits = [_visit_json(v, ctx) for v in got.visits]
    residual = [[f, p, why] for (f, p), why in got.residual.items()]
    residual += [
        [f, p, "partial"] for (f, p), t in got.residual_text.items() if (f, p) not in got.residual and t.strip()
    ]
    done = {"method": common.VISIT_FACTS, "visits": visits, "packets": common.ref(packets, "packets.json")}
    return Done({**done, "near": near, "residual": residual})
