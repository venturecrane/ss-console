"""The dry count of the checking agent (check_agent.py), at $0: what ``check`` would read on a row, as counts.

    python -m document_deliverables.support.check_agent dry <row home> [--result <result.json>] [--key <key file>]

No model call, no network and no file written. Prints COUNTS ONLY, never a word of the matter or a name: the
sections, the lead pages handed as text and as pictures, the sections whose leads are over one call's cap, the calls
(planted copies included), the typical and ceiling dollars, the plantable sentences, and the workspace's
``monitor.check_max_usd`` with how many of the document's sections fit under it (so a $0 replay shows whether a
large document is read whole). Any fault prints only its kind. A row whose sources were
removed prints ``sources gone: <which>`` (folder names and counts). Without ``--result`` a real row's staged result
(``staged/staged.json``) is read, else ``result.json``.

``--key``: a workspace-only JSON list of ``{"line": n, "sentence": "...", "file": "...", "page": n}`` (a known
error's sentence and the page that states the truth). For each it prints only its line number, y/n for: its sentence
is in a section (``in_section``), its source page is among that section's own leads (``source_among_leads``) or among
the pages code seeded by the sentence's words (``source_in_seeded``), and where the page stands in the words search
for the sentence (``source_rank_words``, from 1, or ``none``). It also counts the table rows read (``table_rows``)
and the seeded pages.
"""

from __future__ import annotations

import argparse
import json
import re
import time
from collections.abc import Sequence
from pathlib import Path
from typing import Any

from document_deliverables.support import verify_statements as vs
from document_deliverables.support.check_questions import Ctx, Unit, questions

YN = {True: "y", False: "n"}


#: Where a row's matter text can be: the prepared matter, saved pages, the request, the files ``row_tools fetch`` laid out.
SOURCES = ("prepared", "pages", "inputs", "case-files")
#: A real row's staged result (handover_staged), then a result handed by name.
RESULTS = ("staged/staged.json", "result.json")


def gone(home: Path) -> bool:
    return not any((home / d).is_dir() for d in SOURCES)


def why_gone(home: Path, result: dict[str, Any]) -> str:
    """Which source is gone, as counts and folder names only ("" when none is)."""
    if gone(home):
        return f"sources gone: none of {', '.join(SOURCES)} in the row"
    paths = [Path(str(f.get("path") or "")) for f in result.get("files") or [] if isinstance(f, dict)]
    missing = sum(1 for p in paths if not p.is_file())
    return f"sources gone: {missing} of {len(paths)} result files not on disk" if missing else ""


def _row(home: Path) -> dict[str, Any]:
    try:
        got = json.loads((home / "row.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return got if isinstance(got, dict) else {}


def _ctx(home: Path, result: dict[str, Any]) -> Ctx | None:
    from document_deliverables.support import result_bar
    from document_deliverables.support import result_check as rc
    from document_deliverables.support.result_cites import Saved

    row, prep = _row(home), rc.prepared(home)
    try:
        files, _found = rc.resolve(home, row, result, prep, str(row.get("id") or home.name), replay=True)
    except (OSError, KeyError, TypeError, ValueError):
        return None
    saved = Saved(home, prep)
    good = rc._cited(result, saved)[1]
    bases = result_bar.check(home, row, result, files, replay=False)[2]
    return Ctx(home, row, result, files, saved, good, bases)


def rank_of(ctx: Ctx, st: Any, file: str, page: int, near: list[tuple[str, int]]) -> str:
    """Where the page stands in the words search for the statement (facts_words ``rank``), from 1; ``none``."""
    from document_deliverables.support import facts_question as fq
    from document_deliverables.support import facts_words

    want = (fq.plan(ctx)["alias"].get(file, file), page)
    got = [(name, n) for name, n, _k in facts_words.rank(ctx, st.text, near, st.before)]
    return str(got.index(want) + 1) if want in got else "none"


#: The shortest line a key sentence may hold whole (a key that is a whole cell, its lines its sentences): a shorter
#: line ("Paid") is in too many keys to say which.
HELD_MIN = 20


def holds(said: str, text: str) -> bool:
    """Whether a line holds a key's sentence, both flattened as the units are (authority taken out, spaces closed,
    lower case): either within the other, or every piece of the key (split at the marks a table's labels are written
    with) in the line, so a cell written ``row | column: value`` is found in its row."""
    from document_deliverables.support import facts_tables

    said, flat = vs.flat(facts_tables._clean(said)), vs.flat(text)
    if not said or not flat:
        return False
    if said in flat or (len(flat) >= HELD_MIN and flat in said):
        return True
    pieces = [x for x in re.split(r"\s*[|:;]\s*", said) if x]
    return len(pieces) > 1 and all(x in flat for x in pieces)


def keyed(ctx: Ctx, units: list[Unit], key: list[Any]) -> list[str]:
    from document_deliverables.support import facts_question as fq

    alias = fq.plan(ctx)["alias"]
    out = []
    for k in key:
        if not isinstance(k, dict):
            continue
        said, file, page = str(k.get("sentence") or ""), str(k.get("file") or ""), k.get("page")
        hold = [(u, st) for u in units for st in u.context.get("lines", []) if holds(said, st.text)]
        mine = [u for u, _st in hold]
        want = f"{alias.get(file, file)} | page {page}"
        among = any(m.label == want and not m.seeded for u in mine for m in u.material)
        seeded = any(m.label == want and m.seeded for u in mine for m in u.material)
        near = [(f, int(p)) for u in mine for m in u.material if not m.seeded
                for f, p in [m.label.rsplit(" | page ", 1)] if p.isdigit()]  # fmt: skip
        rank = rank_of(ctx, hold[0][1], file, page, near) if hold and type(page) is int else "none"
        why = ctx.memo.get("seed_why", {})
        seed = next((w for _u, st in hold if (w := why.get((st.file, st.part, st.paragraph, st.sentence)))), "none")
        line = (f"key {k.get('line')} in_section {YN[bool(mine)]} source_among_leads {YN[among]} "
                f"source_in_seeded {YN[seeded]} source_rank_words {rank} seed {seed}")  # fmt: skip
        out.append(line if mine else f"{line} {where(ctx, said)}")
    return out


def conserved_line(n: int, c: dict[str, Any]) -> str:
    """``file#n sentences_in_file N in_units N excluded N filtered N dropped N`` and each reason's count, with
    ``asked_despite_match M`` (asked though the firm's own text holds them) beside ``firm_text``."""
    why = " ".join(f"{k} {v}" for k, v in sorted({**c["excluded"], **c["filtered"], **c["dropped"]}.items()))
    if c.get("asked_despite_match"):  # sentences of the firm's own text asked because they state a fact
        why = (why + " " if why else "") + f"asked_despite_match {c['asked_despite_match']}"
    return (f"file#{n} sentences_in_file {c['sentences']} in_units {c['in_units']} "
            f"excluded {sum(c['excluded'].values())} filtered {sum(c['filtered'].values())} "
            f"dropped {sum(c['dropped'].values())}" + (f" ({why})" if why else ""))  # fmt: skip


def _at(path: str) -> str:
    try:
        return str(Path(path).resolve())
    except (OSError, ValueError):
        return path


def numbered(ctx: Ctx) -> list[tuple[int, Any]]:
    """The result's files numbered from 1 as it lists them, each the file read (None for one not found), then any
    file read that it does not list."""
    listed = [_at(str(f.get("path") or "")) for f in (ctx.result.get("files") or []) if isinstance(f, dict)]
    by_src = {_at(str(f.src)): f for f in ctx.files}
    rest = [f for f in ctx.files if _at(str(f.src)) not in listed]
    return list(enumerate([by_src.get(src) for src in listed] + rest, 1))


def where(ctx: Ctx, said: str) -> str:
    """Where a key sentence no section holds is in the filed files: ``where <part> file#n`` (part ``body``,
    ``table``, ``header``, ``footer``, ``footnote``, ``endnote``, ``textbox``) or ``where nowhere``, then
    ``flat_match y/n`` (the flattened key is, or holds, or is held by, a flattened sentence a file prints) and, where
    found, why no line asks it (``excluded unchanged_from_base|firm_text|authority_only|other``)."""
    from packs.law_ca.documents.revise import changes
    from document_deliverables.support import facts_parts, facts_tables, verify_tables
    from document_deliverables.support import facts_question as fq

    key = vs.flat(facts_tables._clean(said)) or vs.flat(said)
    firm_texts = fq.plan(ctx)["firm"]
    match, found = False, ""
    for n, f in numbered(ctx):
        if f is None:
            continue
        cells = {m for r in verify_tables.rows(bytes(f.data)) for m in r.paragraphs}
        paras = facts_parts.read(bytes(f.data), f.base if f.base is not None else ctx.bases.get(f.src))
        every = facts_parts.paragraphs(bytes(f.data))
        read = {(p.part, p.n) for p in paras}
        own = facts_tables.own_names(firm_texts)
        firm, asked = facts_tables.firm_split(paras, firm_texts, own)
        for p in every:
            flat = vs.flat(p.text)
            sents = [vs.flat(s) for s in changes.sentences(p.text) if s.strip()]
            match = match or any(key and (key == x or key in x or (len(x) >= HELD_MIN and x in key)) for x in sents)
            if found or not key or key not in flat:
                continue
            part = "table" if p.part == "body" and p.n in cells else p.part
            why = (
                "unchanged_from_base"
                if (p.part, p.n) not in read
                else "firm_text"
                if flat in firm or (flat in asked and not facts_tables.states_fact(facts_tables._clean(said), own))
                else "authority_only"
                if not facts_tables._LETTERS.search(facts_tables._clean(said))
                else "other"
            )
            found = f"where {part} file#{n} flat_match {{m}} excluded {why}"  # fmt: skip
    return (found or "where nowhere flat_match {m}").replace("{m}", YN[match])


def files_lines(ctx: Ctx) -> list[str]:
    """One line per file of the result, numbered from 1 as the result lists them: its conservation count, or
    ``file#n not_asked <reason>`` (``not_resolved`` for one the result names that was not found to read)."""
    from document_deliverables.support import facts_sections

    out = []
    for n, f in numbered(ctx):
        if f is None:
            out.append(f"file#{n} not_asked not_resolved")
        elif why := facts_sections.not_asked(ctx, f):
            out.append(f"file#{n} not_asked {why}")
        else:
            out.append(conserved_line(n, facts_sections.conserved(ctx, f)))
    return out


def spent(ctx: Ctx, units: list[Unit], q: Any, model: str, prefix: str) -> tuple[str, str]:
    """(table_usd, seed_budget_usd): what the table rows and the seeded pages add to the typical figure, each as the
    typical cost of the units less that of the same units without them (a unit of rows alone counts whole)."""
    from document_deliverables.support import check_call, facts_tables
    from document_deliverables.support import facts_question as fq

    def typ(us: list[Unit]) -> float:
        return sum(check_call.typical(u, q, model, prefix) for u in us)

    try:
        unseeded = [Unit(u.key, u.text, [m for m in u.material if not m.seeded], u.context) for u in units]
        without = []
        for u in unseeded:
            body = [st for st in u.context.get("lines", []) if not facts_tables.row_key(st)]
            if body:
                mine = {f"{f} | page {n}" for f, n in fq.leads(ctx, body)}
                without.append(Unit(u.key, fq.text_of(body), [m for m in u.material if m.label in mine], u.context))
        return f"{typ(unseeded) - typ(without):.2f}", f"{typ(units) - typ(unseeded):.2f}"
    except Exception:  # noqa: BLE001 - the price table or model names unread: the count says so, never a guess
        return "unknown", "unknown"


def _fits(run: Any, units: list[Unit]) -> str:
    """The authored per-check maximum, how many of the document's sections, in order, fit under it on their first
    calls (the check's own choice, check_agent ``ask_question``), and what those first calls leave for second rounds
    and confirming reads (check_agent ``round2_reserve``)."""
    from document_deliverables.support import check_agent, check_questions

    top = check_questions.check_max()
    if top is None:
        return "check_max_usd none (the side ceiling alone)"
    try:
        costs = check_agent.first_costs(run, units)
        take = check_agent.choose(costs, top)
    except Exception:  # noqa: BLE001 - the price table or model names unread: the count says so, never a guess
        return f"check_max_usd {top:.2f} sections_under_max unknown"
    every = list(dict.fromkeys((u.context["file"], u.context["section"]) for u in units))
    whole = {(u.context["file"], u.context["section"]) for u in units[:take]} - {
        (u.context["file"], u.context["section"]) for u in units[take:]}  # fmt: skip
    return (f"check_max_usd {top:.2f} sections_under_max {len(whole)} of {len(every)} "
            f"round2_reserve_usd {check_agent.round2_reserve(top, sum(costs[:take])):.2f}")  # fmt: skip


def dry(home: Path, result: dict[str, Any], key_text: str = "") -> list[str]:
    """What check_agent ``check`` would read, as counts (module doc)."""
    from packs.law_ca.documents import models as model_table
    from document_deliverables.support import (
        check_agent,
        check_call,
        facts_plants,
        facts_sections,
        facts_seeds,
        facts_tables,
    )
    from document_deliverables.support import facts_question as fq

    if why := why_gone(home, result):
        return [why]
    if (ctx := _ctx(home, result)) is None:
        return ["sources gone: the result's files could not be resolved"]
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
            seeded = {m.label for u in units for m in u.material if m.seeded}
            lines = [st for u in units if u.key.endswith("#0") for st in u.context["lines"]]
            try:
                ceiling = f"{sum(check_agent.projected(run, [*units, *plants])):.2f}"
                typical = f"{sum(check_call.typical(u, q, model, prefix) for u in [*units, *plants]):.2f}"
            except Exception:  # noqa: BLE001 - the price table or model names unread: the count says so, never a guess
                ceiling = typical = "unknown"
            out.append(_fits(run, units))
            table_usd, seed_usd = spent(ctx, units, q, model, prefix)
            out += [
                f"question {q.name}",
                f"sections {len(sections)} table_rows {facts_tables.count(units)}",
                f"lead_pages text {sum(k == 'text' for k in pages.values())} "
                f"picture {sum(k == 'picture' for k in pages.values())}",
                f"seeded_pages {len(seeded)} seed_budget_usd {facts_seeds.usd_line(ctx)} seed_typical_usd {seed_usd} "
                f"table_usd {table_usd}",
                f"sections_over_call_cap {over}",
                f"calls {len(units) + len(plants)} plants {len(plants)}",
                f"typical_usd {typical} ceiling_usd {ceiling}",
                f"lines_asked {len(lines)} plantable_sentences {sum(facts_plants.plantable(st) for st in lines)}",
            ]
            if q is fq.QUESTION:
                out.append(f"lines_missing_own_lead {facts_sections.missing_own(ctx, units)} "
                           f"{facts_seeds.limits_line(ctx)}")  # fmt: skip
            if q is fq.QUESTION:
                out += files_lines(ctx)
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
    ap = argparse.ArgumentParser(prog="python -m document_deliverables.support.check_agent")
    sub = ap.add_subparsers(dest="cmd", required=True)
    d = sub.add_parser("dry")
    d.add_argument("home")
    d.add_argument("--result", default="", help=f"default: the row's {' or '.join(RESULTS)}")
    d.add_argument("--key", default="")
    a = ap.parse_args(argv)
    given = (
        Path(a.result) if a.result else next((Path(a.home) / r for r in RESULTS if (Path(a.home) / r).is_file()), None)
    )
    if given is None:
        print(f"no result: none of {', '.join(RESULTS)} in the row")
        return 2
    try:
        result = json.loads(given.read_text(encoding="utf-8"))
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
    return 1 if len(lines) == 1 and lines[0].startswith("sources gone") else 0


__all__ = ["dry", "keyed", "main", "rank_of"]
