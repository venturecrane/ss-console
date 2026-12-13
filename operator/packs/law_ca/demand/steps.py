"""The demand's steps before the letter is drafted: the lay-out read, the pages transcribed, the wall, the
bills, the notes and the gap audit (packs/law_ca/demand/job.py wires them with the shared document job).

The lay-out (jobs/demand/workspace_layout.py) ran before the job on the firm's own system and wrote what code
decided into its folder, which the doorway serves as ``demand_layout``: whether the file can carry a demand,
pre-suit or litigation, who signs, the amount demanded, the record's fields, each document's text and what
the privilege wall held out. A step here reads that folder directly; an agent run never does (it holds the
walled documents' text), and is given only the kept text of documents the wall kept.

Three paths, decided at ``layout`` from the request and the lay-out, never by a model:

- ``demand``: every step runs; the letter is drafted, checked and filed with the gap audit when asked for;
- ``gap_only``: the request asks for the gap audit alone; nothing is drafted and no example is asked for;
- ``coverage``: the file cannot carry a demand (premise.decide failed); code's Coverage Posture Report is
  checked once against its quoted documents and filed. Nothing is transcribed, read for bills or drafted.
"""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

from packs.law_ca.chronology import common, direct, visit_steps
from packs.law_ca.chronology import pages as scanned_pages
from packs.law_ca.chronology.visit_runs import Failed, Runs
from packs.law_ca.demand import bills, briefs, gap
from packs.law_ca.discovery import companion
from records_contract import wall
from workrunner.api import Ctx, Done, NeedHelp, Outcome

LAYOUT = "demand_layout"
#: The lay-out's version this kind reads (jobs/demand/workspace_layout.py VERSION).
VERSION = 1
DELIVERABLES = ("gap_audit", "demand")
#: The lay-out's own stops, each declared in kind.toml (jobs/demand/outcome.py's codes).
LAYOUT_STOPS = ("facts_unread", "demand_kind_unclear", "figure_unclear", "not_an_attorney", "no_signature",
                "roster_unreadable")  # fmt: skip
LAYOUT_UNUSABLE = "layout_unusable"
WORK_FAILED = "work_failed"
#: Notes are taken only on a file larger than this many characters of text.
NOTES_OVER_CHARS = 400_000
RUN_TIMEOUT_S = 1800
_PAGE = re.compile(r"^\[p\.(\d+)\]\s*$", re.M)


def folder(ctx: Ctx) -> Path:
    return Path(str(ctx.read(LAYOUT, {"matter": str(ctx.inputs()["matter"])})["path"]))


def wanted(given: Any) -> list[str]:
    """The deliverables the request asks for, in their order; none named is both."""
    names = [str(w) for w in given] if isinstance(given, list) else []
    return [d for d in DELIVERABLES if d in names] or list(DELIVERABLES)


def layout_step(ctx: Ctx) -> Outcome:
    """The lay-out's decisions as this job's path, or the lay-out's own stop."""
    try:
        laid = json.loads((folder(ctx) / "laid_out.json").read_text(encoding="utf-8"))
    except (OSError, ValueError, KeyError):
        return NeedHelp(LAYOUT_UNUSABLE, tried="laid_out.json could not be read")
    if laid.get("version") != VERSION:
        return NeedHelp(LAYOUT_UNUSABLE, tried=f"layout version {laid.get('version')!r}")
    stop = laid.get("stop") or {}
    if stop:
        code = str(stop.get("code"))
        return NeedHelp(code if code in LAYOUT_STOPS else LAYOUT_UNUSABLE, tried=str(stop.get("said") or "")[:300])
    wants = wanted(ctx.inputs().get("wants"))
    if laid.get("coverage_md"):
        path = "coverage"
    elif "demand" in wants:
        path = "demand"
        if laid.get("variant") not in ("pre_suit", "litigation") or not laid.get("signer"):
            return NeedHelp(LAYOUT_UNUSABLE, tried="the lay-out decided no variant or signer for a demand")
    else:
        path = "gap_only"
    keys = ("variant", "names", "record", "pulled_on", "today", "figure_cents")
    out = {"path": path, "wants": wants, **{k: laid.get(k) for k in keys}}
    out["premise_facts"] = list((laid.get("premise") or {}).get("premise_facts") or [])
    # How the scanned pages are read, decided once (the chronology's own rule, direct.py ``planned``): direct
    # calls where this workspace makes them, else a session a group of pages; the reader's brief version with it.
    out |= {"calls": direct.planned(ctx), "briefs": common.BRIEFS}
    if path == "coverage":
        out["coverage"] = common.ref(dict(ctx.keep("report.md", str(laid["coverage_md"]).encode("utf-8"))))
    return Done(out)


# -- the pages a machine transcribes -----------------------------------------------------------------


def _laid(ctx: Ctx) -> tuple[Path, dict[str, Any]]:
    where = folder(ctx)
    return where, json.loads((where / "laid_out.json").read_text(encoding="utf-8"))


def _scanned(doc: dict[str, Any]) -> list[int]:
    """The pages of a document the lay-out marked for transcription: "all" is every page of it."""
    asked = doc.get("transcribe")
    if asked == "all":
        return list(range(1, int(doc.get("pages") or 0) + 1))
    return sorted({int(p) for p in asked or [] if type(p) is int and p >= 1})


def _shown(text: str) -> str:
    """A page as the demand's runs read it: the reader's handwriting mark is the store's, not the matter's."""
    return text.removeprefix(visit_steps.HANDWRITTEN + "\n")


def transcribe_step(ctx: Ctx) -> Outcome:
    """Every page with no text layer as text, read by the chronology's own page reader (visit_steps
    ``transcribe``): a page the workspace's page store already holds (any lane, any earlier job) costs nothing;
    each other page is read once, TRANSCRIBE pages a run, a direct model call where the job was planned on
    them (``layout``'s ``calls``), and kept for the next job at the sitting's end (demand_pages.py ``keep``).
    A page the reader could not read carries the chronology's own mark; a file none of whose pages could be
    read stops the job, as one left untranscribed always has (it would be read as blank). None to do, no run."""
    laid_path = ctx.result_of("layout")
    if laid_path["path"] == "coverage":
        return Done({"files": {}, "usage_micros": 0})
    _where, laid = _laid(ctx)
    todo = [(str(d["id"]), _scanned(d)) for d in laid.get("documents") or [] if d.get("transcribe") and d.get("source")]
    todo = [(doc, nums) for doc, nums in todo if nums]
    if not todo:
        return Done({"files": {}, "usage_micros": 0})
    asked = [scanned_pages.Page(doc, n, False, None, None) for doc, nums in todo for n in nums]
    stored = visit_steps.stored_pages(ctx, asked)
    planned = {"calls": laid_path.get("calls") or direct.SESSIONS, "briefs": laid_path.get("briefs") or common.BRIEFS}
    runs = Runs.of(ctx, planned)
    try:
        texts = {**stored, **visit_steps.transcribe(ctx, runs, Path("."), [p for p in asked if p.key not in stored])}
    except Failed as exc:
        return NeedHelp(WORK_FAILED, tried=f"transcribe: {exc.key}: {exc.why}"[:300])
    failed = sorted(k for k, t in texts.items() if t == visit_steps.FAILED_PAGE)
    unread = [
        doc for doc, nums in todo if all(texts[scanned_pages.key(doc, n)] == visit_steps.FAILED_PAGE for n in nums)
    ]
    if unread:  # a file left untranscribed would be read as blank, by the bills and the gap audit
        return NeedHelp(WORK_FAILED, tried=f"transcribe: no text for {len(unread)} of {len(todo)} files")
    files = {}
    for doc, nums in todo:
        body = "\n".join(f"[p.{n}]\n{_shown(texts[scanned_pages.key(doc, n)])}" for n in nums)
        files[doc] = dict(ctx.keep(f"{doc}.txt", body.encode("utf-8")))
    done = {"files": files, "texts": common.ref(common.keep_json(ctx, "texts.json", texts), "texts.json")}
    done |= {"from_store": sorted(stored), "failed_pages": failed, "transcribed": len(asked) - len(stored)}
    return Done({**done, "again": runs.again, "usage_micros": runs.spent})


def pages(text: str) -> dict[int, str]:
    """A text's pages by number, from its "[p.N]" lines."""
    marks = list(_PAGE.finditer(text))
    return {int(m.group(1)): text[m.end() : marks[i + 1].start() if i + 1 < len(marks) else len(text)].strip()
            for i, m in enumerate(marks)}  # fmt: skip


def merged(extracted: str, transcribed: str, asked: Any) -> str:
    """A document's text with each transcribed page in place of its empty one ("all": the transcription)."""
    if asked == "all":
        return transcribed
    have, got = pages(extracted), pages(transcribed)
    wanted_pages = {int(p) for p in asked or [] if type(p) is int}
    order = sorted(set(have) | (wanted_pages & set(got)))
    return "\n".join(f"[p.{n}]\n{got.get(n, '') if n in wanted_pages else have.get(n, '')}" for n in order)


# -- the wall on transcribed pages ---------------------------------------------------------------------


def _safe(name: str) -> str:
    return re.sub(r"[^\w .,()-]+", "_", name).strip()[:80] or "document"


def _text_of(ctx: Ctx, where: Path, doc: dict[str, Any], transcribed: dict[str, Any]) -> tuple[str, bool]:
    raw = (where / doc["text"]).read_text(encoding="utf-8", errors="replace") if doc.get("text") else ""
    ref = transcribed.get(doc["id"])
    if ref is None:
        return raw, False
    return merged(raw, ctx.kept(ref).decode("utf-8", "replace"), doc.get("transcribe")), True


def wall_step(ctx: Ctx) -> Outcome:
    """Every document's text after transcription, walled by its printed header's addresses; a document with no
    text at all is held out, not read. What the wall keeps is kept for the runs; nothing walled ever is."""
    where, laid = _laid(ctx)
    transcribed = ctx.result_of("transcribe")["files"]
    firm, consumer = tuple(laid["domains"]["firm"]), tuple(laid["domains"]["consumer"])
    client = set(laid.get("client_emails") or [])
    docs, walled, not_read, machine = [], list(laid.get("walled") or []), [], []
    for doc in laid.get("documents") or []:
        text, by_machine = _text_of(ctx, where, doc, transcribed)
        if not _PAGE.sub("", text).strip():
            not_read.append(str(doc.get("name")))
            continue
        reason = wall.printed_email_wall(text, firm, consumer, client) if doc.get("kind") != "email_body" else None
        if reason:
            kept_text = dict(ctx.keep(f"walled/{doc['id']}.txt", text.encode("utf-8")))
            walled.append({"id": doc["id"], "name": doc.get("name"), "reason": f"printed email: {reason}", "ref": kept_text})  # fmt: skip
            continue
        file = f"{doc['id']} {_safe(str(doc.get('name') or ''))}.txt"
        ref = dict(ctx.keep(f"docs/{file}", text.encode("utf-8")))
        docs.append({"id": doc["id"], "file": file, "name": doc.get("name"), "folder": doc.get("folder"),
                     "ref": ref, "chars": len(text)})  # fmt: skip
        if by_machine:
            machine.append(str(doc.get("name")))
    index = [{"file": d["file"], "name": d["name"], "folder": d["folder"]} for d in docs]
    out = {"docs": docs, "walled": walled, "not_read": not_read, "machine": machine}
    out.update(index=common.keep_json(ctx, "docs.json", index), chars=sum(d["chars"] for d in docs))
    return Done(out)


def doc_reads(walled_result: dict[str, Any], docs: list[dict[str, Any]] | None = None) -> list[dict[str, Any]]:
    """The kept documents (all, or ``docs``) and their index, as a run reads them: docs/<file>, docs.json."""
    chosen = walled_result["docs"] if docs is None else docs
    return [common.ref(walled_result["index"], "docs.json"), *(common.ref(d["ref"], f"docs/{d['file']}") for d in chosen)]  # fmt: skip


def walled_texts(ctx: Ctx, walled_result: dict[str, Any]) -> list[str]:
    """The text of every document the wall held out, for code's check only."""
    where = folder(ctx)
    out = []
    for w in walled_result["walled"]:
        if w.get("ref"):
            out.append(ctx.kept(w["ref"]).decode("utf-8", "replace"))
        elif w.get("text") and (where / w["text"]).is_file():
            out.append((where / w["text"]).read_text(encoding="utf-8", errors="replace"))
    return out


# -- the bills, the notes and the gap audit -----------------------------------------------------------


def _run_json(ctx: Ctx, key: str, brief: str, reads: list[Any], name: str) -> tuple[Any, int]:
    reply = ctx.work(key, brief, reads=reads, timeout_s=RUN_TIMEOUT_S)
    return common.json_out(ctx, reply, name), common.usage(reply)


def bills_step(ctx: Ctx) -> Outcome:
    """Two independent reads of each batch; code admits an amount only where both agree."""
    if ctx.result_of("layout")["path"] == "coverage":
        return Done({"charges": [], "providers": [], "usage_micros": 0})
    kept = ctx.result_of("wall")
    charges, providers, spent = [], [], 0
    brief = briefs.BILLS.format()
    for b, batch in enumerate(bills.batches(kept["docs"]), start=1):
        files = {d["file"] for d in batch}
        reads = doc_reads(kept, batch)
        both = []
        for r in (1, 2):
            raw, cost = _run_json(ctx, f"bills:{b}:{r}", brief, reads, bills.FILE)
            spent += cost
            try:
                both.append(bills.parse(raw, files))
            except bills.Unusable as exc:
                return NeedHelp(WORK_FAILED, tried=f"bills:{b}:{r}: {exc}")
        charges += bills.agree(both[0]["bills"], both[1]["bills"])
        providers += both[0]["providers"] + both[1]["providers"]
    return Done({"charges": charges, "providers": providers, "total": bills.total(charges), "usage_micros": spent})


def notes_step(ctx: Ctx) -> Outcome:
    """Cited notes per batch, only on a file larger than NOTES_OVER_CHARS, and only for a demand."""
    kept = ctx.result_of("wall")
    if ctx.result_of("layout")["path"] != "demand" or kept["chars"] <= NOTES_OVER_CHARS:
        return Done({"notes": [], "usage_micros": 0})
    notes, spent = [], 0
    for b, batch in enumerate(bills.batches(kept["docs"]), start=1):
        reply = ctx.work(f"notes:{b}", briefs.NOTES, reads=doc_reads(kept, batch), timeout_s=RUN_TIMEOUT_S)
        spent += common.usage(reply)
        made = next((f for f in reply.get("files") or [] if f.get("name") == "notes.md"), None)
        if not reply.get("ok") or made is None:
            return NeedHelp(WORK_FAILED, tried=f"notes:{b}: {reply.get('error_code') or 'no notes.md'}")
        notes.append(common.ref(dict(made), f"notes/notes-{b}.md"))
    return Done({"notes": notes, "usage_micros": spent})


def gap_step(ctx: Ctx) -> Outcome:
    """The gap audit, written by code; a Word file only when the request asks for it."""
    laid, kept, read = ctx.result_of("layout"), ctx.result_of("wall"), ctx.result_of("bills")
    if laid["path"] == "coverage":
        return Done({"rows": [], "document": None})
    texts = {d["name"]: ctx.kept(d["ref"]).decode("utf-8", "replace") for d in kept["docs"]}
    by_file = {d["file"]: d["name"] for d in kept["docs"]}
    providers = [{"name": p["name"], "file": by_file.get(p["file"], p["file"])} for p in read["providers"]]
    own = {f"{d['folder']} {d['name']}": d["name"] for d in kept["docs"]}
    rows = gap.rows(providers, read["charges"], texts, own)
    if "gap_audit" not in laid["wants"]:
        return Done({"rows": rows, "document": None})
    held = [{"name": w.get("name"), "reason": w.get("reason")} for w in kept["walled"]]
    paras = gap.paragraphs(
        rows, matter=str(ctx.inputs()["matter"]), pulled_on=str(laid["pulled_on"]), held_out=held,
        not_read=kept["not_read"], machine=kept["machine"],
    )  # fmt: skip
    ref = dict(ctx.keep(laid["names"]["gap_audit"], companion.plain(paras)))
    return Done({"rows": rows, "document": ref})
