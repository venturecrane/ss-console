"""The compose step: code builds the chronology, one agent run writes only the narrative code cannot. Briefs v5 on.

WHY (Captain, 2026-12-11: cut the cost of the chronology). The run that wrote the whole short form
(compose.py, still the step of a job planned on briefs before v5) retyped every Medical Summary row code
already held, and code then overwrote and checked each one; an update retyped the whole delivered chronology to
insert its new visits. Measured on one workspace job: most of the run's writing was rows it could not change.

THE RUN (key ``compose``, brief ``compose`` v5). Given the firm's base, its finished examples and rules, and a
short job.json (the client and the day, the records read and the only counts it may state, the ICD codes and the
visit paragraphs that state each, and on an update the delivered narrative as it reads), it writes
``narrative.json`` with only the parts the job asks for (``compose_build.Plan``):

* a new chronology: the title, the Records Reviewed and Limitations lines, and the Diagnostic Highlights rows
  (or, when the records state no ICD code, its note line);
* an update: the Records Reviewed and Limitations lines (the new records change them) and Diagnostic Highlights
  rows only for codes the delivered chronology does not yet state. The title and every other delivered word
  are not asked for and stay byte for byte as delivered.

CODE (``compose_build.build``) writes everything else from its own values (the Medical Summary rows, the gap
lines, the Past Treatment History and the Exhibit List) into the base, or into the delivered chronology as it
stands, and puts the run's parts where they go. ``compose_check`` then holds the document to code's values as
before: the sections in order, the Medical Summary exactly code's visits (every delivered row unchanged and in
order), the exhibit list exactly code's exhibits, every date and number one the job states, no placeholder. A
refused narrative gets ONE repair run (``compose:repair``: the same inputs, what was refused and its answer as
written); a second refusal holds the job ``layout_refused``. Nothing is filed until the check passes.
"""

from __future__ import annotations

import json
from typing import Any

from packs.law_ca.chronology import diagnoses as DX
from packs.law_ca.chronology import common, compose as C, compose_build as CB, compose_check as CC, finish, table
from workrunner.api import Ctx, Done, NeedHelp, Outcome

ANSWER = "narrative.json"
#: The first brief version on which the run writes only the narrative; an earlier job keeps compose.py's run.
FROM = 5
ENDING = (
    f"End with {ANSWER}. If you cannot make it, write reason.txt in the same folder instead, one line saying what "
    "stopped you, and nothing else."
)


def _number(version: str) -> int:
    return int(version.lstrip("v"))


def _section_text(xml: str, name: str) -> str:
    span = CB.regions(xml)[name]
    return table.text_of(xml[span.start : span.end])


def plan_of(exp: CC.Expected, delivered_xml: str | None) -> CB.Plan:
    """What the run writes: a new chronology's three narrative parts; an update's records lines, and rows only for
    the ICD codes its delivered Diagnostic Highlights does not state."""
    if delivered_xml is None:
        return CB.Plan(update=False, title=True, records=True, diagnostic="rows" if exp.icd else "note",
                       codes=sorted(exp.icd))  # fmt: skip
    had = set(CC.ICD.findall(_section_text(delivered_xml, CC.DIAGNOSTIC)))
    new = sorted(exp.icd - had)
    return CB.Plan(update=True, title=False, records=True, diagnostic=("append" if had else "replace") if new else "",
                   codes=new)  # fmt: skip


def widen(exp: CC.Expected, delivered_xml: str) -> None:
    """An update: the delivered chronology's own ICD codes and record counts are ones code already vouched for."""
    exp.icd |= set(CC.ICD.findall(_section_text(delivered_xml, CC.DIAGNOSTIC)))
    exp.record_pool |= CC.pool_of([_section_text(delivered_xml, CC.RECORDS)])


def mentions(visits: list[dict[str, Any]], codes: list[str]) -> dict[str, list[dict[str, str]]]:
    """Each ICD code's visit paragraphs that state it, with the visit's date and provider."""
    out: dict[str, list[dict[str, str]]] = {c: [] for c in codes}
    for v in visits:
        for _h, text in v["paragraphs"]:
            said = set(CC.ICD.findall(text)) | set(DX.codes_in(text, DX.ICD_KIND))  # "s13.4xxa", "M5412" too
            for code in sorted(said & set(codes)):
                provider = v["left"][1] if len(v["left"]) > 1 else ""
                out[code].append({"date": v["left"][0], "provider": provider, "text": text})
    return out


def narrative_job(full: dict[str, Any], plan: CB.Plan, xml: str) -> dict[str, Any]:
    """job.json: only what the narrative parts need, never the Medical Summary's rows."""
    c = full["content"]
    job: dict[str, Any] = {
        "client": full["client"], "prepared": full["prepared"], "write": plan.keys(), "records": c["records"],
        "record_counts": c["record_counts"], "icd_codes": plan.codes, "icd_mentions": mentions(c["visits"], plan.codes),
        "diagnostic_columns": CB.header_of(xml, CC.DIAGNOSTIC),
    }  # fmt: skip
    if plan.update:
        job["delivered"] = {"title": CB.lines_of(xml, ""), "records": CB.lines_of(xml, CC.RECORDS),
                            "diagnostic": _section_text(xml, CC.DIAGNOSTIC)}  # fmt: skip
    return job


def _lines(value: Any) -> list[str] | None:
    if not isinstance(value, list) or not value or not all(isinstance(x, str) and x.strip() for x in value):
        return None
    return [" ".join(x.split()) for x in value]


def _rows(value: Any, columns: int, codes: list[str]) -> list[list[str]] | None:
    if not isinstance(value, list) or not value:
        return None
    if not all(isinstance(r, list) and len(r) == columns and all(isinstance(x, str) for x in r) for r in value):
        return None
    stated = set(CC.ICD.findall(json.dumps(value)))
    return [[" ".join(x.split()) for x in r] for r in value] if set(codes) <= stated else None


def shape(raw: Any, plan: CB.Plan, columns: int) -> tuple[dict[str, Any] | None, list[str]]:
    """narrative.json as code puts it in, or None and what keeps it out. Only the keys the plan asked are read."""
    if not isinstance(raw, dict):
        return None, [f"no {ANSWER} was written, or it is not one JSON object"]
    out: dict[str, Any] = {}
    why: list[str] = []
    for key in plan.keys():
        if key == "diagnostic_note":
            got: Any = " ".join(raw[key].split()) if isinstance(raw.get(key), str) and raw[key].strip() else None
        elif key == "diagnostic":
            got = _rows(raw.get(key), columns, plan.codes)
        else:
            got = _lines(raw.get(key))
        if got is None:
            why.append(f'{ANSWER} "{key}" is missing or not in the shape asked (rows of {columns} cells, one per '
                       f"code given: {', '.join(plan.codes)})" if key == "diagnostic"
                       else f'{ANSWER} "{key}" is missing or not in the shape asked')  # fmt: skip
        out[key] = got
    return (None if why else out), why


class _Composer:
    """The step's state: what code built from, and the run's answers as they come."""

    def __init__(self, ctx: Ctx, doc: bytes, base: bytes, exp: CC.Expected, plan: CB.Plan, kept: int) -> None:
        self.ctx, self.doc, self.base_xml, self.exp, self.plan, self.kept = (
            ctx,
            doc,
            table.read_xml(base),
            exp,
            plan,
            kept,
        )
        self.columns = len(CB.header_of(table.read_xml(doc), CC.DIAGNOSTIC))
        self.spent = 0

    def ask(self, key: str, reads: list[Any], version: str) -> tuple[dict[str, Any], Any]:
        reply = self.ctx.work(key, common.brief("compose", version), reads=reads, timeout_s=common.WRITE_TIMEOUT_S,
                              max_cost_micros=common.COMPOSE_CEILING_MICROS)  # fmt: skip
        self.spent += common.usage(reply)
        return reply, common.json_out(self.ctx, reply, ANSWER)

    def made(self, raw: Any) -> tuple[bytes | None, list[str]]:
        """The chronology code builds with the run's parts, and what code's check refuses of it."""
        said, why = shape(raw, self.plan, self.columns)
        if said is None:
            return None, why
        doc = CB.build(self.doc, self.base_xml, self.exp, said, self.plan, self.kept)
        return doc, CC.problems(doc, self.exp)

    def no_answer(self, reply: dict[str, Any]) -> str:
        said = next((f for f in reply.get("files") or [] if f.get("name") == "reason.txt"), None)
        if said is not None:
            text = " ".join(self.ctx.kept(said).decode("utf-8", "replace").split())[:300]
            return f"the repair wrote no {ANSWER}: {text}"
        return f"the repair wrote no {ANSWER} and gave no reason ({reply.get('error_code') or 'it ended without one'})"


def _prepare(ctx: Ctx, base: bytes) -> tuple[_Composer, dict[str, Any]]:
    delivered = C.delivered_now(ctx, finish.written(ctx))
    full = C.job_inputs(ctx, base, delivered)
    exp = C.expected(ctx, full, base, delivered)
    doc = delivered if delivered is not None else base
    xml = table.read_xml(doc)
    plan = plan_of(exp, xml if delivered is not None else None)
    if delivered is not None:
        widen(exp, xml)
    if exp.icd:  # with codes to state, a description may name what the records print in a code's shape (T11-T12)
        exp.icd |= set(full["content"].get("icd_stated") or [])
    kept = len(CC.listed_exhibits(delivered)) if delivered is not None else 0
    return _Composer(ctx, doc, base, exp, plan, kept), narrative_job(full, plan, xml)


def compose_step(ctx: Ctx) -> Outcome:
    version = ctx.result_of("pages")["briefs"]
    if _number(version) < FROM:
        return C.compose_step(ctx)
    name, base = C.firm_base(ctx)
    try:
        w, job = _prepare(ctx, base)
    except (table.TableError, CB.BuildError, OSError, KeyError, ValueError) as exc:  # the chronology cannot be read
        return NeedHelp("chronology_unreadable", tried=str(exc)[:300])
    reads: list[Any] = C.base_reads(ctx, name, base)  # the chosen base alone, never the folder's other files
    reads.append(common.ref(dict(ctx.keep("job.json", json.dumps(job, ensure_ascii=False, indent=1).encode()))))
    try:
        _reply, raw = w.ask("compose", reads, version)
        doc, first = w.made(raw)
        found = first
        if first:
            asked = "\n".join([*first, "", ENDING]) + "\n"
            again = [*reads, common.ref(dict(ctx.keep("problems.txt", asked.encode())))]
            if raw is not None:
                again.append(common.ref(dict(ctx.keep("written.json", json.dumps(raw, ensure_ascii=False).encode()))))
            reply, raw = w.ask("compose:repair", again, version)
            doc, found = w.made(raw)
            if raw is None:
                found = [*first, w.no_answer(reply)]
    except CB.BuildError as exc:  # code has no place to write a section: a repair run could not change that
        return NeedHelp(C.STOP, tried=f"code could not build the chronology: {exc}"[:900])
    if found or doc is None:
        return NeedHelp(C.STOP, tried="; ".join(found)[:900])
    kept = dict(ctx.keep(C.ANSWER, doc))
    return Done({"document": common.ref(kept), "refused_first": first, "repaired": bool(first),
                 "wrote": w.plan.keys(), "usage_micros": w.spent})  # fmt: skip


__all__ = ["ANSWER", "FROM", "compose_step", "mentions", "narrative_job", "plan_of", "shape", "widen"]
