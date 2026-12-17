"""The chronology composed in the firm's short form from its library, by one agent run, and verified by code.

WHY (Captain, 2026-12-08). The kind filled one table of visit rows into the form run's Word file; the short
form the firm receives (title, "Records Reviewed and Limitations", "Treatment Timeline", "Past Treatment
History", "Diagnostic Highlights", a two-column "Medical Summary", "Exhibit List", portrait) has sections no
code built. The firm's base and finished examples ARE the layout. So, as the hand procedure does it: an agent
writes the whole document from the library, and code checks it.

THE RUN (key ``compose``, brief ``compose``). Given the firm's short-form base, its finished examples and rules
(the library), and code's own, all final: the timeline rows exactly as code wrote them (after ``measure`` and
``cite``), each visit's entry, the records read and what was not read or left out, the exhibits code cut, the
client and the day; on an update, the delivered chronology to insert into. It writes ``chronology.docx``: every
section of the base, in its order and style.

CODE'S CHECK (``compose_check``) before anything is filed: the short form's sections in order; the timeline
exactly code's rows (an update: every delivered row unchanged and in order, code's new rows placed by date); the
exhibit list exactly the exhibits code cut; every date and number of the other sections one the job's own
material states; no placeholder. A failed check gets ONE repair run (``compose:repair``: the same inputs, the
document as written and what was refused); a second failure holds the job ``layout_refused``, naming what was
refused. Nothing is filed until the check passes.
"""

from __future__ import annotations

import json
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from packs.law_ca.chronology import cite_files, common, compose_check as CC, compose_content as CN, entry_parts as EP
from packs.law_ca.chronology import diagnoses as DX
from packs.law_ca.chronology import finish, short_form, table, values
from packs.law_ca.chronology.facts import write as FW
from packs.law_ca.chronology.facts.numbers import EX_CITE
from workrunner.api import Ctx, Done, NeedHelp, Outcome

ANSWER = "chronology.docx"
#: The help stop of a document code would not vouch for after the one repair (kind.toml [stops]).
STOP = "layout_refused"


def _matter(ctx: Ctx) -> dict[str, Any]:
    return {"matter": ctx.inputs()["matter"]}


def _records(ctx: Ctx) -> dict[str, Any]:
    """The records read and what was not, as code holds them (the review notes' own lists)."""
    planned, held = ctx.result_of("pages"), ctx.result_of("whose")
    return {
        "read": [{"file": f["file"], "pages": len(f["pages"])} for f in planned["files"]],
        "not_read": planned["not_read"],
        "set_aside": planned["set_aside"],
        "duplicates": planned["duplicates"],
        "left_out": held["left_out"],
        "unshown": planned.get("unshown") or [],
    }


def delivered_now(ctx: Ctx, written: dict[str, Any]) -> bytes | None:
    """The delivered chronology as it stands on the matter now (an update); None for a new chronology."""
    if ctx.inputs().get("revise") is not True:
        return None
    folder = Path(str(ctx.read("delivered", _matter(ctx))["path"]))
    return (folder / str(written["revises"])).read_bytes()


def _old_visit(cells: list[str], date: str | None) -> dict[str, Any]:
    """A delivered Medical Summary row as a visit for the gaps and the history: its date, provider, exhibits."""
    left = [x.strip() for x in cells[0].splitlines() if x.strip()] if cells else []
    refs = sorted({(int(m[1]), 0) for m in EX_CITE.finditer(cells[1] if len(cells) > 1 else "")})
    return {"date": date, "left": left[:2] if len(left) >= 2 else [*left, ""][:2], "exhibits": refs}


def content(ctx: Ctx, base: bytes, delivered: bytes | None) -> dict[str, Any]:
    """Everything the short form states that code computes (compose_content), as JSON."""
    written = finish.written(ctx)
    hd = FW.Headings(tuple(ctx.result_of("revise")["form"]["headings"]))
    made = ctx.result_of("exhibits")["exhibits"]
    pages_of = CN.exhibit_pages(made)
    cut = {v["vid"]: [tuple(p) for p in v.get("pages") or []] for v in ctx.result_of("visits")["visits"]}
    provider_of = {f: str(x["provider"]) for x in made if x.get("provider") for f in x.get("files") or []}
    alias = ctx.result_of("cite").get("file_alias") or {}  # a duplicate's or copy's name, its listed file's
    # The visits' own file names are not this step's to read: an entry a job kept as a text alone (before
    # 2026-12-10) is read by the old citation pattern.
    parts = {k: cite_files.mapped_parts(p, alias) for k, p in EP.of_result(written, hd, {}).items()}
    visits = CN.visits(ctx.result_of("cite")["rows"], written["entries"], parts, pages_of, written["summary_column"],
                       cut, provider_of)  # fmt: skip
    old = CC.old_dated(CC.summary_rows(delivered)) if delivered is not None else []
    every = [*(_old_visit(c, d) for c, d in old), *visits]
    records = _records(ctx)
    rows = json.loads(ctx.kept(ctx.result_of("merge")["rows"]).decode("utf-8"))
    said = [(h, p.bare()) for e in parts.values() for h, p in e.paragraphs()]
    return {
        "medical_summary": [{"left": v["left"], "paragraphs": v["paragraphs"], "marks": v["marks"]} for v in visits],
        "visits": visits,
        "treatment_gaps": CN.gap_lines(
            [v["date"] for v in every], ctx.inputs().get("treatment_gap_days"), ctx.inputs().get("incident_date")
        ),  # fmt: skip
        "past_treatment_history": CN.history(every),
        "exhibit_list": [*([str(n), d] for n, d in CC.listed_exhibits(delivered or b"")), *CN.exhibit_rows(made)],
        "records": records,
        "record_counts": CN.record_counts(records),
        # Only codes the records state AS diagnoses (diagnoses.py): a code's shape alone ("B12 deficiency") is not one.
        "icd_codes": sorted(DX.from_rows(rows) | DX.from_paragraphs(said)),
        # Every token of a code's shape they state at all: the Diagnostic Highlights may name them in a description
        # (a fracture "of T11-T12"), never as a row of their own (compose_narrative.plan_of).
        "icd_stated": sorted(set(CC.ICD.findall(json.dumps(rows) + json.dumps(written["entry_texts"])))),
        "headings": list(hd.canon),
        "old_rows": [[c, d] for c, d in old] if delivered is not None else None,
    }


def expected(ctx: Ctx, job: dict[str, Any], base: bytes, delivered: bytes | None) -> CC.Expected:
    """What code requires of the composed document: the computed content, and the values the job states."""
    plain = {k: v for k, v in job.items() if k != "content"}
    texts = [
        json.dumps(plain, ensure_ascii=False),
        json.dumps(job["content"]["medical_summary"]),
        table.text_of(table.read_xml(base)),
    ]
    if delivered is not None:
        texts.append(table.text_of(table.read_xml(delivered)))
    c = job["content"]
    return CC.Expected(
        visits=c["visits"], gaps=c["treatment_gaps"], history=c["past_treatment_history"],
        exhibit_rows=c["exhibit_list"], record_pool=CC.pool_of([json.dumps(c["records"]), *c["record_counts"]]),
        pool=CC.pool_of(texts), icd=set(c["icd_codes"]), headings=tuple(c["headings"]), filler=CC.filler_of(base),
        gap_style=CC.gap_style_of(table.read_xml(base)),
        old_rows=[(list(r), d) for r, d in c["old_rows"]] if c["old_rows"] is not None else None,
    )  # fmt: skip


def job_inputs(ctx: Ctx, base: bytes, delivered: bytes | None) -> dict[str, Any]:
    client = {"name": ctx.inputs()["client_name"], "birth_date": values.us_date(ctx.inputs().get("client_birth_date"))}
    return {
        "client": client,
        "prepared": values.us_date(datetime.fromtimestamp(ctx.now(), tz=UTC).date().isoformat()),
        "content": content(ctx, base, delivered),
    }


def _run(ctx: Ctx, key: str, reads: list[Any], version: str) -> tuple[dict[str, Any], bytes | None, int]:
    reply = ctx.work(key, common.brief("compose", version), reads=reads, timeout_s=common.WRITE_TIMEOUT_S,
                     max_cost_micros=common.COMPOSE_CEILING_MICROS)  # fmt: skip
    made = next((f for f in reply.get("files") or [] if f.get("name") == ANSWER), None)
    return reply, (ctx.kept(made) if made is not None else None), common.usage(reply)


#: The last lines of a repair's problems: it ends with a file, or with its reason (201146, 2026-12-10: a repair
#: ran 10 turns and 44 seconds and left nothing, and the hold said only that no file was written).
REPAIR_ENDING = (
    f"End with {ANSWER}. If you cannot make it, write reason.txt in the same folder instead, one line saying what "
    "stopped you, and nothing else."
)


def _no_repair(ctx: Ctx, reply: dict[str, Any]) -> str:
    """What the hold says of a repair that wrote no document: its own reason when it left one, else how it ended."""
    said = next((f for f in reply.get("files") or [] if f.get("name") == "reason.txt"), None)
    if said is not None:
        return (
            "the repair wrote no " + ANSWER + ": " + " ".join(ctx.kept(said).decode("utf-8", "replace").split())[:300]
        )
    return f"the repair wrote no {ANSWER} and gave no reason ({reply.get('error_code') or 'it ended without one'})"


def firm_base(ctx: Ctx) -> tuple[str, bytes]:
    """The firm's short-form base: the Word file the library step chose and recorded (``base_file``), its name and
    bytes. A job whose library step ran before the name was recorded chooses the same way (short_form.choose_base:
    the first file that passes), never the first file of the folder whatever its form."""
    base_dir = Path(str(ctx.read("firm_base", _matter(ctx))["path"]))
    name = str(ctx.result_of("library").get("base_file") or "")
    path = base_dir / name if name and Path(name).name == name else None
    if path is None or not path.is_file():
        path = short_form.choose_base(base_dir)[0]
    return (path.name, path.read_bytes()) if path is not None else ("", b"")


def base_reads(ctx: Ctx, name: str, base: bytes) -> list[Any]:
    """The composer's reads: the chosen base as its one ``inputs/base/`` file (the folder's other Word files never
    reach it), the firm's examples, its rules."""
    called = name or "base.docx"
    chosen = common.ref(dict(ctx.keep(called, base)), f"base/{called}")
    return [chosen, *({"source": s, "query": _matter(ctx), "as": n}
                      for s, n in (("examples", "examples"), ("rules", "rules.txt")))]  # fmt: skip


def compose_step(ctx: Ctx) -> Outcome:
    """A job planned on briefs before v5: one run writes the whole document (compose_narrative.py is the step)."""
    version = ctx.result_of("pages")["briefs"]
    name, base = firm_base(ctx)
    try:
        delivered = delivered_now(ctx, finish.written(ctx))
        inputs = job_inputs(ctx, base, delivered)
        exp = expected(ctx, inputs, base, delivered)
    except (table.TableError, OSError, KeyError, ValueError) as exc:  # the delivered chronology cannot be read
        return NeedHelp("chronology_unreadable", tried=str(exc)[:300])
    reads = base_reads(ctx, name, base)
    reads.append(common.ref(dict(ctx.keep("job.json", json.dumps(inputs, ensure_ascii=False, indent=1).encode()))))
    if delivered is not None:
        reads.append(common.ref(dict(ctx.keep("delivered.docx", delivered))))
    reply, doc, spent = _run(ctx, "compose", reads, version)
    doc = CC.with_code_rows(doc, exp) if doc is not None else None  # code's own date and provider
    first = CC.problems(doc, exp) if doc is not None else [f"no {ANSWER} was written"]
    found = first
    if first:
        asked = "\n".join([*first, "", REPAIR_ENDING]) + "\n"
        again = [*reads, common.ref(dict(ctx.keep("problems.txt", asked.encode())))]
        if doc is not None:
            again.append(common.ref(dict(ctx.keep("written.docx", doc))))
        reply, doc, cost = _run(ctx, "compose:repair", again, version)
        spent += cost
        doc = CC.with_code_rows(doc, exp) if doc is not None else None
        found = CC.problems(doc, exp) if doc is not None else [*first, _no_repair(ctx, reply)]
    if found or doc is None:
        return NeedHelp(STOP, tried="; ".join(found)[:900])
    kept = dict(ctx.keep(ANSWER, doc))
    return Done({"document": common.ref(kept), "refused_first": first, "repaired": bool(first), "usage_micros": spent})


__all__ = ["ANSWER", "STOP", "base_reads", "compose_step", "delivered_now", "expected", "firm_base", "job_inputs"]
