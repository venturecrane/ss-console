"""The visit-facts method's first two steps: every page of the client's labelled, then cut into visits by code.

They are the method's first two steps after ``whose`` (job.py).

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
from packs.law_ca.chronology.facts import packet as PK
from packs.law_ca.chronology.visit_runs import Failed, Runs, Unread
from workrunner.api import Ctx, Done, NeedHelp, Outcome, Retry

#: Pictures per transcription run; record pages per label run (the old route's ``labels.BATCH``).
TRANSCRIBE, BATCH = 20, 10
FAILED_PAGE = "[page transcription failed]"
HANDWRITTEN = "[handwritten]"


def _matter(ctx: Ctx) -> dict[str, Any]:
    return {"matter": ctx.inputs()["matter"]}


def client_pages(planned: dict[str, Any], held: dict[str, Any]) -> list[pages.Page]:
    """The pages ``whose`` gave the client, in file and page order, but a bill's (``pages``' ``bills``: a file
    the sorter called a medical bill is read for its billed lines only, never cut into visits)."""
    mine = {k for k, v in held["verdicts"].items() if v["verdict"] == "client"}
    bills = set(planned.get("bills") or [])
    return [
        p for f in planned["files"] if f["file"] not in bills for p in map(pages.from_json, f["pages"]) if p.key in mine
    ]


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


def _group_reads(ctx: Ctx, runs: Runs, folder: Path, group: list[pages.Page]) -> list[Any] | None:
    """One transcription run's inputs: its pages listed (``pages.json``) and each picture; None when no picture of
    the group can be made (its pages read as failed transcriptions, named in the notes)."""
    refs, listed = [], []
    for i, page in enumerate(group):
        shown = pages.picture(ctx, folder, page)
        if shown is None:
            continue  # its picture cannot be made: it reads as a failed transcription, named in the notes
        data, suffix = shown
        refs.append(common.ref(dict(ctx.keep(f"images/{i:05d}{suffix}", data))))
        listed.append({"file": page.file, "page": page.page, "image": refs[-1]["name"]})
    if not listed:
        return None
    return [runs.text_input("pages.json", json.dumps(listed, sort_keys=True, ensure_ascii=False)), *refs]


def _transcribe(ctx: Ctx, runs: Runs, folder: Path, images: list[pages.Page]) -> dict[str, str]:
    brief = common.brief("transcribe", runs.version)
    groups = [images[g : g + TRANSCRIBE] for g in range(0, len(images), TRANSCRIBE)]
    reads = [_group_reads(ctx, runs, folder, group) for group in groups]
    # The firm's half-price batch, when it batches transcription: every run at once, each then replayed below.
    runs.prefetch([a for n, r in enumerate(reads) if r is not None
                   for a in runs.asked(f"transcribe:{n}", brief, r, "transcripts.json")])  # fmt: skip
    out: dict[str, str] = {}
    for n, (group, r) in enumerate(zip(groups, reads, strict=True)):
        if r is None:
            out |= {p.key: FAILED_PAGE for p in group}
            continue
        try:
            got = runs.run(f"transcribe:{n}", brief, r, "transcripts.json", common.TRANSCRIBE_CEILING_MICROS,
                           valid=_valid_transcripts)  # fmt: skip
        except Unread:
            got = {}  # its pages read as failed transcriptions, named in the notes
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
    """One label run's pages in the old route's form: the file header and each page under its mark. A record
    line that would read as a header or a page mark is escaped, and the name printed on one line
    (``facts.packet``): the reply names pages by number, never by parsing this text back."""
    head = PK.header(batch[0].file, batch[0].file) + "\n"
    shown = (("\n".join(map(PK.shown, texts[p.key].strip().split("\n"))), p.page) for p in batch)
    return head + "".join(f"[p.{n}]\n{t}\n" for t, n in shown)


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
    batches = _batches(record)
    if runs.batches("labels"):  # the firm's half-price batch: every label run at once, each then replayed below
        runs.prefetch([a for n, b in enumerate(batches) for a in runs.asked(
            f"labels:{n}", brief, [runs.text_input("pages.txt", render(b, texts))], "labels.json")])  # fmt: skip
    for n, batch in enumerate(batches):
        if ctx.should_pause():
            raise _Pause
        reads = [runs.text_input("pages.txt", render(batch, texts))]
        try:
            got = runs.run(f"labels:{n}", brief, reads, "labels.json", common.LABEL_CEILING_MICROS,
                           valid=_valid_labels)  # fmt: skip
        except Unread:
            continue  # labels nothing: these pages are cut by their own heading lines, as the old route
        out |= {p.key: got[p.page] for p in batch if p.page in got}
    return out


class _Pause(Exception):
    """The runner asked the step to pause between runs."""


def labels_step(ctx: Ctx) -> Outcome:
    planned = ctx.result_of("pages")
    mine = client_pages(planned, ctx.result_of("whose"))
    folder = Path(str(ctx.read("records", _matter(ctx))["path"]))
    runs = Runs.of(ctx, planned)
    texts = {p.key: pages.text(folder, p) for p in mine if p.has_text}
    # A scanned page the workspace's page store already holds (this job's earlier sitting, an earlier job, another
    # lane) is read from it, never transcribed again; the rest are transcribed and kept for the next job. A page
    # whose ink its text layer does not account for (``also_image``) is read from its image too, its layer kept.
    images = [p for p in mine if not p.has_text or p.also_image]
    stored = _stored(ctx, images)
    try:
        read = stored | _transcribe(ctx, runs, folder, [p for p in images if p.key not in stored])
        texts |= {p.key: with_image(texts.get(p.key), read[p.key]) for p in images if p.key in read}
        labels = _label(ctx, runs, mine, texts)
    except _Pause:
        return Retry()
    except Failed as exc:
        return NeedHelp("work_failed", tried=f"{exc.key}: {exc.why}")
    kept = common.keep_json(ctx, "texts.json", texts)
    done = {"method": common.VISIT_FACTS, "texts": common.ref(kept, "texts.json"), "labels": labels}
    done |= {"pages": len(mine), "transcribed": len(images) - len(stored), "again": runs.again}
    # A page read both ways is kept in the page store with its layer and its reading; one whose image could not be
    # read is a text page still, never stored.
    both = {p.key for p in images if p.has_text and read.get(p.key, FAILED_PAGE) != FAILED_PAGE}
    done["text_pages"] = [p.key for p in mine if p.has_text and p.key not in both]
    done["failed_pages"] = [p.key for p in mine if texts[p.key] == FAILED_PAGE]
    unread = {p.key for p in images if read.get(p.key, FAILED_PAGE) == FAILED_PAGE}
    done["image_unread"] = [p.key for p in mine if p.key in unread and texts[p.key] != FAILED_PAGE]  # its layer alone
    done["from_store"] = sorted(stored)
    return Done({**done, "usage_micros": runs.spent})


#: Between a page's text layer and what its image shows, on a page read both ways (``also_image``).
FROM_IMAGE = "[the page as its image shows it]"


def with_image(layer: str | None, reading: str) -> str:
    """A page's text for the readers: its image's reading alone on a page with no layer; on a page with one, the
    layer exactly as it is, then the image's reading under ``FROM_IMAGE``. A failed transcription never takes a
    layer away, and a stored reading that already holds the layer (one kept by an earlier job) is used as it is."""
    if layer is None or not layer.strip():
        return reading
    if reading == FAILED_PAGE or not reading.strip():
        return layer
    if FROM_IMAGE in reading:
        return reading
    return f"{layer.rstrip()}\n{FROM_IMAGE}\n{reading}"


def _stored(ctx: Ctx, images: list[pages.Page]) -> dict[str, str]:
    """Each picture page's text as the page store holds it (the read ``stored_pages``); none where the runner
    has no store."""
    if not images:
        return {}
    try:
        got = ctx.read("stored_pages", {**_matter(ctx), "pages": [[p.file, p.page] for p in images]})
    except Exception:  # noqa: BLE001 - a runner with no page store transcribes every page, as before
        return {}
    held = got.get("pages") if isinstance(got, dict) else None
    wanted = {p.key for p in images}
    return {k: str(v) for k, v in (held or {}).items() if k in wanted and isinstance(v, str) and v.strip()}


def left_out(ctx: Ctx) -> list[dict[str, Any]]:
    """The client's pages the method's chronology does not hold, for the review notes' "Pages left out", each
    {"file", "page", "code"}: a page whose transcription failed, one read by its text layer alone since its image could
    not be read (what the image shows beyond the layer is what is left out), then the cut's residual pages (a
    non-record or undated page no visit holds, a page with lines no visit holds), never a billing page."""
    labelled = ctx.result_of("labels")
    failed = list(labelled.get("failed_pages") or [])
    out = [{"file": k.rpartition("#")[0], "page": int(k.rpartition("#")[2]), "code": code}
           for code, keys in (("transcription_failed", failed), ("image_unread", labelled.get("image_unread") or []))
           for k in keys]  # fmt: skip
    out += [{"file": f, "page": p, "code": why} for f, p, why in ctx.result_of("visits")["residual"]
            if why != "billing" and f"{f}#{p}" not in failed]  # fmt: skip
    return out


def empty_reads(ctx: Ctx) -> list[dict[str, Any]]:
    """The visits a gap run or a reviser run of which came back with no usable answer twice (the job went on
    without it), in visit order, each {"date", "provider"}, for the review notes."""
    vids = {k.split(":")[1] for k in ctx.result_of("facts").get("empty") or []}
    vids |= {vid for vid, c in (ctx.result_of("revise").get("additions") or {}).items() if c.get("empty")}
    return [
        {"date": v["date"], "provider": v["facility"]} for v in ctx.result_of("visits")["visits"] if v["vid"] in vids
    ]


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
    planned, labelled = ctx.result_of("pages"), ctx.result_of("labels")
    texts = texts_of(ctx, labelled)
    mine = client_pages(planned, ctx.result_of("whose"))
    given = [{"file": p.file, "page": p.page, "text": texts[p.key]} for p in mine]
    try:
        got = CUT.cut_records(given, labelled["labels"], ctx.inputs().get("client_birth_date"))
    except CUT.PartitionError as exc:
        return NeedHelp("work_failed", tried=f"visits: {str(exc)[:300]}")
    packets = common.keep_json(ctx, "packets.json", {v.vid: [p.to_json() for p in v.packets] for v in got.visits})
    near = {v.vid: [list(k) for k in got.printing(v.date)] for v in got.visits if v.date}
    visits = [_visit_json(v, ctx) for v in got.visits]
    residual = [[f, p, why] for (f, p), why in got.residual.items()]
    residual += [
        [f, p, "partial"] for (f, p), t in got.residual_text.items() if (f, p) not in got.residual and t.strip()
    ]
    done = {"method": common.VISIT_FACTS, "visits": visits, "packets": common.ref(packets, "packets.json")}
    # Each residual page set aside as a copy of another, with its cover: coverage reads the copy where its cover is.
    copies = [[f, p, cf, cp] for (f, p), (cf, cp) in got.copies.items()]
    return Done({**done, "near": near, "residual": residual, "copies": copies})
