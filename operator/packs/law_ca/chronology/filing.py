"""The ``file`` step: the chronology written, the review notes and billing worksheet made, each filed once.

Before anything is filed, code holds a chronology whose exhibits are missing or do not agree with it
(``exhibits_missing``, exhibits.missing): no exhibit made for its rows; a title without its date span (one date, or two); a
citation not written ``(Exhibit N - p. X)``, or naming an exhibit or page no exhibit filed with it holds; an
Exhibit List not exactly the filed exhibits' titles, or listing one never cited (2026-12-10: chronologies
reached the firm with no exhibits at all).

The chronology is the one the ``compose`` step wrote in the firm's short form and code checked (compose.py):
on an update, into the chronology as it stood on the matter when that step read it, every row it had proven
unchanged. It is filed as a new version of the firm's file on an update (``revises``); the review notes are
filed as the attorney's notes.

The result is what the seat's recorder reads: ``covered`` (the files read, each whose every page is in a
settled batch), ``read`` (the pages read of each), ``pages_read`` (their total: the pages debited) and
``usage_micros`` (what the runs reported spending; the runner's own record of the job's cost is the figure
that is billed).
"""

from __future__ import annotations

import html
import io
import re
import zipfile
from typing import Any

from packs.law_ca.chronology import compose_check as CC
from packs.law_ca.chronology import cites, compose, coverage, exhibits, finish, pages, paper, table, values, visit_steps
from packs.law_ca.chronology import provider_groups as PG
from records_contract import exhibits as EX
from workrunner.api import Ctx, Done, NeedHelp, Outcome


def _where(f: dict[str, Any]) -> dict[str, Any]:
    return {"file": f["file"], "page": f["page"]}


def _shown(field: str, value: Any) -> str:
    if value is None:
        return "nothing readable"
    if field == "amount":
        return values.money(int(value))
    if field in ("date", cites.STATED_DATE):
        return values.us_date(str(value))
    return str(value)


#: The notes name a stated date as a date: the sentence is the same, only what it was checked against differs.
_NOTED = {cites.STATED_DATE: "date"}


def _label(cells: list[str], spec: dict[str, Any]) -> str:
    return f"{cells[spec['date_column']]} ({cells[spec['source_column']] or 'no source'})"


def _found(ctx: Ctx, words: dict[str, str]) -> dict[str, list[dict[str, Any]]]:
    """Everything the review notes list, in code's values; paper.py puts the kind's sentences to them."""
    held, written = ctx.result_of("whose"), finish.written(ctx)
    cited, made = ctx.result_of("cite"), ctx.result_of("exhibits")
    unconfirmed = [
        {**_where(c), "field": _NOTED.get(c["field"], c["field"]), "written": _shown(c["field"], c["written"])}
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
    return {
        # The bar with the chronology's own count of visits, so its lead says how many of them were read.
        "bar": [{**written["bar"], "visits_all": len(written.get("entries") or [])}],
        "unconfirmed": unconfirmed,
        "unread_billing": [{**_where(b), "written": b["unread"]} for b in held.get("unread_billing") or []],
        "from_image": [
            {"row": _label(r["cells"], written), "source": r["cells"][written["source_column"]]}
            for r in cited["rows"]
            if r["from_image"]
        ],
        "left_out": [{**_where(f), "code": f["code"]} for f in held["left_out"]]
        + [{**_where(u), "code": "unrenderable"} for u in ctx.result_of("pages").get("unshown") or []]
        + visit_steps.left_out(ctx)
        + coverage.billing_left_out(_coverage_results(ctx)),
        "unnamed_files": [{"file": f} for f in held["unnamed_files"]],
        "unreported_kept": held["unreported_kept"],
        "co_clients": [
            {"name": name, "pages": sum(len(f["pages"]) for f in files)}
            for name, files in held["co_client_pages"].items()
        ],
        "not_written": [_visit(m, words) for m in cited["not_written"]],
        "empty_reads": [_visit(m, words) for m in visit_steps.empty_reads(ctx)],
        "unshown": _unshown(ctx),
        "exhibits_too_large": made["too_large"],
        "set_aside": ctx.result_of("pages")["set_aside"],
        "not_read": ctx.result_of("pages")["not_read"],
        "words": ctx.result_of("pages")["words"],
        "duplicates": _duplicates(ctx.result_of("pages")),
        # The level the exhibits were grouped at, counted from the firm's own exhibit lists (provider_groups.py).
        "grouping": [ctx.result_of("group")["level"]] if ctx.result_of("group").get("level") else [],
    }


def _with_provider(ctx: Ctx, billing: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Each billed line with the provider its file was grouped under (none when unattributed): the worksheet
    never takes two providers' lines for one charge."""
    named = ctx.result_of("group").get("file_provider") or {}
    out = []
    for line in billing:
        provider = named.get(line["file"])
        out.append({**line, "provider": provider if provider and provider != EX.UNATTRIBUTED else None})
    return out


def _unshown(ctx: Ctx) -> list[dict[str, Any]]:
    """Each page read whose picture could not be made to check its entries against (cite, check), once."""
    out: list[dict[str, Any]] = []
    for step in ("cite", "check"):
        for u in ctx.result_of(step).get("unshown") or []:
            if all(_where(o) != _where(u) for o in out):
                out.append({**_where(u), **{k: u[k] for k in ("reason", "text_checked") if k in u}})
    return out


def _visit(m: dict[str, Any], words: dict[str, str]) -> dict[str, str]:
    """A visit as a notes line names it: its date as written ('' when it has none) and its provider."""
    return {"date": values.us_date(m["date"]) if m["date"] else "", "provider": m["provider"] or words["no_facility"]}


def _duplicates(planned: dict[str, Any]) -> list[dict[str, Any]]:
    """The duplicates of a file this job read, each with the kept file's name."""
    names = {f["file_id"]: f["file"] for f in planned["files"] if f.get("file_id")}
    return [{**d, "kept": names[d["duplicate_of"]]} for d in planned["duplicates"] if d["duplicate_of"] in names]


def _chronology(ctx: Ctx, words: dict[str, str]) -> tuple[bytes, str, str | None]:
    """The chronology's bytes as composed in the firm's short form and checked by code (compose.py), its name,
    and the delivered file it is a new version of (None when new)."""
    data = ctx.kept(ctx.result_of("compose")["document"])
    if ctx.inputs().get("revise") is not True:
        return data, words["chronology_file"].format(client=ctx.inputs()["client_name"]), None
    name = str(finish.written(ctx)["revises"])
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
    steps = ("read", "labels", "facts", "write", "revise", "check", "measure", "cite", "compose")
    return sum(int(ctx.result_of(s).get("usage_micros") or 0) for s in steps)


#: The stop of a chronology whose citations its exhibits do not hold (exhibits.missing).
EXHIBITS_MISSING = "exhibits_missing"


def _exhibits_held(ctx: Ctx, data: bytes, revising: bool) -> list[str]:
    """What keeps the chronology from being filed with its exhibits (exhibits.missing): [] when its citations,
    its Exhibit List and the exhibits filed with it agree. On an update, the numbers the delivered chronology's
    own Exhibit List names were filed before and stand as the firm has them."""
    made = ctx.result_of("exhibits")["exhibits"]
    delivered: set[int] = set()
    if revising:
        delivered = {n for n, _ in CC.listed_exhibits(compose.delivered_now(ctx, finish.written(ctx)) or b"")}
    text = table.text_of(table.read_xml(data))
    listed = CC.listed_exhibits(data)
    return exhibits.missing(text, listed, made, delivered, rows=len(ctx.result_of("cite")["rows"]))


def _coverage_results(ctx: Ctx) -> dict[str, Any]:
    return {k: ctx.result_of(k) for k in ("pages", "whose", "visits", "measure", "cite", "exhibits")}


def _unaccounted(ctx: Ctx) -> list[dict[str, Any]]:
    """The client's read pages the chronology, its exhibits, notes and worksheet do not hold (coverage.py)."""
    return coverage.unaccounted(_coverage_results(ctx), visit_steps.left_out(ctx))


_TAG = re.compile(r"<[^>]+>")
_BREAK = re.compile(r"</w:p>|</w:tc>|<w:tab/>|<w:br/>|</si>|</c>")


def _doc_text(doc: bytes) -> str:
    """Every word of a written Word or Excel file, from every part (body, headers, footers, notes, cells)."""
    try:
        with zipfile.ZipFile(io.BytesIO(doc)) as z:
            parts = [z.read(n).decode("utf-8", "replace") for n in z.namelist() if n.endswith(".xml")]
    except zipfile.BadZipFile:
        return doc.decode("utf-8", "replace")
    return " ".join(html.unescape(_TAG.sub("", _BREAK.sub(" ", x))) for x in parts)


def unsafe_in(ctx: Ctx, docs: list[bytes], names: list[str]) -> int:
    """How many of the job's flagged strings (each name the group step flagged: the client's name in a provider
    name, a form's title) appear anywhere the firm reads: the chronology's every part (titles, exhibit list,
    prose), the review notes, the worksheet, the exhibits' file names. The client's own name alone is expected in
    a chronology (its title, its records); a flagged name is never (202924: a form title holding the client's
    name was replaced as a title, and its text could still have reached the prose)."""
    flagged = [" ".join(f.split()).casefold() for f in ctx.result_of("group").get("flagged") or [] if f.strip()]
    if not flagged:
        return 0
    seen = " \n ".join(" ".join(t.split()).casefold() for t in [*map(_doc_text, docs), *names])
    return sum(1 for f in flagged if f in seen)


def file_step(ctx: Ctx, words: dict[str, str]) -> Outcome:
    revising = ctx.inputs().get("revise") is True
    matter = str(ctx.inputs()["matter"])
    data, name, revises = _chronology(ctx, words)
    lost = _unaccounted(ctx)
    if lost:
        # Nothing is filed: a page read as the client's that ends in no entry, exhibit, note or worksheet line
        # would leave the firm a chronology silently short of its records (coverage.py, 2026-12-16).
        ctx.save({"unaccounted": lost})
        return NeedHelp(coverage.STOP, tried=coverage.reason(lost))
    rows, visits = coverage.undated(ctx.result_of("cite"))
    if rows or visits:
        # Nothing is filed: an entry under "Date not stated", or a visit never written, is a chronology not done.
        return NeedHelp(coverage.UNDATED, tried=coverage.undated_reason(rows, visits))
    held = _exhibits_held(ctx, data, revising)
    if held:
        # Nothing is filed: a chronology whose exhibits are missing is not one the firm can use (2026-12-10).
        return NeedHelp(EXHIBITS_MISSING, tried="; ".join(held)[:900])
    suffix = "_update" if revising else ""
    notes_doc = paper.review_notes(words, _found(ctx, words))
    billing = _with_provider(ctx, ctx.result_of("cite")["billing"])
    sheet = paper.worksheet(words, billing) if billing or not revising else None
    exhibit_list = ctx.result_of("exhibits")["exhibits"]
    found = unsafe_in(ctx, [data, notes_doc, *([sheet] if sheet else [])], [x["name"] for x in exhibit_list])
    if found:
        # Nothing is filed: a flagged string (a form's title holding the client's name) is in what the firm reads.
        return NeedHelp(PG.UNSAFE, tried=f"{found} flagged names appear in the chronology, its notes or exhibits")
    documents = [{**dict(ctx.keep(name, data)), **({"revises": revises} if revises else {})}]
    notes = dict(ctx.keep(words[f"notes_file{suffix}"], notes_doc))
    documents.append({**notes, "role": "attorney_notes"})
    if sheet is not None:
        documents.append(dict(ctx.keep(words[f"worksheet_file{suffix}"], sheet)))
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
            "exhibits": [
                {"name": x["name"], "file": x["file"], "files": x.get("files") or [x["file"]], "pages": x["pages"]}
                for x in exhibit_list
            ],
            # Provider names merged as one provider, each with its rule and evidence (provider_merge.py).
            "provider_merges": ctx.result_of("group").get("code_merges") or [],
            "provider_groups": ctx.result_of("group").get("groups") or [],
            "provider_level": ctx.result_of("group").get("level"),
            # The bar the chronology met before it was filed (measure.py): the delivery record carries it.
            "bar": finish.written(ctx)["bar"],
        }
    )
