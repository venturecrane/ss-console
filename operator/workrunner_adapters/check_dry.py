"""The dry count of the checking agent (check_agent.py), at $0: what ``check`` would read on a row, as counts.

    python -m workrunner_adapters.check_agent dry <row home> --result <result.json> [--key <key file>]

No model call, no network and no file written. Prints COUNTS ONLY, never a word of the matter or a name: the
sections, the lead pages handed as text and as pictures, the sections whose leads are over one call's cap, the calls
(planted copies included), the typical and ceiling dollars, the plantable sentences, and the workspace's
``monitor.check_max_usd`` with how many of the document's sections fit under it (so a $0 replay shows whether a
large document is read whole). Any fault prints only its kind. A row whose sources were
removed prints ``sources gone``.

``--key``: a workspace-only JSON list of ``{"line": n, "sentence": "...", "file": "...", "page": n}`` (a known
error's sentence and the page that states the truth). For each it prints only its line number and yes/no for: its
sentence is in a section, its source page is among that section's leads, and its page is findable by search (it
prints one of the sentence's amounts or dates).
"""

from __future__ import annotations

import argparse
import json
import time
from collections.abc import Sequence
from pathlib import Path
from typing import Any

from workrunner_adapters import result_sweep as rs
from workrunner_adapters import verify_found
from workrunner_adapters import verify_statements as vs
from workrunner_adapters.check_questions import Ctx, Unit, questions

YES = {True: "yes", False: "no"}


def gone(home: Path) -> bool:
    return not any((home / d).is_dir() for d in ("prepared", "pages", "inputs"))


def _row(home: Path) -> dict[str, Any]:
    try:
        got = json.loads((home / "row.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return got if isinstance(got, dict) else {}


def _ctx(home: Path, result: dict[str, Any]) -> Ctx | None:
    from workrunner_adapters import result_bar
    from workrunner_adapters import result_check as rc
    from workrunner_adapters.result_cites import Saved

    row, prep = _row(home), rc.prepared(home)
    try:
        files, _found = rc.resolve(home, row, result, prep, str(row.get("id") or home.name))
    except (OSError, KeyError, TypeError, ValueError):
        return None
    saved = Saved(home, prep)
    good = rc._cited(result, saved)[1]
    bases = result_bar.check(home, row, result, files, replay=False)[2]
    return Ctx(home, row, result, files, saved, good, bases)


def findable(ctx: Ctx, sentence: str, file: str, page: int) -> bool:
    """The page prints one of the sentence's amounts or dates, as the search reads them."""
    from workrunner_adapters import facts_question as fq

    pl = fq.plan(ctx)
    text = fq.page_text(pl["pages"], pl["alias"].get(file, file), page)
    return bool(text.strip()) and (any(verify_found.prints_amount(text, c) for c in rs.cents(sentence))
                                   or any(verify_found.prints_date(text, d) for d in rs.dates(sentence)))  # fmt: skip


def keyed(ctx: Ctx, units: list[Unit], key: list[Any]) -> list[str]:
    from workrunner_adapters import facts_question as fq

    alias = fq.plan(ctx)["alias"]
    out = []
    for k in key:
        if not isinstance(k, dict):
            continue
        said, file, page = vs.flat(str(k.get("sentence") or "")), str(k.get("file") or ""), k.get("page")
        mine = [u for u in units if said and any(said in vs.flat(st.text) or vs.flat(st.text) in said
                                                 for st in u.context.get("lines", []) if vs.flat(st.text))]  # fmt: skip
        want = f"{alias.get(file, file)} | page {page}"
        among = any(m.label == want for u in mine for m in u.material)
        found = type(page) is int and findable(ctx, str(k.get("sentence") or ""), file, page)
        out.append(f"key {k.get('line')} in_section {YES[bool(mine)]} source_among_leads {YES[among]} "
                   f"findable_by_search {YES[found]}")  # fmt: skip
    return out


def _fits(run: Any, units: list[Unit]) -> str:
    """The authored per-check maximum and how many of the document's sections, in order, fit under it on their
    first calls (the check's own choice, check_agent ``ask_question``)."""
    from workrunner_adapters import check_agent, check_questions

    top = check_questions.check_max()
    if top is None:
        return "check_max_usd none (the side ceiling alone)"
    try:
        take = check_agent.choose(check_agent.first_costs(run, units), top)
    except Exception:  # noqa: BLE001 - the price table or model names unread: the count says so, never a guess
        return f"check_max_usd {top:.2f} sections_under_max unknown"
    every = list(dict.fromkeys((u.context["file"], u.context["section"]) for u in units))
    whole = {(u.context["file"], u.context["section"]) for u in units[:take]} - {
        (u.context["file"], u.context["section"]) for u in units[take:]}  # fmt: skip
    return f"check_max_usd {top:.2f} sections_under_max {len(whole)} of {len(every)}"


def dry(home: Path, result: dict[str, Any], key_text: str = "") -> list[str]:
    """What check_agent ``check`` would read, as counts (module doc)."""
    from packs.law_ca.documents import models as model_table
    from workrunner_adapters import check_agent, check_call, facts_plants
    from workrunner_adapters import facts_question as fq

    if gone(home) or (ctx := _ctx(home, result)) is None:
        return ["sources gone"]
    out: list[str] = []
    try:
        for q in questions():
            units = [u for f in ctx.files for u in q.units(ctx, f)]
            model = model_table.of(q.model_key)
            prefix = q.prefix(ctx) if q.prefix else ""
            run = check_agent.Run(ctx, q, model, prefix, check_agent.Cache(home), lambda *a, **k: "",
                                  time.monotonic() + 1, time.monotonic)  # fmt: skip
            plants = check_agent._plants(run, units)
            sections = {(u.context["file"], u.context["section"]) for u in units}
            over = sum(1 for s in sections if sum((u.context["file"], u.context["section"]) == s for u in units) > 1)
            pages = {m.label: m.kind for u in units for m in u.material}
            lines = [st for u in units if u.key.endswith("#0") for st in u.context["lines"]]
            try:
                ceiling = f"{sum(check_agent.projected(run, [*units, *plants])):.2f}"
                typical = f"{sum(check_call.typical(u, q, model, prefix) for u in [*units, *plants]):.2f}"
            except Exception:  # noqa: BLE001 - the price table or model names unread: the count says so, never a guess
                ceiling = typical = "unknown"
            out.append(_fits(run, units))
            out += [f"question {q.name}", f"sections {len(sections)}",
                    f"lead_pages text {sum(k == 'text' for k in pages.values())} "
                    f"picture {sum(k == 'picture' for k in pages.values())}",
                    f"sections_over_call_cap {over}", f"calls {len(units) + len(plants)} plants {len(plants)}",
                    f"typical_usd {typical} ceiling_usd {ceiling}",
                    f"plantable_sentences {sum(facts_plants.plantable(st) for st in lines)}"]  # fmt: skip
            if key_text and q is fq.QUESTION:
                try:
                    key = json.loads(key_text)
                except ValueError:
                    key = None
                out += keyed(ctx, units, key) if isinstance(key, list) else ["key unreadable"]
    finally:
        fq.close(ctx)
    return out


def main(argv: Sequence[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="python -m workrunner_adapters.check_agent")
    sub = ap.add_subparsers(dest="cmd", required=True)
    d = sub.add_parser("dry")
    d.add_argument("home")
    d.add_argument("--result", required=True)
    d.add_argument("--key", default="")
    a = ap.parse_args(argv)
    try:
        result = json.loads(Path(a.result).read_text(encoding="utf-8"))
        key = Path(a.key).read_text(encoding="utf-8") if a.key else ""
    except (OSError, ValueError):
        print("result or key unreadable")
        return 2
    try:
        lines = dry(Path(a.home), result if isinstance(result, dict) else {}, key)
    except Exception as exc:  # noqa: BLE001 - a dry run prints only the kind of fault: its message may name a file
        print(f"dry run failed: {type(exc).__name__}")
        return 2
    print("\n".join(lines))
    return 1 if lines == ["sources gone"] else 0


__all__ = ["dry", "findable", "keyed", "main"]
