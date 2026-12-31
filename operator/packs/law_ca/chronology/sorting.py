"""Which files of a matter are medical records: listed by code, judged by a cheap agent, decided by code.

A matter holds far more than records: saved emails and their attachments, letters, pleadings,
photographs, Word files (measured 2026-12-07: one matter's 602 files held 4,388 PDF pages, of which 2,355
were records). Reading all of it would spend the firm's page allowance on letters.

``inventory`` (code, unpaid) lists every file and, on an update, keeps only those the covered record
lacks. It keeps, per group of files, each file's name and its first two pages (text, or the picture of a
page with no text layer) for the sorter.

``sort`` (agent) is one run per group (key ``sort:<n>``, its own small ceiling, saved like a read batch).
It returns a value per file: ``medical_record``, ``medical_bill`` or ``other``, with a one-word reason
code. Code decides from that: only records and bills are read and counted against the allowance; every
``other`` file is listed in the review notes by name and reason, never dropped unseen; a file the sorter
did not judge, or judged in words code does not know, is read as a record (read it rather than miss it).
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from packs.law_ca.chronology import common, direct, pages
from document_deliverables.runs.api import Ask, Ctx, Done, NeedHelp, Outcome, Retry

READ = ("medical_record", "medical_bill")
#: The reasons a file is set aside; any other word reads as ``unclassified``. Each has its sentence in
#: the kind's notes.toml (``set_aside_<reason>``).
REASONS = ("correspondence", "pleading", "discovery", "insurance", "photograph", "employment", "unclassified")
#: Files per sort run: at most 40 pages, about 2 dollars at the measured 5 cents an image page.
GROUP = 20
FIRST_PAGES = 2
#: What the sorter sees of a Word file, which has no pages: its opening text.
WORD_CHARS = 2000


def _matter(ctx: Ctx) -> dict[str, Any]:
    return {"matter": ctx.inputs()["matter"]}


def _covered(ctx: Ctx) -> set[str]:
    found = ctx.read("covered", _matter(ctx))
    return pages.covered_names(json.loads(Path(str(found["path"])).read_text(encoding="utf-8")))


def listed(files: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Files as a step result carries them: JSON, every page by reference."""
    return [
        {**{k: v for k, v in f.items() if k != "pages"}, "pages": [pages.as_json(p) for p in f["pages"]]} for f in files
    ]


def _keep_group(ctx: Ctx, folder: Path, n: int, group: list[dict[str, Any]]) -> dict[str, Any]:
    """One sort run's input: each file's name and first pages, kept once."""
    shown, images = [], []
    for f in group:
        firsts = []
        for page in f["pages"][:FIRST_PAGES]:
            if page.has_text:
                firsts.append({"page": page.page, "text": pages.text(folder, page)})
                continue
            shown_page = pages.picture(ctx, folder, page)
            if shown_page is None:
                continue  # sorted from its other first pages; the read meets the page again and names it
            data, suffix = shown_page
            name = f"images/{len(images):05d}{suffix}"
            images.append(dict(ctx.keep(name, data)))
            firsts.append({"page": page.page, "image": name})
        if "words" in f:  # a Word file: no pages, its opening text instead
            firsts = [{"page": None, "text": f["words"]}]
        if not firsts:
            # Not one first page could be shown (the seat could not render them): the sorter is not asked
            # about a file it sees nothing of, which it may set aside unread. Not judged, it is read as a
            # record, and the read names each page it cannot render (second review, 2026-12-08).
            continue
        shown.append({"file": f["file"], "page_count": len(f["pages"]), "first_pages": firsts})
    kept = common.keep_json(ctx, "files.json", {"group": n, "files": shown})
    return {"input": kept, "images": images, "files": [f["file"] for f in shown]}


def _words(folder: Path, covered: set[str]) -> list[dict[str, Any]]:
    """The Word files to show the sorter: their opening text, no pages; on an update, only uncovered ones."""
    out = []
    for w in pages.words(folder):
        if w["file"] in covered or (w["file_id"] is not None and w["file_id"] in covered):
            continue
        opening = (folder / w["text"]).read_text(encoding="utf-8", errors="replace")[:WORD_CHARS]
        out.append({"file": w["file"], "file_id": w["file_id"], "words": opening, "pages": []})
    return out


def inventory_step(ctx: Ctx) -> Outcome:
    revising = ctx.inputs().get("revise") is True
    folder = Path(str(ctx.read("records", _matter(ctx))["path"]))
    try:
        covered = _covered(ctx) if revising else set()
        files = pages.inventory(folder)
        unread = pages.not_read(folder)
        todo = pages.to_read(files, covered)
        words = _words(folder, covered)
        left = pages.unaccounted(folder, files, pages.words(folder))
    except (ValueError, OSError) as exc:  # RecordsError is a ValueError, as is a covered record not JSON
        return NeedHelp("records_unreadable", tried=str(exc)[:300])
    if left:  # a pulled file in no list: held before anything is paid or filed, never left out unseen
        ctx.save({"unaccounted": left})  # which files, for whoever helps the held job
        return NeedHelp(pages.UNACCOUNTED, tried=f"{len(left)} files laid out are in no list code reads")
    named = [u["file"] for u in unread if pages.named_in(str(ctx.inputs()["ask"]), u["file"])]
    if named:
        held = _named_unread(ctx, named)
        if held is not None:
            return held
    if not todo:
        return Ask("no_new_records") if revising else NeedHelp("records_unreadable", tried="no files")
    shown = todo + words
    groups = [_keep_group(ctx, folder, n, shown[i : i + GROUP]) for n, i in enumerate(range(0, len(shown), GROUP))]
    groups = [g for g in groups if g["files"]]  # a group with no file shown asks the sorter nothing
    done = {"briefs": common.BRIEFS, "method": common.VISIT_FACTS, "inventory": listed(files), "todo": listed(todo)}
    done["groups"] = groups
    plain = [{k: w[k] for k in ("file", "file_id")} for w in words]
    return Done({**done, "not_read": unread, "words": plain, "duplicates": pages.duplicates(folder)})


def _named_unread(ctx: Ctx, named: list[str]) -> Outcome | None:
    """The firm's request names a file that could not be opened: ask before delivering without it.

    A plain yes goes ahead without it (the notes list it); a no or anything else goes to a person. A file
    the firm files again in a form that opens is no longer unread, and the job goes on with it.
    """
    answer = ctx.answer("named_file_not_read")
    if answer is None:
        ctx.save({"named_not_read": named})  # which files, for a report of the waiting job
        return Ask("named_file_not_read")
    if pages.answer_is(answer) == "yes":
        return None
    return NeedHelp("named_file_not_read", tried=f"{len(named)} files named and not read")


def _judged(answer: Any, asked: list[str]) -> dict[str, dict[str, str]]:
    """Each asked file's kind and reason; a file not judged, or judged in unknown words, is a record."""
    given = answer.get("files") if isinstance(answer, dict) else None
    out = {f: {"kind": "medical_record", "reason": "not_judged"} for f in asked}
    for item in given if isinstance(given, list) else []:
        if not isinstance(item, dict) or item.get("file") not in out:
            continue
        kind = item.get("kind")
        if kind in READ:
            out[item["file"]] = {"kind": kind, "reason": ""}
        elif kind == "other":
            reason = item.get("reason") if item.get("reason") in REASONS else "unclassified"
            out[item["file"]] = {"kind": "other", "reason": str(reason)}
    return out


def sort_step(ctx: Ctx) -> Outcome:
    listed_files = ctx.result_of("inventory")
    brief = common.brief("sort", listed_files["briefs"])
    sorted_files: dict[str, dict[str, str]] = {}
    spent = 0
    route = direct.route(ctx)
    calls = route["plan"]  # before planning: the route a new job is planned on
    groups = [[common.ref(g["input"], "files.json"), *(common.ref(i) for i in g["images"])]
              for g in listed_files["groups"]]  # fmt: skip
    # The firm's half-price batch, when it batches the sort: every group at once, each replayed below.
    if calls and "sort" in route["batch"]:
        direct.prefetch(ctx, [(f"sort:{n}", direct.request(ctx, f"sort:{n}", brief, reads, "sort.json"))
                              for n, reads in enumerate(groups)], set(route["batch"]))  # fmt: skip
    for n, group in enumerate(listed_files["groups"]):
        if ctx.should_pause():
            return Retry()
        reads = groups[n]
        # Before planning, so on the route the workspace offers now (direct.py): one call, or a session.
        reply = direct.work(ctx, f"sort:{n}", brief, reads=reads, answer="sort.json", direct=calls,
                            timeout_s=common.SORT_TIMEOUT_S, max_cost_micros=common.SORT_CEILING_MICROS)  # fmt: skip
        spent += common.usage(reply)
        sorted_files.update(_judged(common.json_out(ctx, reply, "sort.json"), group["files"]))
    return Done({"sorted": sorted_files, "usage_micros": spent})


def word_notes(words: list[dict[str, Any]], sorted_files: dict[str, dict[str, str]]) -> list[dict[str, Any]]:
    """Each Word file for the review notes: never read as pages; a record or bill among them is named as one."""
    out = []
    for w in words:
        said = sorted_files.get(w["file"], {"kind": "medical_record", "reason": "not_judged"})
        reason = "medical" if said["kind"] in READ else said["reason"]
        out.append({"file": w["file"], "file_id": w["file_id"], "reason": reason})
    return out


def bills(read: list[dict[str, Any]], sorted_files: dict[str, dict[str, str]]) -> list[str]:
    """The files read that the sorter called a medical bill: read only for their billed lines (the records run),
    never cut into visits, so no account or insurance line of a bill reaches the chronology or its notes."""
    return [f["file"] for f in read if sorted_files.get(f["file"], {}).get("kind") == "medical_bill"]


def split(todo: list[dict[str, Any]], sorted_files: dict[str, dict[str, str]]) -> tuple[list[Any], list[Any]]:
    """The files to read (records and bills, and any not judged) and the files set aside, with their reason."""
    read, aside = [], []
    for f in todo:
        said = sorted_files.get(f["file"], {"kind": "medical_record"})
        if said["kind"] == "other":
            aside.append({"file": f["file"], "file_id": f.get("file_id"), "reason": said["reason"]})
        else:
            read.append(f)
    return read, aside
