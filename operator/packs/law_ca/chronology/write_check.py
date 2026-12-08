"""The two agent steps after the reading: one writes the chronology, a separate one checks it.

``write`` sees only what code kept (entries.json: the client's entries, the merges that stand, the billing
lines), the firm's base, examples and rules, and on an update the chronology as it stands on the matter.
It returns the rows as data (rows.json), and on a new chronology the Word file whose table code writes
them into. Code checks the shape: every row's cells match the header it names, and the document has that
table. A run that leaves anything else holds the job (``work_failed``), as the document job does.

``check`` is a separate run that sees the rows as written and the pages they cite, never the writer's
reasoning. Its findings are advice for the review notes. A run that leaves no check.json is run once
more; when that also leaves none, the notes say the chronology was not checked. Never silent.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from packs.law_ca.chronology import cites, common, pages, reading, table
from workrunner.api import Ctx, Done, NeedHelp, Outcome

CHECK_CODES = ("not_on_page", "wrong_date", "wrong_provider", "another_patient", "misleading", "unclassified")


def _matter(ctx: Ctx) -> dict[str, Any]:
    return {"matter": ctx.inputs()["matter"]}


def _strings(value: Any) -> list[str] | None:
    return [str(x) for x in value] if isinstance(value, list) and all(isinstance(x, str) for x in value) else None


def _row(raw: Any, width: int) -> dict[str, Any] | None:
    if not isinstance(raw, dict):
        return None
    ids, cells = _strings(raw.get("entries")), _strings(raw.get("cells"))
    if ids is None or cells is None or len(cells) != width:
        return None
    facts = []
    for f in reading.as_list(raw.get("facts")):
        if isinstance(f, dict) and isinstance(f.get("value"), (str, int)) and not isinstance(f.get("value"), bool):
            if isinstance(f.get("file"), str) and type(f.get("page")) is int:
                facts.append({"value": str(f["value"]), "file": f["file"], "page": f["page"]})
    return {"entries": ids, "cells": cells, "facts": facts}


def shape(raw: Any) -> tuple[dict[str, Any] | None, str]:
    """rows.json as code uses it, or None and why it cannot be used."""
    if not isinstance(raw, dict):
        return None, "no rows.json"
    columns = _strings(raw.get("columns"))
    if not columns:
        return None, "rows.json names no columns"
    picks = [raw.get(k) for k in ("date_column", "summary_column", "source_column")]
    if any(type(p) is not int or not 0 <= p < len(columns) for p in picks) or len(set(picks)) != 3:
        return None, "rows.json's date, summary and source columns are not three of its columns"
    listed = raw.get("rows") if isinstance(raw.get("rows"), list) else None
    rows = [_row(r, len(columns)) for r in listed or []]
    if not rows or any(r is None for r in rows):
        return None, "rows.json has no rows, or a row whose cells do not match its columns"
    revises = raw.get("revises")
    out = {"columns": columns, "date_column": picks[0], "summary_column": picks[1], "source_column": picks[2]}
    return {**out, "rows": rows, "revises": revises if isinstance(revises, str) else None}, ""


def _document(ctx: Ctx, reply: dict[str, Any], written: dict[str, Any], revising: bool) -> tuple[Any, str]:
    """The Word file the rows go into, checked to hold their table: a kept reference, or the delivered name."""
    try:
        if revising:
            name = Path(written["revises"] or "").name
            folder = Path(str(ctx.read("delivered", _matter(ctx))["path"]))
            if not name or not (folder / name).is_file():
                return None, "rows.json names no chronology the firm has"
            data, made = (folder / name).read_bytes(), name
        else:
            made = next((f for f in reply.get("files") or [] if f.get("name") == "chronology.docx"), None)
            if made is None:
                return None, "no chronology.docx"
            data = ctx.kept(made)
        found = table.find(table.read_xml(data), written["columns"])
    except table.TableError as exc:
        return None, str(exc)[:300]
    if not found.data():
        return None, "the chronology's table has no row under its header"
    return made, ""


def write_step(ctx: Ctx) -> Outcome:
    held = ctx.result_of("whose")
    planned = ctx.result_of("pages")
    revising = ctx.inputs().get("revise") is True
    if not held["entries"]:
        return NeedHelp("no_entries", tried=f"{len(held['left_out'])} pages left out")
    fields = ("id", "date", "provider", "gist", "cites", "facts")
    entries = [{k: e[k] for k in fields} for e in held["entries"]]
    kept = common.keep_json(ctx, "entries.json", {"entries": entries, "groups": held["groups"]})
    reads: list[Any] = [common.ref(kept, "entries.json")]
    for source, name in (("firm_base", "base"), ("examples", "examples"), ("rules", "rules.txt")):
        reads.append({"source": source, "query": _matter(ctx), "as": name})
    if revising:
        reads.append({"source": "delivered", "query": _matter(ctx), "as": "delivered"})
    brief = common.brief("write_update" if revising else "write", planned["briefs"])
    reply = ctx.work(
        "write", brief, reads=reads, timeout_s=common.WRITE_TIMEOUT_S, max_cost_micros=common.WRITE_CEILING_MICROS
    )
    if not reply.get("ok") or reply.get("files_refused"):
        return NeedHelp("work_failed", tried=f"write: {reply.get('error_code') or 'output not stored'}")
    written, why = shape(common.json_out(ctx, reply, "rows.json"))
    if written is None:
        return NeedHelp("work_failed", tried=f"write: {why}")
    made, why = _document(ctx, reply, written, revising)
    if made is None:
        return NeedHelp("work_failed", tried=f"write: {why}")
    document = None if revising else common.ref(made)
    revises = made if revising else None
    return Done({**written, "document": document, "revises": revises, "usage_micros": common.usage(reply)})


def _views(ctx: Ctx, written: dict[str, Any], held: dict[str, Any]) -> tuple[list[dict[str, Any]], set[str]]:
    by_id = {e["id"]: e for e in held["entries"]}
    client = {k for k, v in held["verdicts"].items() if v["verdict"] == "client"}
    rows, cited = [], set()
    for i, row in enumerate(written["rows"]):
        found, _ = cites.row_cites(row, by_id, held["groups"], client)
        rows.append({"row": i + 1, "cells": row["cells"], "cites": found})
        cited |= {pages.key(c["file"], c["page"]) for c in found}
    return rows, cited


def _pages_view(
    ctx: Ctx, planned: dict[str, Any], cited: set[str]
) -> tuple[list[dict[str, Any]], list[Any], list[dict[str, Any]]]:
    """The cited pages as the check sees them: text, or picture; and those whose picture could not be made."""
    folder = Path(str(ctx.read("records", _matter(ctx))["path"]))
    listed, images, unshown = [], [], []
    for f in planned["inventory"]:
        for raw in f["pages"]:
            page = pages.from_json(raw)
            if page.key not in cited:
                continue
            if page.has_text:
                listed.append({"file": page.file, "page": page.page, "text": pages.text(folder, page)})
                continue
            shown = pages.picture(ctx, folder, page)
            if shown is None:
                unshown.append(pages.where(page))  # the check does not see it; the notes name it
                continue
            name = f"images/{len(images):05d}{shown[1]}"
            images.append(common.ref(dict(ctx.keep(name, shown[0]))))
            listed.append({"file": page.file, "page": page.page, "image": name})
    return listed, images, unshown


def _findings(raw: Any, count: int) -> list[dict[str, Any]]:
    out = []
    for f in raw:
        if not isinstance(f, dict):
            continue
        row = f.get("row") if type(f.get("row")) is int and 1 <= f["row"] <= count else None
        code = f.get("code") if f.get("code") in CHECK_CODES else "unclassified"
        out.append({"row": row, "code": code})
    return out


def check_step(ctx: Ctx) -> Outcome:
    written = ctx.result_of("write")
    held = ctx.result_of("whose")
    planned = ctx.result_of("pages")
    rows, cited = _views(ctx, written, held)
    listed, images, unshown = _pages_view(ctx, planned, cited)
    reads = [
        common.ref(common.keep_json(ctx, "rows.json", rows)),
        common.ref(common.keep_json(ctx, "pages.json", listed)),
        *images,
    ]
    brief = common.brief("check", planned["briefs"])
    spent = 0
    for key in ("check", "check:again"):  # a run that leaves no check.json is run once more
        reply = ctx.work(
            key, brief, reads=reads, timeout_s=common.CHECK_TIMEOUT_S, max_cost_micros=common.CHECK_CEILING_MICROS
        )
        spent += common.usage(reply)
        verdict = common.json_out(ctx, reply, "check.json")
        if isinstance(verdict, dict) and isinstance(verdict.get("findings"), list):
            findings = _findings(verdict["findings"], len(rows))
            return Done({"findings": findings, "unshown": unshown, "usage_micros": spent})
    return Done({"findings": [{"row": None, "code": "could_not_read"}], "unshown": unshown, "usage_micros": spent})
