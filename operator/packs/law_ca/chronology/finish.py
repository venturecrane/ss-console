"""The code steps after the check: ``cite`` (citations and values against the pages), ``exhibits``, ``file``.

``cite`` holds the job only on a missing or impossible citation (cites.py). Every other doubt is written
into the chronology itself, on its row, in the kind's own words, and listed in the review notes. It pays
for image reads: every page that needs one (cites.needs_image) is read once, in groups of about 20 pages a
run (key ``images:<n>``, groups in page order, so a settled group replays), each under its own ceiling.
A run returns, per page, only the dates and amounts it sees as printed (and every number, for a page with
no text layer). A page the run left out reads as nothing seen, which confirms nothing.

``file`` writes the chronology (update.py), the review notes and the billing worksheet (paper.py), and
stages one filing per file through the Doorway, as the document job does. Its result is what the seat's
recorder needs: the files read and the pages read of each (every page of a file the plan read is in a
settled batch, so each such file is covered), and what the runs spent.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from packs.law_ca.chronology import compose_check as CC
from packs.law_ca.chronology import cite_files, cites, common, direct, exhibits, pages, values
from workrunner.api import Ctx, Done, NeedHelp, Outcome


def _matter(ctx: Ctx) -> str:
    return str(ctx.inputs()["matter"])


#: About this many cited pages go to one image-read run.
IMAGE_GROUP = 20


class Pages:
    """The records' pages as cite reads them: text layers, and one batched image read of each page asked for."""

    def __init__(self, ctx: Ctx, inventory: list[dict[str, Any]], version: str, calls: bool = False,
                 batch: frozenset[str] = frozenset()) -> None:  # fmt: skip
        self.ctx, self.version, self.direct, self.batch = ctx, version, calls, batch
        self.folder = Path(str(ctx.read("records", {"matter": _matter(ctx)})["path"]))
        self.pages = {p.key: p for f in inventory for p in map(pages.from_json, f["pages"])}
        self.wanted: list[str] = []
        self.seen: dict[str, dict[str, Any]] = {}
        self.spent = 0
        self.runs = 0
        #: Pages wanted whose picture the seat could not make: read as nothing seen, and named in the notes.
        self.unshown: list[dict[str, Any]] = []

    def text(self, k: str) -> str | None:
        page = self.pages[k]
        return pages.text(self.folder, page) if page.has_text else None

    def unshown_keys(self) -> set[str]:
        """The pages whose picture the seat could not make."""
        return {pages.key(u["file"], u["page"]) for u in self.unshown}

    def want(self, k: str) -> None:
        if k not in self.wanted:
            self.wanted.append(k)

    def _shown(self, wanted: list[str]) -> list[tuple[str, dict[str, Any]]]:
        """Each wanted page's picture kept under images/<n>, the seat rendering one on request; a page it
        cannot render is seen as nothing (which confirms nothing) and listed unshown."""
        out: list[tuple[str, dict[str, Any]]] = []
        for k in wanted:
            shown, why = pages.shown(self.ctx, self.folder, self.pages[k])
            if shown is None:
                self.seen[k] = {}
                # The seat's reason is kept, and a page with a text layer is still checked on it (check_value).
                text_checked = self.pages[k].has_text
                self.unshown.append(pages.where(self.pages[k]) | {"reason": why, "text_checked": text_checked})
                continue
            out.append((k, dict(self.ctx.keep(f"images/{len(out):05d}{shown[1]}", shown[0]))))
        return out

    def _groups(self) -> list[tuple[str, list[str], list[Any]]]:
        """(key, the group's pages, the run's inputs) of each image-read run, in page order."""
        order = sorted(self.wanted, key=lambda k: (self.pages[k].file, self.pages[k].page))
        out = []
        for g in range(0, len(order), IMAGE_GROUP):
            kept = self._shown(order[g : g + IMAGE_GROUP])
            if not kept:
                continue
            group, refs = [k for k, _ in kept], [r for _, r in kept]
            listed = [
                {"file": self.pages[k].file, "page": self.pages[k].page, "image": r["name"]}
                | {"numbers_too": not self.pages[k].has_text}
                for k, r in zip(group, refs, strict=True)
            ]
            reads = [common.ref(common.keep_json(self.ctx, "pages.json", listed), "pages.json"), *refs]
            out.append((f"images:{g // IMAGE_GROUP}", group, reads))
        return out

    def read_images(self) -> None:
        """One run per group of wanted pages, in page order; what each saw, by page. Where the firm batches the
        cite step (``cite``), every run is asked at once first, at half price, and each is then replayed."""
        runs = self._groups()
        brief = common.brief("image", self.version)
        if self.direct and "cite" in self.batch:
            direct.prefetch(self.ctx, [(key, direct.request(self.ctx, key, brief, reads, "seen.json"))
                                       for key, _g, reads in runs], self.batch)  # fmt: skip
        for key, group, reads in runs:
            reply = direct.work(
                self.ctx,
                key,
                brief,
                reads=reads,
                answer="seen.json",
                timeout_s=common.IMAGE_TIMEOUT_S,
                max_cost_micros=common.IMAGE_CEILING_MICROS,
                direct=self.direct,
            )
            self.spent += common.usage(reply)
            self.runs += 1
            seen = common.json_out(self.ctx, reply, "seen.json")
            got = seen.get("pages") if isinstance(seen, dict) else None
            by_page = {
                pages.key(p["file"], p["page"]): p
                for p in (got if isinstance(got, list) else [])
                if isinstance(p, dict) and isinstance(p.get("file"), str) and type(p.get("page")) is int
            }
            for k in group:
                self.seen[k] = by_page.get(k, {})


def plan_value(src: Pages, field: str, written: Any, cite: dict[str, Any]) -> dict[str, Any]:
    """One value to check, its page's image wanted when the rule says so."""
    k = pages.key(cite["file"], cite["page"])
    if cites.needs_image(field, src.pages[k].has_text):
        src.want(k)
    return {"field": field, "written": written, "file": cite["file"], "page": cite["page"]}


def check_value(src: Pages, planned: dict[str, Any]) -> dict[str, Any]:
    """One value against its page: as written, its text layer, and the image read when the rule asks one."""
    field, written = planned["field"], planned["written"]
    k = pages.key(planned["file"], planned["page"])
    has_text = src.pages[k].has_text
    on_text = cites.on_text(field, src.text(k))
    # A stated date is read off whatever the page shows: an image read made for the row's own date counts too.
    wanted = cites.needs_image(field, has_text) or field == cites.STATED_DATE
    seen = src.seen.get(k) if wanted else None
    if has_text and k in src.unshown_keys() and field in cites.ON_THE_IMAGE:
        # Its picture could not be made: the text layer is what can be read of the page, so the value is checked
        # there rather than marked unconfirmed for want of a picture.
        ok = written is not None and written in on_text
        found = {"outcome": "stands" if ok else "unconfirmed", "value": written, "image_reads": 0, "on_text": True}
    else:
        found = cites.judge_seen(field, written, has_text, on_text, seen, planned.get("line_date"))
    return {**found, **planned, "from_image": not has_text}


def _fact_field(value: str, summary: str) -> tuple[str, Any] | None:
    """A fact the summary states, as (field, value); None for one it does not state. A date is a STATED date:
    only the row's own visit date is held to the page's date of service (_row_checks), never a date a fact
    states (an MRI's day named in a follow-up note)."""
    when = values.date_of(value)
    if when is not None:
        return (cites.STATED_DATE, when) if when in values.dates_in(summary) else None
    number = values.number_of(value)
    if number is not None and number in values.numbers_in(summary):
        return "number", number
    return None


def _row_checks(
    src: Pages, row: dict[str, Any], found: list[dict[str, Any]], spec: dict[str, Any]
) -> list[dict[str, Any]]:
    cells = row["cells"]
    written_date = values.date_of(cells[spec["date_column"]])
    texts = {pages.key(c["file"], c["page"]): src.text(pages.key(c["file"], c["page"])) for c in found}
    # An entry of undated pages states no date: there is none to confirm.
    out = (
        []
        if row["date"] is None
        else [plan_value(src, "date", written_date, cites.date_page(found, written_date, texts))]
    )
    summary = cells[spec["summary_column"]]
    for fact in row["facts"]:
        pair = _fact_field(fact["value"], summary)
        if pair is None:
            continue
        cite = {"file": fact["file"], "page": fact["page"]}
        if cite not in found:
            out.append({"field": pair[0], "written": pair[1], **cite, "outcome": "unconfirmed", "image_reads": 0})
            continue
        out.append(plan_value(src, pair[0], pair[1], cite))
    return out


def _mark(row: dict[str, Any], checks: list[dict[str, Any]], spec: dict[str, Any], words: dict[str, str]) -> tuple[list[str], list[str]]:  # fmt: skip
    """The row's cells with its Source cell and its marks written, and the marks themselves: a later step reads
    them from the row, never from the end of the summary cell (a mark names its source, and a file name can hold
    a bracket)."""
    cells = list(row["cells"])
    source = cites.source_text(row["cites"])
    cells[spec["source_column"]] = source
    marks = []
    if any(not c.get("has_text", True) for c in row["page_kinds"]):
        marks.append(words["mark_from_image"])
    if any(c["outcome"] == "unconfirmed" for c in checks):
        marks.append(words["mark_unconfirmed"].format(source=source))
    summary = cells[spec["summary_column"]].rstrip()
    cells[spec["summary_column"]] = " ".join([summary, *marks]) if marks else summary
    return cells, marks


def _judged(src: Pages, planned: dict[str, Any]) -> dict[str, Any]:
    return planned if "outcome" in planned else check_value(src, planned)


def written(ctx: Ctx) -> dict[str, Any]:
    """The table's rows as measured: the ``measure`` result, the check step's table with any entry its repair
    round changed (measure.py), carrying the bar's counts."""
    return ctx.result_of("measure")


def _entries(rows_from: dict[str, Any]) -> tuple[list[dict[str, Any]], list[Any]]:
    """The entries the rows are written from, one per visit, written by code, and the groups (none)."""
    return rows_from["entries"], rows_from["groups"]


def _earliest(dates: list[str | None]) -> str | None:
    known = [d for d in dates if d]
    return min(known) if known else None


def cite_step(ctx: Ctx, words: dict[str, str]) -> Outcome:
    planned, held, written_rows = ctx.result_of("pages"), ctx.result_of("whose"), written(ctx)
    entries, groups = _entries(written_rows)
    # Every file a row cites is a file of the records (cite_files.py): a duplicate or a copy's name is mapped to
    # its listed file, and a row citing anything else is dropped with its reason, never composed (201146).
    texts = written_rows.get("entry_texts") or {}
    kept_rows, entries, alias, dropped = cite_files.hold_to_records(written_rows["rows"], entries, texts, planned)
    by_id = {e["id"]: e for e in entries}
    client = {k for k, v in held["verdicts"].items() if v["verdict"] == "client"}
    calls = direct.on(ctx, planned)
    batch = frozenset(direct.route(ctx)["batch"]) if calls else frozenset()
    src = Pages(ctx, planned["inventory"], planned["briefs"], calls, batch)
    rows, checks, holds = [], [], []
    for i, row in enumerate(kept_rows):
        found, code = cites.row_cites(row, by_id, groups, client)
        if code is not None:
            holds.append({"row": i + 1, "code": code, "entries": row["entries"]})
            continue
        kinds = [{"has_text": src.pages[pages.key(c["file"], c["page"])].has_text} for c in found]
        rows.append(
            {**row, "cites": found, "page_kinds": kinds, "date": _earliest([by_id[e]["date"] for e in row["entries"]])}
        )
        checks += [{**c, "row": len(rows)} for c in _row_checks(src, rows[-1], found, written_rows)]
    if holds:
        ctx.save({"holds": holds})
        first = holds[0]
        return NeedHelp(first["code"], tried=f"{len(holds)} rows; row {first['row']} names {first['entries']}")
    billing = [
        {**line, "check": plan_value(src, "amount", line["amount_cents"], line) | {"line_date": line.get("date")}}
        for line in held["billing"]
    ]
    src.read_images()
    checks = [_judged(src, c) for c in checks]
    judged = [_judged(src, b["check"]) for b in billing]
    billing = [
        {**{k: v for k, v in b.items() if k != "check"}, "unconfirmed": j["outcome"] != "stands"}
        | ({"matched": j["matched"]} if j.get("matched") else {})
        | ({"charged": True} if j.get("charged") else {})
        for b, j in zip(billing, judged, strict=True)
    ]
    finished = []
    for n, row in enumerate(rows, start=1):
        mine = [c for c in checks if c["row"] == n]
        from_image = any(not k["has_text"] for k in row["page_kinds"])
        cells, marks = _mark(row, mine, written_rows, words)
        finished.append({k: row[k] for k in ("entries", "cites", "date")}
                        | {"cells": cells, "marks": marks, "from_image": from_image})  # fmt: skip
    written_ids = {e for r in rows for e in r["entries"]}
    missing = [{"date": e["date"], "provider": e["provider"], "vid": e["id"]} for e in entries
               if e["id"] not in written_ids]  # fmt: skip
    missing += [{"date": n["date"], "provider": n["provider"]} for n in written_rows.get("no_row") or []]
    done = {"rows": finished, "checks": checks, "billing": billing, "not_written": missing}
    done |= {"file_alias": alias, "dropped": dropped}
    return Done(
        {
            **done,
            "image_reads": len(src.seen),
            "image_runs": src.runs,
            "unshown": src.unshown,
            "usage_micros": src.spent,
        }
    )


def exhibits_step(ctx: Ctx) -> Outcome:
    """One exhibit per provider, the firm's standard (exhibits.py): every page of each cited file."""
    rows = ctx.result_of("cite")["rows"]
    start = 1
    if ctx.inputs().get("revise") is True:
        folder = Path(str(ctx.read("delivered", {"matter": _matter(ctx)})["path"]))
        records = Path(str(ctx.read("records", {"matter": _matter(ctx)})["path"]))
        names = [p.name for p in folder.iterdir() if p.is_file()] + pages.own_delivery(records)
        # The delivered chronology's own exhibit list counts too: new exhibits never reuse a number it names,
        # even when its exhibit files are not beside it (compose_check refuses a number listed twice).
        listed = [
            n for p in folder.iterdir() if p.suffix.lower() == ".docx" for n, _ in CC.listed_exhibits(p.read_bytes())
        ]
        start = max([exhibits.first_number(names), *(n + 1 for n in listed)])
    whole = {f["file"]: [int(p["page"]) for p in f["pages"]] for f in ctx.result_of("pages")["inventory"]}
    # Each file's provider as the group step settled it: code's first pass, the agent's checked groups.
    grouped = ctx.result_of("group")
    billing = ctx.result_of("cite")["billing"]
    alias = ctx.result_of("cite").get("file_alias") or {}
    listed = set(whole)
    entries = [
        {**e, "cites": [{**c, "file": alias.get(c["file"], c["file"])} for c in e.get("cites") or []
                        if alias.get(c["file"], c["file"]) in listed]}
        for e in written(ctx)["entries"]
    ]  # fmt: skip
    made = exhibits.make(ctx, _matter(ctx), rows, entries, whole, start, grouped["file_provider"], billing,
                         grouped.get("file_first"))  # fmt: skip
    return Done(made)
