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
import re
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from packs.law_ca.chronology import common, compose_check as CC, finish, table, update, values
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


def _delivered(ctx: Ctx, written: dict[str, Any]) -> bytes | None:
    if ctx.inputs().get("revise") is not True:
        return None
    folder = Path(str(ctx.read("delivered", _matter(ctx))["path"]))
    return (folder / str(written["revises"])).read_bytes()


def expected(ctx: Ctx, inputs: dict[str, Any], base: bytes, delivered: bytes | None) -> CC.Expected:
    """What code requires of the composed document, from code's own results."""
    written = finish.written(ctx)
    rows = ctx.result_of("cite")["rows"]
    new = [(list(r["cells"]), r["date"]) for r in update._sorted(rows)]
    cut = [
        (int(m[1]), Path(x["file"]).stem) for x in inputs["exhibits"] if (m := re.match(r"Exhibit (\d+)", x["name"]))
    ]
    texts = [json.dumps(inputs, ensure_ascii=False), table.text_of(table.read_xml(base))]
    exp = CC.Expected(columns=list(written["columns"]), rows=[c for c, _ in new], exhibits=cut,
                      pool=set(), filler=CC.filler_of(base))  # fmt: skip
    if delivered is not None:
        old = update.existing_rows(delivered, exp.columns)
        exp.old_rows = [(c, values.date_of(c[written["date_column"]])) for c in old]
        exp.new_dated = [(c, d or "") for c, d in new]
        exp.exhibits = [*CC.listed_exhibits(delivered), *exp.exhibits]
        texts.append(table.text_of(table.read_xml(delivered)))
    exp.pool = CC.pool_of(texts)
    return exp


def _inputs(ctx: Ctx) -> dict[str, Any]:
    written = finish.written(ctx)
    client = {"name": ctx.inputs()["client_name"], "birth_date": values.us_date(ctx.inputs().get("client_birth_date"))}
    return {
        "client": client,
        "prepared": values.us_date(datetime.fromtimestamp(ctx.now(), tz=UTC).date().isoformat()),
        "timeline": {"columns": written["columns"], "rows": [r["cells"] for r in update._sorted(ctx.result_of("cite")["rows"])]},
        "entries": written["entry_texts"],
        "records": _records(ctx),
        "exhibits": [{"name": x["name"], "file": x["file"], "pages": x["pages"]} for x in ctx.result_of("exhibits")["exhibits"]],
    }  # fmt: skip


def _run(ctx: Ctx, key: str, reads: list[Any], version: str) -> tuple[dict[str, Any], bytes | None, int]:
    reply = ctx.work(key, common.brief("compose", version), reads=reads, timeout_s=common.WRITE_TIMEOUT_S,
                     max_cost_micros=common.COMPOSE_CEILING_MICROS)  # fmt: skip
    made = next((f for f in reply.get("files") or [] if f.get("name") == ANSWER), None)
    return reply, (ctx.kept(made) if made is not None else None), common.usage(reply)


def compose_step(ctx: Ctx) -> Outcome:
    version = ctx.result_of("pages")["briefs"]
    inputs = _inputs(ctx)
    base_dir = Path(str(ctx.read("firm_base", _matter(ctx))["path"]))
    base = next((p.read_bytes() for p in sorted(base_dir.iterdir()) if p.suffix.lower() == ".docx"), b"")
    try:
        delivered = _delivered(ctx, finish.written(ctx))
        exp = expected(ctx, inputs, base, delivered)
    except (table.TableError, OSError, KeyError, ValueError) as exc:  # the delivered chronology cannot be read
        return NeedHelp("chronology_unreadable", tried=str(exc)[:300])
    reads: list[Any] = [{"source": s, "query": _matter(ctx), "as": n}
                        for s, n in (("firm_base", "base"), ("examples", "examples"), ("rules", "rules.txt"))]  # fmt: skip
    reads.append(common.ref(dict(ctx.keep("job.json", json.dumps(inputs, ensure_ascii=False, indent=1).encode()))))
    if delivered is not None:
        reads.append(common.ref(dict(ctx.keep("delivered.docx", delivered))))
    reply, doc, spent = _run(ctx, "compose", reads, version)
    first = CC.problems(doc, exp) if doc is not None else [f"no {ANSWER} was written"]
    found = first
    if first:
        again = [*reads, common.ref(dict(ctx.keep("problems.txt", ("\n".join(first) + "\n").encode())))]
        if doc is not None:
            again.append(common.ref(dict(ctx.keep("written.docx", doc))))
        reply, doc, cost = _run(ctx, "compose:repair", again, version)
        spent += cost
        found = CC.problems(doc, exp) if doc is not None else [f"no {ANSWER} was written"]
    if found or doc is None:
        return NeedHelp(STOP, tried="; ".join(found)[:900])
    kept = dict(ctx.keep(ANSWER, doc))
    return Done({"document": common.ref(kept), "refused_first": first, "repaired": bool(first), "usage_micros": spent})


__all__ = ["ANSWER", "STOP", "compose_step", "expected"]
