"""A paid check of a few visits, written and checked as the job would, never delivered.

    python -m jobs.medchron.visits sample <job_dir> --run <run dir> --vids v001,v002 --cap <usd> [--firm firm.yaml]

WHY (2026-12-04, plan chron-visit-first). Before a whole redo is spent, a few
of its visits are written by the real writer (``compose_visits``: each
packet of the visit, its later parts carrying the entry written so far) and
checked by the real ``visit_check`` with its one repair, so the result can be
read against the vendor's before the rest is bought.

WHAT IT TOUCHES. Nothing of the job's: the work goes into a scratch slug
beside the job's slug dir (``<data>/visit-samples/<unit>-<stamp>/``: a copy of the unit's file
list, its own ``form.json``, cut, packets, maps, repairs and usage ledger).
The run dir is read only: its saved page labels (``visit_answers/``) and its
``form.json``.

NO LABELLING. The cut reads the run's saved labeller answers
(``index.Saved``); a page with no saved answer is a refusal, $0, before any
paid call: one page's label can move a page into or out of any visit, so a
cut missing one is not the job's cut, and a sample of it says nothing about
the job.

THE CAP. Before every paid call the spend so far (the scratch usage ledger,
priced by the rate card) plus that call's projection (``visit_price``: the
packet as the writer is priced; a repair at ``CHECK_SHARE`` of its visit's
packets) is held against ``--cap``: a call that would pass it is never made,
and the sample stops there and prints what it has.

THE WRITER. The fact-list writer (``stages/compose_facts``), whatever the
job's own unit recorded: each packet's facts listed, joined by code, the entry
written once from the list and checked against it. Each visit's line adds what
that came to: rows extracted and after the merge, the ceiling, rows missing
and numbers stray after the repair, and repeats. Residual windows are never
written in a sample, so their words are none of the total.

THE CLIENT. The doorway the stages use: ``client_factory`` when given (the
tests' scripted client), else the Anthropic SDK client, which reads its
key from the environment the way every stage does.
"""

from __future__ import annotations

import json
import shutil
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable

from ..config import WRITER_FACTS
from . import index as IX, record as R

#: Beside the job's slug dir (``data/visit-samples/``), never under it: a
#: redo seeds from the slug dir, and no stage lists a directory beside it.
SAMPLES = "visit-samples"
SCRATCH = "{unit}-{stamp}"
STAGE_SETTING = "per_job_cap_usd"


class Refused(Exception):
    """The sample cannot run as asked; nothing was spent."""


class StrictSaved(IX.Saved):
    """``index.Saved``, recording every page no saved answer labels at all."""

    def __init__(self, run_dir: Path, model: str, dob: str | None = None) -> None:
        super().__init__(run_dir, model, dob)
        self.missing: list[tuple[str, int]] = []

    def answers(self, f: dict[str, Any], batch: list[Any]) -> dict[int, dict[str, Any]]:
        got = super().answers(f, batch)
        if len(batch) == 1:
            from . import labels as L
            from ...stages import saved_answers as SA

            user = L.render(f, batch)
            if not SA.saved_path(self.cache, IX.KIND, self.system, self.model, user).is_file():
                self.missing.append((str(f.get("name") or f.get("id")), int(batch[0].number)))
        return got


@dataclass
class Guard:
    """Each paid call held against the cap before it is made."""

    cap: float
    ledger: Path
    pricing: Any
    next_usd: float = 0.0
    stopped: str = ""
    joined: float = 0.0

    def spent(self) -> float:
        if not self.ledger.is_file():
            return 0.0
        total = 0.0
        for line in self.ledger.read_text(encoding="utf-8").splitlines():
            try:
                total += float(self.pricing.price_row(json.loads(line)))
            except (ValueError, KeyError, TypeError):
                continue
        return total

    def before(self, stage: str) -> None:
        from ...limits import LimitHold

        if self.spent() + self.next_usd > self.cap:
            self.stopped = f"{stage}: the next call, projected {self.next_usd:.2f} USD, would pass the cap"
            raise LimitHold(STAGE_SETTING, f"{STAGE_SETTING}: {self.stopped}")

    def before_batch(self, stage: str, items: int, _chars: int) -> None:
        keep, self.next_usd = self.next_usd, self.next_usd * max(items, 1)
        try:
            self.before(stage)
        finally:
            self.next_usd = keep


@dataclass
class VisitRow:
    vid: str
    packets: int
    #: The entry's words as its ceiling counts them (citations and the two header lines out), and its citations'.
    words: int = 0
    cite_words: int = 0
    held: bool | None = None
    held_by_class: dict[str, int] = field(default_factory=dict)
    reported_by_class: dict[str, int] = field(default_factory=dict)
    spend: float = 0.0
    note: str = ""
    #: What the fact-list writer recorded for the visit (``compose_facts.read``).
    facts: dict[str, Any] = field(default_factory=dict)

    def line(self) -> str:
        state = "not checked" if self.held is None else ("HELD" if self.held else "passed")
        f = self.facts
        rows = (f"rows extracted {f.get('rows_extracted', 0)} (gap pass {f.get('gap_rows', 0)}), "
                f"rows after merge {f.get('rows_after_merge', 0)} "
                f"(merged by key {f.get('merged_by_key', 0)}, by words {f.get('merged_by_words', 0)}), "
                f"ceiling {f.get('ceiling', 0)}{' (OVER)' if self.words > int(f.get('ceiling') or 0) else ''}, "
                f"shortened {f.get('shortened', 0)} of {f.get('write_groups', 1)} groups, "
                f"{f.get('shorten_refused', 0)} refused, "
                f"appended after shorten {len(f.get('appended_after_shorten') or [])}, "
                f"absent before repair {len(f.get('absent_before_repair') or [])}, "
                f"missing rows after repair {len(f.get('missing_after_repair') or [])}, "
                f"conflicts {len(f.get('conflicts') or [])}, loose {len(f.get('loose') or [])}, "
                f"code appended {len(f.get('code_appended') or [])}, "
                f"stray numbers {len(f.get('stray_after_repair') or [])}, restated {len(f.get('restated') or [])}, "
                f"repeats {f.get('repeats', 0)}, ") if f else ""  # fmt: skip
        return (f"{self.vid}: packets {self.packets}, {rows}entry words {self.words} (citations {self.cite_words}), {state}, held_by_class "
                f"{self.held_by_class or {}}, reported_by_class {self.reported_by_class or {}}, "
                f"spend {self.spend:.2f} USD{'; ' + self.note if self.note else ''}")  # fmt: skip


def card_path() -> Path:
    """The rate card: the seat's (``budget.PRICING_ENV``, else its fixed path),
    else this checkout's copy (a workspace or laptop run)."""
    import os

    from ... import budget

    card = Path(os.environ.get(budget.PRICING_ENV) or budget.PRICING_DEFAULT)
    if not card.is_file():
        card = Path(__file__).resolve().parents[5] / "adapter" / "cost_telemetry" / "anthropic_pricing.json"
    return card


def _text_path(f: dict[str, Any], slug: Path) -> str:
    p = Path(str(f.get("text_path") or ""))
    if p.is_file():
        return str(p)
    alt = slug / "text" / p.name
    return str(alt) if alt.is_file() else str(p)


def resumed(run_dir: Path, root: Path) -> tuple[Path, Path]:
    """(scratch slug dir, its run dir) of an earlier sample of this unit, to
    carry on in: its maps, checks and spend ledger stay, so a written visit
    is not written again and the cap counts what was spent before."""
    root, unit = Path(root), Path(run_dir).name
    d = root / "runs" / unit
    if not (d / "form.json").is_file() or not (root / "units" / f"{unit}.json").is_file():
        raise Refused(f"{root} is no earlier sample of unit {unit}")
    return root, d


def scratch(run_dir: Path, stamp: str | None = None) -> tuple[Path, Path]:
    """(scratch slug dir, its run dir): the unit's file list copied with each
    file's text path made readable, and the run's ``form.json`` with the
    visit-first form; nothing of the run is written."""
    run_dir = Path(run_dir)
    slug, unit = run_dir.parent.parent, run_dir.name
    root = slug.parent / SAMPLES / SCRATCH.format(unit=unit, stamp=stamp or time.strftime("%Y%m%dT%H%M%S"))
    d = root / "runs" / unit
    d.mkdir(parents=True)  # a second sample in the same second is refused, never mixed in
    files = json.loads((slug / "units" / f"{unit}.json").read_text(encoding="utf-8"))
    (root / "units").mkdir()
    rows = [{**f, "text_path": _text_path(f, slug)} for f in files]
    (root / "units" / f"{unit}.json").write_text(json.dumps(rows, indent=1), encoding="utf-8")
    form = {}
    if (run_dir / "form.json").is_file():
        form = json.loads((run_dir / "form.json").read_text(encoding="utf-8"))
    form["visits"] = R.VISIT_FIRST
    form["visit_writer"] = WRITER_FACTS
    (d / "form.json").write_text(json.dumps(form, indent=1) + "\n", encoding="utf-8")
    return root, d


def _stage_run(job: Any, cfg: Any, unit: Any, root: Path, guard: Guard, factory: Any, log: Any) -> Any:
    from ...stages.base import StageRun

    def no_seat() -> Any:
        raise Refused("a sample reads no matter: the seat is never opened")

    return StageRun(job=job, cfg=cfg, unit=unit, slug_dir=root, decided={}, log=log, seat_factory=no_seat,
                    client_factory=factory, before_request=guard.before, before_batch=guard.before_batch)  # fmt: skip


def run(
    job_dir: Path,
    run_dir: Path,
    vids: list[str],
    cap: float,
    cfg: Any,
    *,
    client_factory: Callable[[], Any] | None = None,
    pricing: Any = None,
    stamp: str | None = None,
    resume: Path | None = None,
    log: Callable[[str], None] = lambda _m: None,
) -> tuple[int, list[str]]:
    """(exit, lines): 0 every visit written and checked; 1 stopped at the cap;
    2 refused, $0. The lines are what the command prints. `resume` carries on
    in an earlier sample's scratch dir (``resumed``) instead of a new one."""
    from .. import job as job_mod
    from ...limits import LimitHold
    from ...stages import visit_cut as VCUT
    from .cut import PartitionError, cut
    from ... import llm

    job = job_mod.load(Path(job_dir))
    unit = next((u for u in job.units if u.unit == Path(run_dir).name), None)
    if unit is None:
        return 2, [f"REFUSED: the job names no unit {Path(run_dir).name}"]
    if pricing is None:
        from ... import budget

        pricing = budget.Pricing.load(card_path())
    model = llm.model_for(cfg, IX.TIER)
    try:
        root, d = resumed(Path(run_dir), resume) if resume else scratch(Path(run_dir), stamp)
    except Refused as exc:
        return 2, [f"REFUSED: {exc}"]
    guard = Guard(cap, d / "usage-ledger.jsonl", pricing)
    sr = _stage_run(job, cfg, unit, root, guard, client_factory, log)
    lab = StrictSaved(Path(run_dir), model, getattr(unit, "dob", None))
    try:
        c = cut(VCUT.unit_files(sr), cfg, labels=lab)
    except PartitionError as exc:
        return 2, [f"REFUSED: the partition invariant failed: {exc}"]
    if lab.missing:
        shown = ", ".join(f"{n} p.{p}" for n, p in lab.missing[:8])
        return 2, [f"REFUSED: {len(lab.missing)} page(s) have no saved label in {Path(run_dir) / IX.DIR} "
                   f"({shown}); a sample makes no labelling call"]  # fmt: skip
    rec = VCUT.write(sr, d, c, lab)
    rows = [r for r in rec["packets"] if r["kind"] == R.VISIT]
    have = {str(r["vid"]) for r in rows}
    gone = [v for v in vids if v not in have]
    if gone:
        why = "no writer packet (a history visit, or not a visit of this cut)"
        return 2, [f"REFUSED: {', '.join(gone)}: {why}; visits with packets: {', '.join(sorted(have)[:12])} ..."]
    rec["packets"] = [r for r in rec["packets"] if r["kind"] == R.VISIT and r["vid"] in vids]
    (d / R.NAME).write_text(json.dumps(rec, indent=1) + "\n", encoding="utf-8")
    out = {v: VisitRow(v, sum(1 for r in rows if r["vid"] == v)) for v in vids}
    try:
        _write(sr, d, rows, vids, out, guard, pricing)
        _join(sr, guard, out, pricing)
        _check(sr, d, vids, out, guard, pricing)
        rc = 0
    except LimitHold:
        rc = 1
        stopped = next((r for r in out.values() if r.held is None and not r.note), None)
        if stopped is not None:
            stopped.note = f"STOPPED: {guard.stopped}"
    lines = [f"sample of {len(vids)} visit(s) in {root}"]
    lines += [r.line() for r in out.values()]
    if guard.joined:
        lines.append(f"joining parts (assemble, merge): spend {guard.joined:.2f} USD")
    lines.append("residual windows: none written in a sample (0 words)")
    lines.append(f"total spend {guard.spent():.2f} USD of a {cap:.2f} USD cap"
                 + (f" (stopped before the call that would pass it: {guard.stopped})" if rc else ""))  # fmt: skip
    return rc, lines


def _write(sr: Any, d: Path, rows: list[dict[str, Any]], vids: list[str], out: dict[str, VisitRow], guard: Guard,
           pricing: Any) -> None:  # fmt: skip
    """The fact-list writer on each named visit (``compose_facts``)."""
    from .. import visit_price
    from ...stages import compose_facts as CF, compose_visits as CV

    for vid in vids:
        mine = sorted((r for r in rows if r["vid"] == vid), key=lambda r: int(r["part"]))
        before = guard.spent()
        guard.next_usd = visit_price.packets_usd([max(int(r["chars"]) for r in mine)], sr.cfg, pricing, d)
        try:
            got = CF.run(sr, d, mine)
        finally:
            out[vid].spend += guard.spent() - before
        out[vid].facts = CF.read(d, vid) or {}
        holds = CV.counts(d, mine)
        if got or holds:
            out[vid].note = f"the writer's exit {got}" if got else f"the job's map would hold: {holds}"


def _join(sr: Any, guard: Guard, out: dict[str, VisitRow], pricing: Any) -> None:
    """``assemble`` and ``merge`` over the written maps: a visit's parts become
    its one entry as in the job (merge asks the model only for what code
    cannot join)."""
    from .. import visit_price
    from ...stages import assemble, merge

    before = guard.spent()
    rec = R.read(sr.slug_dir / "runs" / sr.unit.unit) or {}
    chars = [int(r["chars"]) for r in rec.get("packets") or []]
    # A merge call reads a visit's written fragments, a share of its packets.
    guard.next_usd = visit_price.CHECK_SHARE * visit_price.packets_usd(chars, sr.cfg, pricing)
    try:
        for name, fn in (("assemble", assemble.run), ("merge", merge.run)):
            got = fn(sr)
            if got:
                for r in out.values():
                    r.note = r.note or f"{name} exit {got}: not checked"
                return
    finally:
        guard.joined = guard.spent() - before


def _check(sr: Any, d: Path, vids: list[str], out: dict[str, VisitRow], guard: Guard, pricing: Any) -> None:
    """The real ``visit_check`` on each named visit's entry: check, one repair, check again."""
    from .. import visit_price
    from ...stages import compose_facts as CF, saved_answers as SA, visit_check as VC
    from . import fact_write as FW, facts_check as FC

    hold = tuple(sr.cfg.get("levers", VC.HOLD_LEVER) or VC.DEFAULT_HOLD)
    max_misses = int(sr.cfg.get("levers", VC.LEVER, VC.DEFAULT_MAX_MISSES) or 0)
    rec = R.read(d) or {}
    p = VC.plan(d, rec, keep=False)
    ask = VC._asker(sr, d, SA)
    for vid in vids:
        row = out[vid]
        if row.note:
            continue
        mine = [e for e in p.entries if e.vid == vid]
        if len(mine) != 1:
            row.note = f"{len(mine)} entries matched to the visit, not one (the job's visit_check would hold)"
            continue
        e = mine[0]
        chars = [int(r["chars"]) for r in rec.get("packets") or [] if r.get("vid") == vid]
        before = guard.spent()
        guard.next_usd = visit_price.CHECK_SHARE * visit_price.packets_usd(chars, sr.cfg, pricing)
        try:
            r = VC.run_visit(e, p.visits[vid], p.alias, ask, vid, True, hold)
            r.problems += CF.held_numbers(d, vid)
        except SA.AskFailed as exc:
            row.note = f"the repair request {exc.reason}"
            continue
        finally:
            row.spend += guard.spent() - before
        row.words, row.cite_words = FC.words(e.text), FW.cite_words(e.text)
        row.held = VC.held(r, hold, max_misses)
        row.held_by_class = VC.by_class([r], hold, True)
        row.reported_by_class = VC.by_class([r], hold, False)
        (d / f"sample-{vid}.md").write_text(e.text + "\n", encoding="utf-8")


def remove(root: Path) -> None:
    """A finished sample's scratch slug (the caller's choice; the command keeps it)."""
    shutil.rmtree(root, ignore_errors=True)


__all__ = ["Refused", "StrictSaved", "Guard", "VisitRow", "scratch", "resumed", "run", "remove"]
