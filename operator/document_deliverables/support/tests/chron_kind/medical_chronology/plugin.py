"""The stand-in chronology: the library, the inventory and its questions, one paid run per file, one filing."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from document_deliverables.runs.api import Ask, CheckVerdict, Ctx, Done, Outcome, Retry

CEILING_MICROS = 100_000


def _matter(ctx: Ctx) -> str:
    return str(ctx.inputs()["matter"])


def _library(ctx: Ctx) -> Outcome:
    held = ctx.read("library", {"matter": _matter(ctx)})
    if not held.get("base") or not held.get("examples"):
        return Ask("example_needed")
    return Done(held)


def _pages(ctx: Ctx) -> Outcome:
    inputs = ctx.inputs()
    folder = Path(str(ctx.read("records", {"matter": _matter(ctx)})["path"]))
    manifest = json.loads((folder / "manifest.json").read_text(encoding="utf-8"))
    unread = [r["file"] for r in manifest["not_read"]]
    if any(name in str(inputs["ask"]) for name in unread):
        return Ask("named_file_not_read")
    covered: set[str] = set()
    if inputs.get("revise"):
        found = ctx.read("covered", {"matter": _matter(ctx)})
        covered = set(json.loads(Path(str(found["path"])).read_text())["covered"])
    files = [f for f in manifest["files"] if f["file_id"] not in covered and f["page_count"]]
    if str(inputs["client_name"]).startswith("Lionel"):  # a second client whose records are some of the first's
        files = [f for f in files if "Ortho" in f["file"]]
    if inputs.get("revise") and not files:
        return Ask("no_new_records")
    count = sum(int(f["page_count"]) for f in files)
    room = max(int(inputs["pages_left"]), 0) + int(inputs.get("allowance_approved_pages") or 0)
    if count > room:
        ctx.save({"pages": count, "pages_left": int(inputs["pages_left"])})
        return Ask("over_page_allowance")
    plan = [
        {"file": f["file"], "file_id": f["file_id"], "pages": [p["page"] for p in f["pages"]]}
        | {"scanned": [p["page"] for p in f["pages"] if not p["has_text_layer"] and not p.get("image")]}
        for f in files
    ]
    batches = [{"pages": [{"file": f["file"], "page": p} for p in f["pages"]]} for f in plan]  # one file a batch
    return Done({"files": plan, "batches": batches, "pages": count, "not_read": manifest["not_read"]})


def _read(ctx: Ctx) -> Outcome:
    read = []
    for n, f in enumerate(ctx.result_of("pages")["files"]):
        if ctx.should_pause():
            return Retry()
        for page in f["scanned"]:  # a scanned page's picture, asked for as the kind asks (page_image)
            ctx.read("page_image", {"matter": _matter(ctx), "file": f["file_id"], "page": page})
        brief = json.dumps(f, sort_keys=True)
        reply = ctx.work(f"read:{n}", brief, reads=[], timeout_s=30, max_cost_micros=CEILING_MICROS)
        if not reply["ok"]:
            return Retry()
        read.append(f)
    return Done({"read": read})


def _file(ctx: Ctx) -> Outcome:
    matter = _matter(ctx)
    name = f"{ctx.inputs()['client_name']} - Medical Chronology.docx"
    doc: dict[str, Any] = dict(ctx.keep(name, b"PK chronology"))
    payload = {"name": doc["name"], "sha256": doc["sha256"], "size": doc["size"], "matter": matter}
    if ctx.inputs().get("revise"):
        delivered = Path(str(ctx.read("delivered", {"matter": matter})["path"]))
        payload["revises"] = next(p.name for p in delivered.iterdir() if p.suffix == ".docx")
    ctx.effect("file_document:0", matter, payload)
    read = ctx.result_of("read")["read"]
    return Done(
        {
            "filed": 1,
            "documents": [name],
            "covered": [{"file": f["file"], "file_id": f["file_id"]} for f in read],
            "read": read,
            "pages_read": sum(len(f["pages"]) for f in read),
            "usage_micros": 0,
            "exhibits": [],
            # The bar the law pack's chronology met before filing (packs/law_ca/chronology/measure.py).
            "bar": dict(BAR),
        }
    )


#: What the law pack's measure step leaves on its file result when the chronology met the bar.
BAR = {"basis": "whole", "met": True, "checked_by_smd": False, "repaired": {},
       "readings": [{"visits": 3, "pages": 5, "rows": 40, "missing": 0, "sentences": 30, "wrong": 0}],
       "judged": {"visits": 3, "partial": 0, "dropped": 0, "pages": 5, "rows": 40, "missing": 0, "sentences": 30,
                  "wrong": 0, "control": "caught", "missing_rate": 0.0, "wrong_rate": 0.0}}  # fmt: skip


def run_step(step_id: str, ctx: Ctx) -> Outcome:
    return {"library": _library, "pages": _pages, "read": _read, "file": _file}[step_id](ctx)


def check_step(step_id: str, ctx: Ctx, result: Any) -> CheckVerdict:
    return CheckVerdict(ok=True)
