"""The ``file`` step: the chronology written, the review notes and billing worksheet made, each filed once.

A new chronology's rows go into the writer's document (update.render_new). An update's go into the
chronology as it stands on the matter now, read at this step, so the firm's own edits since the delivery
are kept and a document changed while the job ran is inserted into, never overwritten; a row it had that
would change refuses the filing (``chronology_rows_changed``). The chronology is filed as a new version
of the firm's file on an update (``revises``); the review notes are filed as the attorney's notes.

The result is what the seat's recorder reads: ``covered`` (the files read, each whose every page is in a
settled batch), ``read`` (the pages read of each), ``pages_read`` (their total: the pages debited) and
``usage_micros`` (what the runs reported spending; the runner's own record of the job's cost is the figure
that is billed).
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from packs.law_ca.chronology import finish, pages, paper, update, values, visit_steps
from packs.law_ca.chronology.table import TableError
from workrunner.api import Ctx, Done, NeedHelp, Outcome


def _where(f: dict[str, Any]) -> dict[str, Any]:
    return {"file": f["file"], "page": f["page"]}


def _shown(field: str, value: Any) -> str:
    if value is None:
        return "nothing readable"
    if field == "amount":
        return values.money(int(value))
    if field == "date":
        return values.us_date(str(value))
    return str(value)


def _label(cells: list[str], spec: dict[str, Any]) -> str:
    return f"{cells[spec['date_column']]} ({cells[spec['source_column']] or 'no source'})"


def _found(ctx: Ctx, words: dict[str, str]) -> dict[str, list[dict[str, Any]]]:
    """Everything the review notes list, in code's values; paper.py puts the kind's sentences to them."""
    held, written = ctx.result_of("whose"), finish.written(ctx)
    cited, checked, made = ctx.result_of("cite"), ctx.result_of("check"), ctx.result_of("exhibits")
    by_id = {e["id"]: e for e in held["entries"]}
    unconfirmed = [
        {**_where(c), "field": c["field"], "written": _shown(c["field"], c["written"])}
        | ({"matched": c["matched"]} if c.get("matched") else {})
        for c in cited["checks"]
        if c["outcome"] == "unconfirmed"
    ]
    unconfirmed += [
        {**_where(b), "field": "amount", "written": values.money(b["amount_cents"])}
        | ({"matched": b["matched"]} if b.get("matched") else {})
        for b in cited["billing"]
        if b["unconfirmed"]
    ]
    refused = []
    for r in held["refused"]:
        a, b = by_id.get(r["a"]), by_id.get(r["b"])
        if a and b:
            dates = {"date_a": values.us_date(a["date"]), "date_b": values.us_date(b["date"])}
            refused.append({"code": r["code"], **dates, "provider_a": a["provider"], "provider_b": b["provider"]})
    rows = written["rows"]
    checker = [
        {"code": f["code"], "row": _label(rows[f["row"] - 1]["cells"], written) if f["row"] else ""}
        for f in checked["findings"]
    ]
    return {
        "unconfirmed": unconfirmed,
        "from_image": [
            {"row": _label(r["cells"], written), "source": r["cells"][written["source_column"]]}
            for r in cited["rows"]
            if r["from_image"]
        ],
        "left_out": [{**_where(f), "code": f["code"]} for f in held["left_out"]]
        + [{**_where(u), "code": "unrenderable"} for u in ctx.result_of("pages").get("unshown") or []]
        + visit_steps.left_out(ctx),
        "unnamed_files": [{"file": f} for f in held["unnamed_files"]],
        "unreported_kept": held["unreported_kept"],
        "co_clients": [
            {"name": name, "pages": sum(len(f["pages"]) for f in files)}
            for name, files in held["co_client_pages"].items()
        ],
        "refused_merges": refused,
        "not_written": [_visit(m, words) for m in cited["not_written"]],
        "empty_reads": [_visit(m, words) for m in visit_steps.empty_reads(ctx)],
        "checker": checker,
        "unshown": _unshown(ctx),
        "exhibits_too_large": made["too_large"],
        "set_aside": ctx.result_of("pages")["set_aside"],
        "not_read": ctx.result_of("pages")["not_read"],
        "words": ctx.result_of("pages")["words"],
        "duplicates": _duplicates(ctx.result_of("pages")),
    }


def _unshown(ctx: Ctx) -> list[dict[str, Any]]:
    """Each page read whose picture could not be made to check its entries against (cite, check), once."""
    out: list[dict[str, Any]] = []
    for step in ("cite", "check"):
        for u in ctx.result_of(step).get("unshown") or []:
            page = {"file": u["file"], "page": u["page"]}
            if page not in out:
                out.append(page)
    return out


def _visit(m: dict[str, Any], words: dict[str, str]) -> dict[str, str]:
    """A visit as a notes line names it: its date as written ('' when it has none) and its provider."""
    return {"date": values.us_date(m["date"]) if m["date"] else "", "provider": m["provider"] or words["no_facility"]}


def _duplicates(planned: dict[str, Any]) -> list[dict[str, Any]]:
    """The duplicates of a file this job read, each with the kept file's name."""
    names = {f["file_id"]: f["file"] for f in planned["files"] if f.get("file_id")}
    return [{**d, "kept": names[d["duplicate_of"]]} for d in planned["duplicates"] if d["duplicate_of"] in names]


def _chronology(ctx: Ctx, words: dict[str, str]) -> tuple[bytes, str, str | None]:
    """The chronology's bytes, its name, and the delivered file it is a new version of (None when new)."""
    written, rows = finish.written(ctx), ctx.result_of("cite")["rows"]
    columns = written["columns"]
    if ctx.inputs().get("revise") is not True:
        name = words["chronology_file"].format(client=ctx.inputs()["client_name"])
        return update.render_new(ctx.kept(written["document"]), columns, rows), name, None
    folder = Path(str(ctx.read("delivered", {"matter": ctx.inputs()["matter"]})["path"]))
    name = str(written["revises"])
    data = update.insert((folder / name).read_bytes(), columns, written["date_column"], rows)
    return data, name, name


def _covered(planned: dict[str, Any], read: dict[str, Any]) -> list[dict[str, Any]]:
    """Each planned file whose every page is settled, with the pages read of it (what is debited).

    A page is settled when it is in a settled batch, or when the seat could not render it (``unshown``): such
    a page fails every time, and leaving its file uncovered had every later update read the file's other
    pages again, paid for, and insert their visits twice (second review, 2026-12-08). It is never debited:
    ``pages`` lists only the pages read. The notes name it to be read by hand. A file every page of which is
    unshown is covered with no page read (``pages`` empty): nothing of it is debited, and no later update
    plans it again, nor counts its pages against the allowance (third review, 2026-12-08).
    """
    done = len(read["batches"]) == len(planned["batches"])
    was_read = {pages.key(p["file"], p["page"]) for b in planned["batches"] for p in b["pages"]} if done else set()
    unshown = {pages.key(u["file"], u["page"]) for u in planned.get("unshown") or []} if done else set()
    out = []
    for f in planned["files"]:
        keys = {p["page"]: pages.key(f["file"], p["page"]) for p in f["pages"]}
        numbers = [n for n, k in keys.items() if k in was_read]
        if all(k in was_read or k in unshown for k in keys.values()):
            out.append({"file": f["file"], "file_id": f["file_id"], "pages": numbers} | _email(f))
    return out


def _email(f: dict[str, Any]) -> dict[str, Any]:
    """An email attachment's place in its email, for the delivery record to debit the email by."""
    if not f.get("parent_file_id"):
        return {}
    return {"parent_file_id": f["parent_file_id"], "page_offset": f.get("page_offset")}


def _usage(ctx: Ctx) -> int:
    steps = ("read", "labels", "facts", "write", "revise", "check", "cite")
    return sum(int(ctx.result_of(s).get("usage_micros") or 0) for s in steps)


def file_step(ctx: Ctx, words: dict[str, str]) -> Outcome:
    revising = ctx.inputs().get("revise") is True
    matter = str(ctx.inputs()["matter"])
    try:
        data, name, revises = _chronology(ctx, words)
    except update.Unchanged as exc:
        return NeedHelp("chronology_rows_changed", tried=str(exc))
    except (TableError, OSError) as exc:
        return NeedHelp("chronology_unreadable", tried=str(exc)[:300])
    suffix = "_update" if revising else ""
    documents = [{**dict(ctx.keep(name, data)), **({"revises": revises} if revises else {})}]
    notes = dict(ctx.keep(words[f"notes_file{suffix}"], paper.review_notes(words, _found(ctx, words))))
    documents.append({**notes, "role": "attorney_notes"})
    billing = ctx.result_of("cite")["billing"]
    if billing or not revising:
        documents.append(dict(ctx.keep(words[f"worksheet_file{suffix}"], paper.worksheet(words, billing))))
    exhibit_list = ctx.result_of("exhibits")["exhibits"]
    documents += [{k: x[k] for k in ("name", "sha256", "size")} for x in exhibit_list]
    for i, doc in enumerate(documents):
        payload = {"name": doc["name"], "sha256": doc["sha256"], "size": doc["size"], "matter": matter}
        payload |= {k: doc[k] for k in ("revises", "role") if k in doc}
        ctx.effect(f"file_document:{i}", matter, payload)
    planned = ctx.result_of("pages")
    covered = _covered(planned, ctx.result_of("read"))
    ids = {f["file_id"] for f in covered if f["file_id"]}
    # A duplicate is covered with the file whose bytes it is: the next update plans neither.
    twins = [{"file": d["file"], "file_id": d["file_id"]} for d in planned["duplicates"] if d["duplicate_of"] in ids]
    return Done(
        {
            "filed": len(documents),
            "documents": [d["name"] for d in documents],
            "covered": [{"file": f["file"], "file_id": f["file_id"]} for f in covered] + twins,
            "read": covered,
            "pages_read": sum(len(f["pages"]) for f in covered),
            # Pages read by whose they turned out to be. A co-client's pages are read in each client's job
            # (whose a page is is known only once it is read): the seat debits a page once per matter.
            "pages_read_by_verdict": ctx.result_of("whose")["by_verdict"],
            "co_client_pages": ctx.result_of("whose")["co_client_pages"],
            "usage_micros": _usage(ctx),
            "exhibits": [{"name": x["name"], "file": x["file"], "pages": x["pages"]} for x in exhibit_list],
        }
    )
