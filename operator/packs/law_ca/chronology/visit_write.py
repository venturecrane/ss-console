"""The visit-facts method's writing and page check: the firm's form, each visit's entry from its rows, then
every entry checked against its pages by code. The ``write`` and ``check`` steps run these for a job of that
method (job.py), the chronology's one method.

``write`` (agent, then code):

1. The firm's form (key ``form``, brief ``form``): from the firm's base and examples, ``form.json``: the
   columns, which is the date, provider, summary and source column, the headings an entry is written under and the firm's word for the incident. A
   form that names no heading goes to help: code never invents a format.
2. Each visit's entry from its rows (``facts.finish.write_rows``): one write run per heading group (key
   ``write:<vid>.g<n>.write``, brief ``write_visit``), a repair run for rows left out or stated wrongly
   (``.repair``) and a shorten run for an entry over 1.1 times its ceiling (``.shorten``), with the code checks
   and endings between them; the entry in the house form (``facts.write.entry``), every citation written by
   code from the pages of its rows. A visit with no row whose pages carry care is written by the old route's
   prose writer instead (``visit_prose``, key ``prose:<vid>.<part>``). Either way a paragraph an earlier one
   of the visit already holds is removed by code (``repeats``), as the old route's assembly did.

``check`` (agent, then code): each PROSE entry through the page check (``pagecheck.run_visit``), and every entry
when ``PAGE_CHECK`` is on (it is off: the measured method ran none after the reviser), against its visit's
pages and its word ceiling (``pagecheck.words``: the firm's levers at the old route's defaults, as no firm
setting reaches the kind), with at most one repair run (key ``repair:<vid>``, brief ``repair``). An entry the check still holds
stops the job at help with ``entry_held``, naming the visit and what was not found on its pages: nothing is
filed. The result is the table's rows in the write step's shape, so ``cite``, ``exhibits`` and ``file`` read
them: one row per visit, its summary the entry's headings and paragraphs, its
Source cell written by ``cite`` from the visit's cited pages.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from packs.law_ca.chronology import cite_files, common, entry_parts as EP, repeats, short_form, values
from packs.law_ca.chronology import visit_prose as VP
from packs.law_ca.chronology.facts import briefs as FB, check as FC, finish as FF, write as FW
from packs.law_ca.chronology.facts import visit as FV
from packs.law_ca.chronology.pagecheck import check as PC
from packs.law_ca.chronology.pagecheck.entry import Entry, VisitPages
from packs.law_ca.chronology.visit_facts import packets_of, row_of
from packs.law_ca.chronology.visit_runs import Failed, Runs, Unread
from packs.law_ca.chronology.visit_steps import texts_of
from workrunner.api import Ctx, Done, NeedHelp, Outcome, Retry

#: The words a date cell holds for an entry of undated pages.
NO_DATE = "Date not stated"


def _matter(ctx: Ctx) -> dict[str, Any]:
    return {"matter": ctx.inputs()["matter"]}


def _strings(value: Any) -> list[str] | None:
    return [str(x) for x in value] if isinstance(value, list) and all(isinstance(x, str) for x in value) else None


def form_shape(raw: Any) -> tuple[dict[str, Any] | None, str]:
    """form.json as code uses it, or None and why it cannot be used."""
    if not isinstance(raw, dict) or not (columns := _strings(raw.get("columns"))):
        return None, "form.json names no columns"
    picks = [raw.get(k) for k in ("date_column", "summary_column", "source_column")]
    if any(type(p) is not int or not 0 <= p < len(columns) for p in picks) or len(set(picks)) != 3:
        return None, "form.json's date, summary and source columns are not three of its columns"
    provider = raw.get("provider_column")
    if provider is not None and (type(provider) is not int or not 0 <= provider < len(columns) or provider in picks):
        return None, "form.json's provider column is not another of its columns"
    headings = _strings(raw.get("headings"))
    if not headings:
        return None, "form.json names no heading an entry is written under"
    incident = raw.get("incident") if isinstance(raw.get("incident"), str) and raw["incident"].strip() else None
    if incident is None:
        return None, "form.json names no word for the incident"
    out = {"columns": columns, "date_column": picks[0], "summary_column": picks[1], "source_column": picks[2]}
    return {**out, "provider_column": provider, "headings": headings, "incident": incident.strip()}, ""


def _form(ctx: Ctx, runs: Runs) -> dict[str, Any]:
    """The firm's form (form.json alone); ``Failed`` when two runs left none usable.

    The form run's Word file is not asked for from briefs v5 on, and not read on any version: the chronology is
    built by code into the firm's base (compose_build.py) and filed from the compose step (filing.py), so the
    table the form once laid out was paid for and never used (2026-12-11). A v4 job's brief still asks for it;
    whatever it writes is ignored.
    """
    reads = [{"source": s, "query": _matter(ctx), "as": n} for s, n in (("firm_base", "base"), ("examples", "examples"), ("rules", "rules.txt"))]  # fmt: skip
    why = ""
    for key in ("form", "form:again"):
        reply = ctx.work(key, common.brief("form", runs.version), reads=reads, timeout_s=common.WRITE_TIMEOUT_S,
                         max_cost_micros=common.FORM_CEILING_MICROS)  # fmt: skip
        runs.spent += common.usage(reply)
        form, why = form_shape(common.json_out(ctx, reply, "form.json"))
        if form is not None:
            return form
        if not reply.get("ok") and reply.get("error_code") != "no_output":
            break
    raise Failed("form", why)


def _facts(rows: list[Any]) -> list[dict[str, Any]]:
    """The values a row's summary may state, each with the first page its row was read from (cite checks them)."""
    out = []
    for r in rows:
        for v in (r.value, r.when):
            if v and r.cites:
                out.append({"value": v, "file": r.cites[0][1], "page": r.cites[0][2]})
    return out


class _Writer:
    """The write step's state: the form, the runs, each visit's entry as it is written."""

    def __init__(self, ctx: Ctx, runs: Runs, form: dict[str, Any], version: str) -> None:
        self.ctx, self.runs, self.form = ctx, runs, form
        self.hd = FW.Headings(tuple(form["headings"]))
        brief = FB.write_visit(version, self.hd, form["incident"])
        self.brief = brief
        self.ask = runs.asker("write", "request.json", brief, FB.WRITE, common.VISIT_WRITE_CEILING_MICROS)
        self.prose_brief = VP.brief(version, form["headings"], form["incident"])
        self.entries: list[dict[str, Any]] = []
        self.texts: dict[str, str] = {}
        self.parts: dict[str, EP.Parts] = {}
        self.stats: dict[str, dict[str, Any]] = {}

    def _entry(self, v: dict[str, Any], cites: list[tuple[str, int]], facts: list[dict[str, Any]]) -> None:
        self.entries.append({"id": v["vid"], "date": v["date"], "provider": v["facility"],
                             "cites": [{"file": f, "page": p} for f, p in cites], "facts": facts})  # fmt: skip

    def prefetch(self, visits: list[dict[str, Any]], rows_of: dict[str, list[Any]]) -> None:
        """The firm's half-price batch, when it batches writing: every visit's first write asked at once; the
        writer then replays each, and asks its repairs and shortenings as it reaches them."""
        if not self.runs.direct or "write" not in self.runs.batch:
            return
        asks = []
        for v in visits:
            for key, text in FF.first_writes(rows_of.get(v["vid"]) or [], v["vid"], FC.WORDS_PER_ROW):
                reads = [self.runs.text_input("request.json", text)]
                asks += self.runs.asked(f"write:{key}", self.brief, reads, FB.WRITE)
        self.runs.prefetch(asks)

    def facts(self, v: dict[str, Any], rows: list[Any]) -> None:
        """The visit's entry from its rows (``facts.finish.write_rows``)."""
        iso = v["date"] or ""
        date = values.us_date(iso) if iso else NO_DATE
        w = FF.write_rows(self.ask, rows, self.hd, v["vid"], FC.WORDS_PER_ROW, [date, iso] if iso else [])
        facility = v["facility"] or "the facility named in the record"
        parts, dropped = repeats.parts_without_repeats(FW.entry_parts(date, facility, w.paras, {r.id: r for r in rows}))
        self.parts[v["vid"]], self.texts[v["vid"]] = parts, EP.render(parts)
        self._entry(v, list(dict.fromkeys((c[1], c[2]) for r in rows for c in r.cites)), _facts(rows))
        self.stats[v["vid"]] = {"words": w.words, "ceiling": w.ceiling, "calls": w.calls, "repaired": w.repaired,
                                "shortened": w.shortened, "appended": len(w.appended), "absent": len(w.absent),
                                "repeats_dropped": dropped}  # fmt: skip

    def prose(self, v: dict[str, Any], packets: list[Any], facts: bool) -> bool:
        """The visit's entry from the prose writer (``visit_prose``); False when it found no medical fact. When the
        visit's reading did give ``facts``, an answer that there are none is no answer: the visit is never left out."""
        text = VP.write(self.ctx, self.runs, v, packets, self.prose_brief, NO_DATE)
        if text is None and facts:
            raise Failed(f"prose:{v['vid']}", "no entry, though the visit's reading gave facts")
        if text is None:
            return False
        # The prose writer types each citation's file name: it is written as the records store it (201146: a
        # stored name's double space came back single, and the visit's citations matched no file).
        text = cite_files.canonical(text, {str(f) for f, _p in [*v["pages"], *v["cited"]]})
        self.texts[v["vid"]] = text
        self.parts[v["vid"]] = EP.parse(text, self.hd, EP.names_of([v])[v["vid"]])
        found = {k for _, para in self.parts[v["vid"]].paragraphs() for k in para.pages()}
        cited = sorted({(str(f), int(p)) for f, p in v["cited"] if (f, p) in found})
        self._entry(v, cited or [(str(f), int(p)) for f, p in v["pages"]], [])
        self.stats[v["vid"]] = {"prose": True}
        return True


def delivered(ctx: Ctx, form: dict[str, Any]) -> str:
    """An update's chronology as it stands on the matter: the one Word file of the delivered folder in the firm's
    short form (``short_form.problems``); the compose step inserts the new visits into it and it is filed as its
    new version. ``Failed`` when no file, or more than one, is it."""
    folder = Path(str(ctx.read("delivered", _matter(ctx))["path"]))
    found = [p.name for p in sorted(folder.iterdir())
             if p.is_file() and p.suffix.lower() == ".docx" and not short_form.problems(p.read_bytes())]  # fmt: skip
    if len(found) != 1:
        raise Failed("delivered", f"{len(found)} delivered chronologies are in the firm's short form, not one")
    return found[0]


def _gave_facts(merged: dict[str, Any], vid: str) -> bool:
    """Whether a visit written from its pages had a fact row all the same: of another chunk, or one dropped."""
    stats = merged["stats"][vid]
    return bool(stats["rows_out"] or stats["unparsed"])


def write_visits(ctx: Ctx) -> Outcome:
    planned, cut, merged = ctx.result_of("pages"), ctx.result_of("visits"), ctx.result_of("merge")
    runs = Runs.of(ctx, planned)
    rows_of = {vid: [row_of(r) for r in rs] for vid, rs in json.loads(ctx.kept(merged["rows"])).items()}
    prose = {n["vid"] for n in merged["no_row"] if n["why"] == FV.PROSE}
    packets = packets_of(ctx, cut)
    try:
        form = _form(ctx, runs)
        revises = delivered(ctx, form) if ctx.inputs().get("revise") is True else None
        w = _Writer(ctx, runs, form, planned["briefs"])
        w.prefetch(cut["visits"], rows_of)
        no_fact = []
        for v in cut["visits"]:
            if ctx.should_pause():
                return Retry()
            if rows_of.get(v["vid"]):
                try:
                    w.facts(v, rows_of[v["vid"]])
                except Unread:
                    w.prose(v, packets[v["vid"]], True)
            elif v["vid"] in prose and not w.prose(v, packets[v["vid"]], _gave_facts(merged, v["vid"])):
                no_fact.append(v["vid"])
    except Failed as exc:
        return NeedHelp("work_failed", tried=f"{exc.key}: {exc.why}")
    except VP.Held as exc:
        return NeedHelp("work_failed", tried=f"visit {v['vid']}: {exc}")
    if not w.entries:
        return NeedHelp("no_entries", tried=f"{len(cut['visits'])} visits, none with a fact row")
    # An update's rows go into the delivered chronology (``revises``), never into the form's new file.
    done = {"method": common.VISIT_FACTS, "form": form, "revises": revises}
    done |= {"entries": w.entries, "groups": [], "entry_texts": w.texts, "written": w.stats}
    done["entry_parts"] = EP.as_json(w.parts)
    by_vid = {v["vid"]: v for v in cut["visits"]}
    left = [n for n in merged["no_row"] if n["vid"] not in w.texts]
    done["no_row"] = [{"date": by_vid[n["vid"]]["date"], "provider": by_vid[n["vid"]]["facility"],
                       "why": FV.NO_FACT if n["vid"] in no_fact else n["why"]} for n in left]  # fmt: skip
    return Done({**done, "usage_micros": runs.spent})


def summary(entry: EP.Parts) -> str:
    """An entry's summary cell (``entry_parts.summary``)."""
    return EP.summary(entry)


def _visit_pages(v: dict[str, Any], texts: dict[str, str], near: list[list[Any]]) -> VisitPages:
    read = {(f, p) for f, p in v["pages"]}
    vp = VisitPages(v["vid"], v["date"] or "", v["facility"] or "", words=int(v.get("words") or 0))
    vp.pages = {(f, p): texts.get(f"{f}#{p}", "") for f, p in read}
    vp.names = {(f, p): f for f, p in read}
    vp.also = {(f, p) for f, p in v["cited"] if (f, p) not in read}
    vp.near = {(f, p): texts.get(f"{f}#{p}", "") for f, p in near}
    return vp


def _held_reason(v: dict[str, Any], r: Any) -> str:
    where = (
        f"visit {v['vid']} ({values.us_date(v['date']) if v['date'] else 'no date'}, {v['facility'] or 'no facility'})"
    )
    items = [f"{p['kind']}: {p['item']}" for p in r.problems if p["kind"] in PC.DEFAULT_HOLD]
    return f"{where}: not found on its pages after one repair: " + "; ".join(items[:6])


def _row(e: dict[str, Any], parts: EP.Parts, form: dict[str, Any]) -> dict[str, Any]:
    cells = [""] * len(form["columns"])
    cells[form["date_column"]] = values.us_date(e["date"]) if e["date"] else NO_DATE
    if form["provider_column"] is not None:
        cells[form["provider_column"]] = e["provider"] or ""
    cells[form["summary_column"]] = summary(parts)
    return {"entries": [e["id"]], "cells": cells, "facts": e["facts"]}


#: The page check of entries written from rows. OFF: the measured method (the workspace's copy B, 0.58% of key
#: facts missing) ran no page check after the reviser; it is turned on only if a practice run shows it helps. A
#: prose entry is checked either way: it has no rows, so nothing else checks its numbers against its pages.
PAGE_CHECK = False


def _page_check(ctx: Ctx, runs: Runs, cut: dict[str, Any], written: dict[str, Any], vids: set[str]) -> tuple[dict[str, str], dict[str, Any]] | Outcome:  # fmt: skip
    """Each entry of `vids` through the page check with its one repair run; help on an entry it still holds."""
    texts = texts_of(ctx, ctx.result_of("labels"))
    ask = runs.asker("repair", "request.json", FB.repair(runs.version), FB.REPAIR, common.REPAIR_CEILING_MICROS)
    by_vid = {v["vid"]: v for v in cut["visits"]}
    final, checked = {}, {}
    for vid, text in written["entry_texts"].items():
        if vid not in vids:
            continue
        v = by_vid[vid]
        e = Entry(text.split("\n\n"), vid, vid)
        r = PC.run_visit(e, _visit_pages(v, texts, cut["near"].get(vid, [])), {}, ask, vid)
        if PC.held(r, PC.DEFAULT_HOLD, 0):
            return NeedHelp("entry_held", tried=_held_reason(v, r))
        final[vid] = e.text
        checked[vid] = {"repaired": r.repaired, "widened": r.widened, "problems": len(r.problems)}
    return final, checked


def check_visits(ctx: Ctx) -> Outcome:
    planned, cut, written = ctx.result_of("pages"), ctx.result_of("visits"), ctx.result_of("revise")
    runs = Runs.of(ctx, planned)
    final, checked = dict(written["entry_texts"]), {}
    prose = {vid for vid, s in written["written"].items() if s.get("prose")}
    vids = set(final) if PAGE_CHECK else prose & set(final)
    if vids:
        try:
            got = _page_check(ctx, runs, cut, written, vids)
        except Failed as exc:
            return NeedHelp("work_failed", tried=f"{exc.key}: {exc.why}")
        if not isinstance(got, tuple):
            return got
        final |= got[0]
        checked = got[1]
    form = written["form"]
    hd, names = FW.Headings(tuple(form["headings"])), EP.names_of(cut["visits"])
    # A page-checked entry's text is the check's own (its repair writes the citations it adds): read once here.
    parts = EP.of_result(written, hd, names) | {vid: EP.parse(final[vid], hd, names[vid]) for vid in checked}
    rows = [_row(e, parts[e["id"]], form) for e in written["entries"]]
    spec = {k: form[k] for k in ("columns", "date_column", "summary_column", "source_column")}
    done = {**spec, "rows": rows, "revises": written["revises"]}
    done["entries"] = written["entries"]
    done |= {"groups": [], "entry_texts": final, "checked": checked, "no_row": written["no_row"]}
    done["entry_parts"] = EP.as_json(parts)
    return Done({**done, "method": common.VISIT_FACTS, "usage_micros": runs.spent})


__all__ = ["NO_DATE", "check_visits", "form_shape", "summary", "write_visits"]
