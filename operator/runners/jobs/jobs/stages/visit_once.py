"""`visit_once`: each visit stated once, composed from its cited pages
(composition tier, full lane only; docs/plans/chron-visit-once/plan.md).

Between `merge` and `group`. Reads ``merged_union.md`` (merge's output, kept
byte-equal to ``merged.md``), ``clusters.md`` and the saved page text, and
rewrites ``merged.md`` (temp + rename) with the same entries in the same order.
Code makes every decision; the paid calls (``visit_once_calls``) only extract
facts, merge them per label, repair a heading and read for what is missing.

* Form: ``form.visits_form``. `each_writeup` copies the union and exits 0 at $0.
* Eligible visit: a cluster of >= 2 fragments, an unlabelled date line, a union
  entry of >= 400 words that parses, citing only pages with saved text.
  Everything else passes through byte-identical, never a failure.
* Order and budget before any call: largest repeat per dollar first; a visit
  starts only if its price (pages cited x rate) fits the compose budget,
  cap - spent at the stage's FIRST start - reserve, where the cap is the
  job's cap or what the month's budget leaves, whichever is less, and the
  reserve is what the later paid stages need (a redo: the delivered job's
  spend after merge; otherwise their projections, ``projection.later_usd``).
  The rest are `not_selected`, counted. The spend at the first start is kept
  in the record, so a resume selects the same visits and its own spend is
  counted once.
* Before EVERY model call the stage's spend since its first start, plus the
  largest call it has made, must fit the compose budget; a call that does not
  fit stops the stage: that visit and every later selected one keep their
  union entries as `not_selected` (never `fell_back`), exit 0 with counts.
* A redo stops the job here (exit 2, held, merged.md stays the union) the
  moment it cannot state every eligible visit once: one fell back, one was not
  selected, or none was composed (``visit_once_redo``). Its unit is never in
  the `each_writeup` form: such a unit holds, and ``release`` refuses it.
* Pieces are cut from every ELIGIBLE visit's pages, so a piece's pages (and
  its saved answer) never move with the selection.
* A redo (``job.redo_of``) reads the delivered job's side copy (``redo-prior``)
  and does not start (exit 3, $0) when that copy is missing or when the
  delivered job's applied entry read edits exceed 8% of the projected
  sentences. A job that is not a redo never reads that copy.
* Per visit: facts, merge per label (rule 5), invented test, compose, code
  check, repair per heading (rule 5), net, reader (<= 2 rounds), accept; else
  the union entry, `fell_back` with its reason. An undated fact is used only
  when no union entry of another date cites one of its pages.
* Hold (exit 2): after the first three visits, and every 10th, when any fell
  back or words after/before exceed 0.70. Nothing more is spent; merged.md
  stays the union.
* Record: ``runs/<unit>/visit_once.json``, counts only.

A HELD unit is released to the `each_writeup` form by SMD, so a resume
copies the union at $0::

    python -m jobs.stages.visit_once release --slug-dir <dir> --unit <u> --why "<text>"
"""

from __future__ import annotations

import argparse
import importlib
import json
import os
import sys
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from ..limits import LimitHold
from ..medchron import form as FORM, redo_reuse as _redo_reuse
from ..medchron.config import VISITS_EACH
from . import merge_falsify as mf, visit_once_check as C, visit_once_redo as R
from .base import StageRun, read_json, read_jsonl
from .visit_once_compose import Ctx, Result, compose_visit, cut_pieces, page_dates, page_id
from ..text_rules import ENTRY_START

STAGE = "visit_once"
UNION, MERGED, RECORD = "merged_union.md", "merged.md", "visit_once.json"
EXIT_HELD, EXIT_REFUSED = 2, 3
RATE = 0.066  # dollars per page cited, measured 2026-12-02 on three visits
MIN_WORDS = 400
HOLD_RATIO = 0.70
HOLD_FIRST, HOLD_EVERY = 3, 10
EDIT_SHARE = 0.08  # ``medchron/update/entry_read.EDIT_SHARE``, the tripwire
INSIDE_SHARE = 0.6  # a composed visit's sentences, as a share of its union entry's
PRIOR_DIR = _redo_reuse.PRIOR_DIR  # the delivered job's read-only side copy, staged by ``redo_seed``


def _calls() -> Any:
    """The paid calls (``visit_once_calls``); tests replace this."""
    return importlib.import_module(".visit_once_calls", __package__)


# ---- the visits ----------------------------------------------------------------------
@dataclass
class Visit:
    idx: int
    start: int
    end: int
    text: str
    fragments: int
    entry: C.Entry | None = None
    why: str = ""  # an ineligible visit's reason
    pages: set[C.Page] = field(default_factory=set)

    @property
    def words(self) -> int:
        return C.words(self.text)

    def score(self) -> float:
        n = max(self.fragments, 1)
        return self.words * (n - 1) / n / (max(len(self.pages), 1) * RATE)


def spans(text: str) -> list[tuple[int, int]]:
    """Each entry's (start, end) in the union text, its trailing blank lines
    included, so an entry left alone is left byte for byte."""
    starts = [m.start() for m in ENTRY_START.finditer(text)]
    return [(s, starts[i + 1] if i + 1 < len(starts) else len(text)) for i, s in enumerate(starts)]


def read_visits(sr: StageRun, union: str, hd: mf.Headings, calls: Any) -> list[Visit]:
    d = sr.slug_dir / "runs" / sr.unit.unit
    clusters = (
        mf.parse_clusters((d / "clusters.md").read_text(encoding="utf-8")) if (d / "clusters.md").is_file() else []
    )
    sp = spans(union)
    out = [Visit(i, s, e, union[s:e].strip(), 0) for i, (s, e) in enumerate(sp)]
    if len(sp) != len(clusters):
        for v in out:
            v.why = "entries and clusters differ in count"
        return out
    for v, c in zip(out, clusters):
        v.fragments = int(c.get("n") or 0)
        _eligibility(v, hd)
    cited = {p for v in out if not v.why for p in v.pages}
    have = set(calls.page_texts(sr, cited)) if cited else set()
    for v in out:
        if not v.why and v.pages - have:
            v.why = "a cited page has no saved text"
    return out


def _eligibility(v: Visit, hd: mf.Headings) -> None:
    if v.fragments < 2:
        v.why = "one fragment"
        return
    try:
        v.entry = C.parse_entry(v.text, hd)
    except C.ParseError as exc:
        v.why = f"does not parse ({exc})"
        return
    c = v.entry.cites()
    v.pages = set(c.pages)
    if v.entry.label:
        v.why = "labelled date line"
    elif v.words < MIN_WORDS:
        v.why = "under 400 words"
    elif c.bare or c.files or not c.pages:
        v.why = "cites a file or exhibit without pages"


# ---- money ---------------------------------------------------------------------------
def money(sr: StageRun) -> tuple[float, float, Any] | None:
    """(cap, spent, pricing) by the driver's own limits (``entry_audit_io.check_limits``):
    the cap is the job's cap or what the month's budget leaves this job,
    whichever is less (``limits.check_before_paid``). None when no rate card can be read."""
    from .. import budget, paid
    from ..medchron import job as job_mod

    try:
        pricing = paid.load_pricing()
    except (OSError, ValueError, KeyError, budget.BudgetError):
        return None
    job, cfg = sr.job, sr.cfg
    cap = cfg.per_job_cap_usd if job.cap_usd is None else min(job.cap_usd, cfg.per_job_cap_usd)
    month_left = float(cfg.monthly_budget_usd) - (getattr(job, "month_cents_used", None) or 0) / 100.0
    return min(cap, month_left), paid.budget(pricing, cap, job_mod.usage_ledgers(job)).refresh(), pricing


def prior_dir(sr: StageRun) -> Path | None:
    """The delivered job's side copy, read only by a redo (``job.redo_of``)
    and only when it is there."""
    p = sr.slug_dir.parent / PRIOR_DIR
    return p if getattr(sr.job, "redo_of", None) and p.is_dir() else None


#: Ledger stage names of paid calls made before this stage under another name.
LEDGER_BEFORE = frozenset({"compose", "billing"})


def reserve(sr: StageRun, pricing: Any) -> float:
    """What the paid stages after this one need: a redo's, the delivered job's
    spend on every stage after this one, 100%; otherwise their projections
    (``projection.later_usd``; an unprojected stage adds 0)."""
    if pricing is None:
        return 0.0
    prior = prior_dir(sr)
    if prior is not None:
        from ..medchron.dag import ORDER

        # Ledger rows name some stages by their paid call, not their dag row:
        # the map writes "compose", billing_extract writes "billing". Both run
        # before this stage and a redo reuses them, so they are not reserved
        # (the A&P dry run 2026-12-03 reserved $48.76 of them by mistake).
        before = set(ORDER[: ORDER.index(STAGE) + 1]) | LEDGER_BEFORE
        rows = read_jsonl(prior / "runs" / sr.unit.unit / "usage-ledger.jsonl")
        return float(sum(pricing.price_row(r) for r in rows if r.get("stage") not in before))
    later = getattr(sr, "later_usd", None)
    return float(later(STAGE) or 0.0) if later is not None else 0.0


def prior_applied(sr: StageRun) -> int:
    prior = prior_dir(sr)
    rec = read_json(prior / "runs" / sr.unit.unit / "entry_read.json", {}) if prior else {}
    return int(rec.get("applied") or 0) if isinstance(rec, dict) else 0


def _sentences(text: str) -> int:
    from ..medchron.update.entry_lines import count_sentences

    return count_sentences(text) if text.strip() else 0


# ---- the plan ($0) ---------------------------------------------------------------------
@dataclass
class Plan:
    visits: list[Visit]
    eligible: list[Visit]
    selected: list[Visit]
    not_selected: list[Visit]
    cap: float | None
    spent: float | None
    reserve: float
    budget: float
    pricing: Any
    why_none: str = ""


def make_plan(sr: StageRun, union: str, calls: Any, start_spent: float | None = None) -> Plan:
    """The selection, priced against cap - spent - reserve, where spent is the
    spend at the stage's first start when one is recorded (`start_spent`)."""
    hd = mf.Headings.from_config(sr.cfg)
    vs = read_visits(sr, union, hd, calls)
    eligible = sorted((v for v in vs if not v.why), key=lambda v: (-v.score(), v.idx))
    m = money(sr)
    if m is None:
        return Plan(vs, eligible, [], list(eligible), None, None, 0.0, 0.0, None, "no rate card on this host")
    cap, spent, pricing = m
    if start_spent is not None:
        spent = start_spent
    res = reserve(sr, pricing)
    budget = cap - spent - res
    selected, total = [], 0.0
    for i, v in enumerate(eligible):
        price = len(v.pages) * RATE
        if total + price > budget:
            return Plan(vs, eligible, selected, eligible[i:], cap, spent, res, budget, pricing)
        selected.append(v)
        total += price
    return Plan(vs, eligible, selected, [], cap, spent, res, budget, pricing)


def plan_dict(p: Plan) -> dict[str, Any]:
    cited = sum(len(v.pages) for v in p.selected)
    distinct = len({pg for v in p.selected for pg in v.pages})
    projected = round(cited * RATE, 2)
    return {
        "eligible": len(p.eligible),
        "selected": len(p.selected),
        "not_selected": len(p.not_selected),
        "not_selected_words": sum(v.words for v in p.not_selected),
        "ineligible": len(p.visits) - len(p.eligible),
        "page_citations": cited,
        "distinct_pages": distinct,
        "projected_compose_usd": projected,
        "reserve_usd": round(p.reserve, 2),
        "spent_usd": None if p.spent is None else round(p.spent, 2),
        "total_usd": None if p.spent is None else round(p.spent + projected + p.reserve, 2),
        "cap_usd": p.cap,
        "why_none": p.why_none,
    }


def _form_unrecorded(sr: StageRun) -> str:
    """The visits form without recording it: a dry run, the projection and a
    rehearsal write nothing (``visits_form`` records on first call)."""
    slug_dir, unit = Path(sr.slug_dir), sr.unit.unit
    kept = FORM.visits_read(slug_dir, unit)
    return kept or FORM.visits_decide(slug_dir, unit, sr.cfg, getattr(sr, "job", None))[0]


def unpaid(sr: StageRun) -> bool:
    """For the driver (``dag.Stage.unpaid_when``): this run spends nothing,
    the unit being in the `each_writeup` form. Reads, never records."""
    return _form_unrecorded(sr) == VISITS_EACH


def plan(sr: StageRun) -> dict[str, Any]:
    """The dry run ($0): what would be composed, and what it would cost."""
    union = _union(sr.slug_dir / "runs" / sr.unit.unit, write=False)
    if _form_unrecorded(sr) == VISITS_EACH:
        return {"form": VISITS_EACH, "selected": 0, "projected_compose_usd": 0.0}
    return {"form": "once", **plan_dict(make_plan(sr, union, _calls()))}


def rehearse(sr: StageRun) -> list[str]:
    """For ``jobs rehearse``: the plan in lines. Calls nothing."""
    try:
        p = plan(sr)
    except FileNotFoundError:
        return ["no merged_union.md yet (merge has not run)"]
    return [f"visit_once {k}: {v}" for k, v in p.items()]


def projected_usd(sr: StageRun) -> float | None:
    """What the stage is projected to add, for the driver's limits."""
    try:
        return float(plan(sr).get("projected_compose_usd") or 0.0)
    except FileNotFoundError:
        return None


# ---- the stage -------------------------------------------------------------------------
def _atomic(path: Path, data: bytes) -> None:
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_bytes(data)
    os.replace(tmp, path)


def _union(d: Path, write: bool = True) -> str:
    """The union text: merge's ``merged_union.md``; a run dir from before it
    existed gets one copied from ``merged.md`` (same bytes)."""
    u = d / UNION
    if not u.is_file():
        data = (d / MERGED).read_bytes()
        if not write:
            return data.decode("utf-8")
        _atomic(u, data)
    return u.read_text(encoding="utf-8")


def _hold_due(results: list[Result]) -> str | None:
    if any(r.status == "fell_back" for r in results):
        return "a visit fell back"
    before = sum(r.words_before for r in results)
    after = sum(r.words_after for r in results)
    if before and after / before > HOLD_RATIO:
        return f"words after/before {after / before:.2f} over {HOLD_RATIO}"
    return None


def _record(d: Path, p: Plan | None, results: dict[int, Result], extra: dict[str, Any]) -> None:
    rs = list(results.values())
    fell: dict[str, int] = {}
    for r in rs:
        if r.status == "fell_back":
            fell[r.reason] = fell.get(r.reason, 0) + 1
    rec: dict[str, Any] = {**(plan_dict(p) if p else {}), **extra}
    rec.update(
        composed=sum(r.status == "composed" for r in rs),
        kept=sum(r.status == "kept" for r in rs),
        fell_back=sum(fell.values()),
        fell_back_by_reason=fell,
        words_before=sum(r.words_before for r in rs),
        words_after=sum(r.words_after for r in rs),
        net_paragraphs=sum(r.net for r in rs),
        reader_paragraphs=sum(r.reader for r in rs),
        invented_dropped=sum(r.invented for r in rs),
        cross_heading_repeats=sum(r.repeats for r in rs),
    )
    _atomic(d / RECORD, (json.dumps(rec, indent=1) + "\n").encode("utf-8"))


def _refuses(sr: StageRun, p: Plan) -> str | None:
    """The redo's do-not-start test, $0."""
    if prior_dir(sr) is None:
        return None
    applied = prior_applied(sr)
    d = sr.slug_dir / "runs" / sr.unit.unit
    singles = (d / "entries.md").read_text(encoding="utf-8") if (d / "entries.md").is_file() else ""
    picked = {v.idx for v in p.selected}
    outside = _sentences(singles) + sum(_sentences(v.text) for v in p.visits if v.idx not in picked)
    projected = outside + INSIDE_SHARE * sum(_sentences(v.text) for v in p.selected)
    if applied > EDIT_SHARE * max(projected, 0):
        return f"{applied} applied edits on {projected:.0f} projected sentences (over {EDIT_SHARE:.0%})"
    return None


def run(sr: StageRun) -> int:
    d = sr.slug_dir / "runs" / sr.unit.unit
    union = _union(d)
    if getattr(sr.job, "redo_of", None) and union.strip() and FORM.visits_form(sr) == VISITS_EACH:
        _atomic(d / MERGED, union.encode("utf-8"))
        _record(d, None, {}, {"form": VISITS_EACH, "held": R.EACH_HELD, "dollars": 0.0})
        sr.log(f"visit_once: the redo stops here: {R.EACH_HELD}")
        return R.EXIT_REDO
    if FORM.visits_form(sr) == VISITS_EACH or not union.strip():
        _atomic(d / MERGED, (d / UNION).read_bytes())
        # A redo with no visit at all states each of none once: its counts are on record.
        counts = (
            dict.fromkeys(("eligible", "not_selected", "not_selected_words"), 0)
            if getattr(sr.job, "redo_of", None)
            else {}
        )
        _record(d, None, {}, {"form": FORM.visits_form(sr), "dollars": 0.0, **counts})
        sr.log("visit_once: each write-up kept as merged; nothing spent")
        return 0
    if getattr(sr.job, "redo_of", None) and prior_dir(sr) is None:
        why = f"the delivered job's side copy ({PRIOR_DIR}) is missing"
        _atomic(d / MERGED, union.encode("utf-8"))
        _record(d, None, {}, {"form": "once", "refused": why, "dollars": 0.0})
        sr.log(f"visit_once: the redo does not start: {why}")
        return EXIT_REFUSED
    calls = _calls()
    started = read_json(d / RECORD, {})
    resumed = isinstance(started, dict) and bool(started.get("in_progress"))
    p = make_plan(sr, union, calls, float(started["start_spent_usd"]) if resumed else None)
    sr.log(f"visit_once: {len(p.eligible)} eligible, {len(p.selected)} selected, {len(p.not_selected)} not selected")
    why = _refuses(sr, p)
    if why is not None:
        _atomic(d / MERGED, union.encode("utf-8"))
        _record(d, p, {}, {"form": "once", "refused": why, "dollars": 0.0})
        sr.log(f"visit_once: the redo does not start: {why}")
        return EXIT_REFUSED
    if not resumed:
        stage_usd = calls.usd_spent(sr, p.pricing) if p.pricing is not None else 0.0
        start = {"in_progress": True, "start_spent_usd": p.spent or 0.0, "start_stage_usd": stage_usd}
        _atomic(d / RECORD, (json.dumps(start, indent=1) + "\n").encode("utf-8"))
        started = start
    return _compose_all(sr, d, union, p, calls, float(started.get("start_stage_usd") or 0.0))


class _Guard:
    """Before every model call: the stage's spend since its first start, plus
    the largest call it has made, must fit the compose budget."""

    def __init__(self, sr: StageRun, p: Plan, calls: Any, base: float) -> None:
        self.sr, self.p, self.calls, self.base = sr, p, calls, base
        self.last = self.since()
        self.largest = 0.0

    def since(self) -> float:
        return self.calls.usd_spent(self.sr, self.p.pricing) - self.base if self.p.pricing is not None else 0.0

    def __call__(self, stage: str) -> None:
        if stage != STAGE:
            return
        now = self.since()
        self.largest, self.last = max(self.largest, now - self.last), now
        if now + self.largest > self.p.budget:
            raise C.BudgetStop(f"{now:.2f} spent + {self.largest:.2f} next over {self.p.budget:.2f}")


def _bind(sr: StageRun, guard: _Guard) -> None:
    """The guard runs after the driver's own limits, before every paid call."""
    outer = sr.before_request

    def before(stage: str) -> None:
        if outer is not None:
            outer(stage)
        guard(stage)

    sr.before_request = before
    if sr._doorway is not None:
        sr._doorway.before_request = before


def _compose_all(sr: StageRun, d: Path, union: str, p: Plan, calls: Any, base: float) -> int:
    pages = {pg for v in p.eligible for pg in v.pages}
    c = Ctx(sr, calls, mf.Headings.from_config(sr.cfg), dict(sr.cfg.get("format", "visit_headings") or {}),
            calls.page_texts(sr, pages) if pages else {}, {page_id(pg): pg for pg in pages},
            cut_pieces(p.eligible), page_dates=page_dates(p.visits))  # fmt: skip
    guard = _Guard(sr, p, calls, base)
    _bind(sr, guard)
    results: dict[int, Result] = {}
    rate, pages_done, late = RATE, 0, []
    for n, v in enumerate(p.selected):
        if guard.since() + len(v.pages) * rate > p.budget:
            late = p.selected[n:]
            break
        try:
            results[v.idx] = compose_visit(c, v)
        except C.BudgetStop as exc:
            # The stopped visit is not a fall-back: it and every later one were
            # not composed for want of budget, so they are not_selected.
            late = p.selected[n:]
            sr.log(f"visit_once: the compose budget stops the stage at visit {n + 1}: {exc}")
            break
        except LimitHold:
            raise
        except Exception as exc:  # noqa: BLE001 - one visit keeps its union entry
            results[v.idx] = Result("fell_back", f"a call failed ({type(exc).__name__})", v.text, v.words, v.words)
        pages_done += len(v.pages)
        if p.pricing is not None and pages_done:
            rate = max(RATE, guard.since() / pages_done)
        k = len(results)
        if k == HOLD_FIRST or (k > HOLD_FIRST and k % HOLD_EVERY == 0):
            held = _hold_due(list(results.values()))
            if held:
                _atomic(d / MERGED, union.encode("utf-8"))
                _record(d, p, results, {"form": "once", "held": held, "dollars": _dollars(sr, p, calls)})
                sr.log(f"visit_once: held after {k} visit(s): {held}")
                return EXIT_HELD
    p.not_selected = late + p.not_selected
    p.selected = [v for v in p.selected if v not in late]
    out = _assemble(union, p.visits, results)
    if getattr(sr.job, "redo_of", None) and (held := R.short(p, results)) is not None:
        _atomic(d / MERGED, union.encode("utf-8"))
        _record(d, p, results, {"form": "once", "held": held, "dollars": _dollars(sr, p, calls)})
        sr.log(f"visit_once: the redo stops here: {held}")
        return R.EXIT_REDO
    _atomic(d / MERGED, out.encode("utf-8"))
    _record(d, p, results, {"form": "once", "dollars": _dollars(sr, p, calls)})
    sr.log(f"visit_once: {sum(r.status == 'composed' for r in results.values())} composed, "
           f"{sum(r.status == 'kept' for r in results.values())} kept, "
           f"{sum(r.status == 'fell_back' for r in results.values())} fell back")  # fmt: skip
    return 0


def _dollars(sr: StageRun, p: Plan, calls: Any) -> float | None:
    return None if p.pricing is None else round(calls.usd_spent(sr, p.pricing), 4)


def _assemble(union: str, visits: list[Visit], results: dict[int, Result]) -> str:
    """The union with each composed visit replaced in place; the stage
    falsifier restores any visit whose citations, date line or provider moved."""
    out, at = [], 0
    for v in visits:
        r = results.get(v.idx)
        if r is None or r.status != "composed":
            continue
        why = C.falsified(v.text, r.text)
        if why is None and len(ENTRY_START.findall(r.text.strip())) != 1:
            why = "entry count"  # the composed text would open another entry
        if why is not None:
            r.status, r.reason, r.words_after = "fell_back", f"stage falsifier: {why}", r.words_before
            continue
        tail = union[v.start : v.end][len(union[v.start : v.end].rstrip()) :]
        out += [union[at : v.start], r.text.rstrip(), tail]
        at = v.end
    out.append(union[at:])
    text = "".join(out)
    if len(spans(text)) != len(visits):  # entries out == clusters in, or nothing changes
        for r in results.values():
            if r.status == "composed":
                r.status, r.reason, r.words_after = "fell_back", "stage falsifier: entry count", r.words_before
        return union
    return text


# ---- SMD's release of a held unit ($0) -------------------------------------------------
def release(slug_dir: Path, unit: str, why: str) -> str:
    """Record `each_writeup` for `unit`, with `why`: a resume copies the union at $0.
    Refused for a redo's unit (``visit_once_redo.release_refusal``)."""
    refused = R.release_refusal(Path(slug_dir), unit)
    if refused is not None:
        raise R.ReleaseRefused(refused)
    return FORM.visits_set(slug_dir, unit, VISITS_EACH, f"released by SMD: {why}")


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="python -m jobs.stages.visit_once")
    sub = ap.add_subparsers(dest="cmd", required=True)
    rel = sub.add_parser("release", help="record each_writeup for a held unit; a resume copies the union at $0")
    rel.add_argument("--slug-dir", required=True, type=Path)
    rel.add_argument("--unit", required=True)
    rel.add_argument("--why", required=True)
    a = ap.parse_args(argv)
    if not a.why.strip():
        ap.error("--why must say why")
    try:
        print(f"visit_once: {a.unit} released to {release(a.slug_dir, a.unit, a.why.strip())}")
    except R.ReleaseRefused as exc:
        print(f"REFUSED: {exc}", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
