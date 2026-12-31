"""The bar every chronology meets, measured by the job itself before anything is filed (2026-12-08).

THE BAR (docs/runbooks/operator/chronology-short-form.md): per matter, key facts missing under 1% AND wrong
sentences under 1%. The ``measure`` step comes after ``check`` and before ``cite``: nothing is cited, cut,
filed or replied until the chronology is MET, or a person at SMD has checked it.

THE RULE (the lead's decisions on the critique, 2026-12-08). The base of a rate is the method's own fact rows of
the visits read (``measure_read``), never a reader's count.

* A job of ``FACTS_WANTED`` rows or more: reading 1 draws visits to at least that many rows. Both rates under
  1%: MET. Otherwise the confirmed misses are repaired, reading 2 draws a DISJOINT sample of the same rows, and
  the two are judged POOLED, reading 1 as it was found before the repair: both rates under 1%, MET; else
  ``bar_not_met``.
* A smaller job is read whole and no rate decides it. Every confirmed miss is repaired and the two readers
  read exactly those visits again: MET when none is left and no sentence is unsupported; else ``bar_not_met``.
  So one miss on a 25-row update is fixed, never held.

THE REPAIR goes through the reviser as it runs (``visit_revise.revise_entry``), only the chunks showing a missed
page, under brief ``revise_bar``: the measured reviser's words with the confirmed misses as its first instruction
(``missed.txt``); code judges every addition as it judges the reviser's, inserts it, and its pages join the
entry's cites, so its Source cell and exhibits carry them.

A VOID READING (the planted control not caught by both readers, or no sentence able to carry it) holds
``measure_void``, never a pass.

A HOLD'S WAY OUT is a person's clearance: it means "checked by SMD". The step then files the chronology as the
hold left it, never reading again, and the review notes say a person at SMD checked it, with every count as
found. Nothing is re-rolled.

THE RESULT is the check step's table with the entries as measured, plus ``bar``: every reading's counts as found,
what was repaired, the counts judged and MET. ``cite``, ``exhibits`` and ``file`` read the table from here
(``finish.written``); the delivery record and the review notes carry the bar.
"""

from __future__ import annotations

import json
import random
from typing import Any

from packs.law_ca.chronology import entry_parts as EP, measure_read as MR, visit_revise as VR
from packs.law_ca.chronology.facts import write as FW
from packs.law_ca.chronology.visit_facts import packets_of, row_of
from packs.law_ca.chronology.visit_runs import Failed, Runs
from packs.law_ca.chronology.visit_write import _row
from document_deliverables.runs.api import Ctx, Done, NeedHelp, Outcome, Retry

#: The help stops (kind.toml [stops]).
NOT_MET, VOID = "bar_not_met", "measure_void"


class Void(Exception):
    """The reading cannot count."""


class _Paused(Exception):
    """The runner asked for a pause between visits: the step returns Retry and replays its settled runs."""


def _task(ctx: Ctx) -> dict[str, Any]:
    """What every reading reads: the check step's table, the method's rows and packets, the visits' pages."""
    planned, cut, merged = ctx.result_of("pages"), ctx.result_of("visits"), ctx.result_of("merge")
    raw = json.loads(ctx.kept(merged["rows"]))
    revised = ctx.result_of("revise")
    return {
        "version": planned["briefs"],
        "merged": merged,
        "checked": ctx.result_of("check"),
        "form": revised["form"],
        "hd": FW.Headings(tuple(revised["form"]["headings"])),
        "rows": {vid: [row_of(r) for r in rs] for vid, rs in raw.items()},
        "packets": packets_of(ctx, cut),
        "pages": {v["vid"]: len(v["pages"]) for v in cut["visits"]},
        "names": EP.names_of(cut["visits"]),
    }


def _queue(task: dict[str, Any], texts: dict[str, EP.Parts], rng: random.Random, wanted: int, only: list[str] | None,
           exclude: set[str]) -> list[str]:  # fmt: skip
    return list(only) if only is not None else MR.visits_for(task, texts, wanted, rng, exclude)


def reading(ctx: Ctx, runs: Runs, task: dict[str, Any], texts: dict[str, EP.Parts], name: str, wanted: int,
            only: list[str] | None = None, exclude: frozenset[str] = frozenset()) -> MR.Count:  # fmt: skip
    """One reading: visits taken to ``wanted`` rows (0: every visit of ``only``, or all), read by both readers,
    code's counts. A visit whose reader left no usable answer twice is dropped and the next one drawn."""
    rng = random.Random(MR.seed(task["merged"], name))
    queue, taken, count = _queue(task, texts, rng, wanted, only, set(exclude)), [], MR.Count()
    pages = 0
    while queue and not (wanted and sum(v.rows for v in taken) >= wanted) and pages < MR.MAX_PAGES:
        vid = queue.pop(0)
        room = MR.MAX_PAGES - pages if wanted else 0
        v = MR.take_visit(vid, texts, task["rows"].get(vid) or [], task["packets"][vid], task["hd"], room, rng)
        if v.chunks:
            taken.append(v)
            pages += len(v.pages())
    planted = MR.plant(taken, rng)
    if planted is None:
        raise Void(f"reading {name}: no sentence read states one value of its own, so no control could be planted")
    answers: dict[str, Any] = {}
    kept: list[MR.Visit] = []
    MR.prefetch(runs, name, taken, task["version"])
    for v in taken:
        if ctx.should_pause():
            raise _Paused
        try:
            answers[v.vid] = MR.read(runs, name, v, task["version"])
            kept.append(v)
        except Failed as exc:
            if v is planted:
                raise Void(f"reading {name}: the control's visit left no usable answer ({exc.key})") from exc
            count.dropped.append(v.vid)
    MR.tally(kept, answers, count)
    if count.control != "caught":
        raise Void(f"reading {name}: the planted sentence of {planted.vid} was not found missing by both readers")
    return count


def repair(runs: Runs, task: dict[str, Any], texts: dict[str, EP.Parts], missed: list[dict[str, Any]]) -> tuple[dict[str, EP.Parts], dict[str, list[tuple[str, int]]]]:  # fmt: skip
    """The confirmed misses through the reviser, as its first instruction: the entries changed (as parts), and
    the pages each one's inserted additions cite."""
    changed: dict[str, EP.Parts] = {}
    added: dict[str, list[tuple[str, int]]] = {}
    asked: dict[str, VR.Missed] = {}
    for m in missed:
        asked.setdefault(m["vid"], ("revise:bar", {}))[1].setdefault((m["file"], m["p"]), []).append(m["fact"])
    vids = sorted(asked)
    # The repair is the reviser's run: it follows the firm's batch setting for ``revise``.
    VR.prefetch(runs, [(v, task["rows"].get(v) or [], texts[v], task["packets"][v]) for v in vids], asked)
    for vid in vids:
        rows = task["rows"].get(vid) or []
        parts, _counts, pages = VR.revise_entry(runs, vid, rows, texts[vid], task["hd"], task["packets"][vid], asked[vid])  # fmt: skip
        if EP.render(parts) != EP.render(texts[vid]):
            changed[vid], added[vid] = parts, pages
    return changed, added


def rebuilt(checked: dict[str, Any], form: dict[str, Any], changed: dict[str, str], added: dict[str, list[tuple[str, int]]],
            parts: dict[str, EP.Parts]) -> dict[str, Any]:  # fmt: skip
    """The check step's table with the repaired entries: text, parts, cites (the Source cell names an addition's
    pages) and table rows, rebuilt by the revise and check steps' own code. `parts` holds each changed entry."""
    out = {**checked, "entry_texts": {**checked["entry_texts"], **changed}}
    if "entry_parts" in checked:
        out["entry_parts"] = {**checked["entry_parts"], **EP.as_json({vid: parts[vid] for vid in changed})}
    out["entries"] = VR._cited(checked["entries"], added)
    by_id = {e["id"]: e for e in out["entries"]}
    out["rows"] = [
        _row(by_id[r["entries"][0]], parts[r["entries"][0]], form) if r["entries"][0] in changed else r
        for r in checked["rows"]
    ]
    return out


def _changed_parts(task: dict[str, Any], judged: dict[str, Any]) -> dict[str, EP.Parts]:
    """The changed entries as parts: as the measure kept them, or read from the text a hold saved before
    2026-12-10 kept alone."""
    held = judged.get("changed_parts") or {}
    return {vid: EP.from_json(held[vid]) if vid in held else EP.parse(text, task["hd"], task["names"].get(vid, ()))
            for vid, text in judged["changed"].items()}  # fmt: skip


def _named(count: MR.Count) -> list[str]:
    """The judged misses and unsupported sentences, for SMD's hold reason (never the firm's)."""
    out = [f"{m['vid']} {m['file']} p.{m['p']}: {m['fact']}" for m in count.missed[:6]]
    return out + [f"{w['vid']}: {w['sentence'][:100]}" for w in count.wrong[:6]]


def _met(count: MR.Count, whole: bool) -> bool:
    if whole:
        return not count.missed and not count.wrong
    miss, wrong = count.rates()
    return miss < MR.BAR and wrong < MR.BAR


def _judge(ctx: Ctx, runs: Runs, task: dict[str, Any], texts: dict[str, EP.Parts], bar: dict[str, Any]) -> dict[str, Any]:  # fmt: skip
    """Every reading the rule asks for, each one's counts added to ``bar`` as found; the bar and the entries
    changed, ``met`` true or false."""
    total = sum(len(task["rows"].get(v) or []) for v in texts)
    whole = total < MR.FACTS_WANTED
    bar |= {"basis": "whole" if whole else "rate", "readings": [], "repaired": {}}
    first = reading(ctx, runs, task, texts, "1", 0 if whole else MR.FACTS_WANTED)
    bar["readings"].append(first.record())
    changed: dict[str, str] = {}
    added: dict[str, list[tuple[str, int]]] = {}
    bar |= {"changed": changed, "added": added}
    if _met(first, whole):
        return {
            **bar,
            "met": True,
            "judged": first.record(),
            "named": _named(first),
            "changed": changed,
            "added": added,
        }
    if first.missed:
        fixed, added = repair(runs, task, texts, first.missed)
        texts = {**texts, **fixed}
        changed = {vid: EP.render(p) for vid, p in fixed.items()}
        bar |= {"changed": changed, "added": added, "changed_parts": EP.as_json(fixed)}
    bar["repaired"] = {"facts": len(first.missed), "visits": len({m["vid"] for m in first.missed}),
                       "entries_changed": len(changed)}  # fmt: skip
    if whole and first.missed and not first.wrong:
        again = reading(ctx, runs, task, texts, "2", 0, only=sorted({m["vid"] for m in first.missed}))
        bar["readings"].append(again.record())
        return {
            **bar,
            "met": _met(again, True),
            "judged": again.record(),
            "named": _named(again),
            "changed": changed,
            "added": added,
        }
    if whole:
        return {
            **bar,
            "met": False,
            "judged": first.record(),
            "named": _named(first),
            "changed": changed,
            "added": added,
        }
    second = reading(ctx, runs, task, texts, "2", first.rows, exclude=frozenset(first.visits))
    bar["readings"].append(second.record())
    both = MR.pooled([first, second])
    return {
        **bar,
        "met": _met(both, False),
        "judged": both.record(),
        "named": _named(both),
        "changed": changed,
        "added": added,
    }


def _done(task: dict[str, Any], judged: dict[str, Any], spent: int, checked_by: str = "") -> Done:
    table = (
        rebuilt(task["checked"], task["form"], judged["changed"], judged["added"], _changed_parts(task, judged))
        if judged["changed"]
        else task["checked"]
    )
    bar = {k: v for k, v in judged.items() if k not in ("changed", "added", "named", "changed_parts")}
    bar |= {"checked_by_smd": bool(checked_by), **({"clearance": checked_by[:300]} if checked_by else {})}
    return Done({**table, "bar": bar, "usage_micros": spent})


def _reason(judged: dict[str, Any]) -> str:
    j = judged["judged"]
    named = "; ".join(judged.get("named") or [])
    return (f"{judged['basis']}: {j['missing']} of {j['rows']} rows missing, {j['wrong']} of {j['sentences']} "
            f"sentences unsupported ({named}); readings {json.dumps(judged['readings'])}")[:900]  # fmt: skip


def measure_step(ctx: Ctx) -> Outcome:
    task = _task(ctx)
    held, said = ctx.saved(), ctx.clearance()
    if isinstance(held, dict) and "judged" in held and said is not None:
        return _done(task, held, 0, checked_by=said or "cleared")  # checked by SMD: filed as the hold left it
    runs = Runs.of(ctx, ctx.result_of("pages"))
    texts = EP.of_result(task["checked"], task["hd"], task["names"])
    bar: dict[str, Any] = {}
    try:
        judged = _judge(ctx, runs, task, texts, bar)
    except _Paused:
        return Retry()
    except Failed as exc:  # a repair run that failed outright (time, budget)
        return exc.help()
    except Void as exc:
        # What was found so far is what a person's clearance files (the notes say the measure did not count).
        found = bar.get("readings") or []
        ctx.save({"basis": "void", "readings": found, "repaired": bar.get("repaired") or {}, "met": False,
                  "judged": found[-1] if found else {}, "void": True, "changed": bar.get("changed") or {},
                  "changed_parts": bar.get("changed_parts") or {},
                  "added": bar.get("added") or {}})  # fmt: skip
        return NeedHelp(VOID, tried=str(exc)[:900])
    if judged["met"]:
        return _done(task, judged, runs.spent)
    ctx.save(judged)  # what a person's clearance files, never read again
    return NeedHelp(NOT_MET, tried=_reason(judged))


__all__ = ["NOT_MET", "VOID", "measure_step", "reading", "rebuilt", "repair"]
