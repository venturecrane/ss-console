"""A redo's projection before it starts: what it will spend, against its cap. $0.

WHY (docs/plans/chron-visit-once/plan.md, "Redo (#4315)"; the A&P redo runs
under a hard cap). A redo re-runs the merge, composes each visit once
(``visit_once``) and runs every stage after it again. ``redo_form`` prints
this beside the request on ``--dry-run``, and refuses to stage or submit a
redo whose projected total is over the limit it would run under (``--cap``,
the firm's per-job cap or what the month's budget leaves, whichever is least),
that ``visit_once`` would refuse to start, or whose plan cannot compose every
eligible visit.

Per unit, from the delivered job's saved work and nothing else:

* ``merge_usd``: the delivered job's own merge spend (the redo pays it again);
* ``visit_once``: the stage's own plan (``visit_once.make_plan`` and
  ``plan_dict``), priced as the stage prices it, with the merge counted as
  already spent, so the visits it selects are the visits that fit;
* ``after_usd``: the stage's reserve, the delivered job's spend on every stage
  after it (``visit_once.reserve``).

The stage reads a throwaway tree of links into the saved work, so nothing in
the saved work is written and the delivered job's recorded visits form (it
was written each write-up at a time) is not read: a redo is `once`.
"""

from __future__ import annotations

import tempfile
from pathlib import Path
from types import SimpleNamespace
from typing import Any

from ..hand_delivery import Refused
from .redo_reuse import PRIOR_DIR

#: The files ``visit_once`` reads in a unit's run directory, linked as they are.
RUN_FILES = ("clusters.md", "exhibit_map.json", "entries.md")
#: The slug-level inputs its page texts come from (``visit_once_calls._exhibit_pages``).
SLUG_LINKS = ("units", "text")


def _union(run: Path) -> Path | None:
    """The delivered union: its ``merged_union.md``, else its ``merged.md``
    (a job delivered before ``visit_once`` wrote each write-up as merged)."""
    for name in ("merged_union.md", "merged.md"):
        if (run / name).is_file():
            return run / name
    return None


def _tree(tmp: Path, saved: Path, unit: str) -> Path | None:
    slug = tmp / saved.name
    run = slug / "runs" / unit
    run.mkdir(parents=True)
    union = _union(saved / "runs" / unit)
    if union is None:
        return None
    (run / "merged_union.md").symlink_to(union)
    for name in RUN_FILES:
        if (saved / "runs" / unit / name).is_file():
            (run / name).symlink_to(saved / "runs" / unit / name)
    for name in SLUG_LINKS:
        if (saved / name).exists():
            (slug / name).symlink_to(saved / name)
    if not (tmp / PRIOR_DIR).exists():
        (tmp / PRIOR_DIR).symlink_to(saved, target_is_directory=True)
    return slug


def _merge_usd(saved: Path, unit: str, pricing: Any) -> float:
    from ..stages.base import read_jsonl

    rows = read_jsonl(saved / "runs" / unit / "usage-ledger.jsonl")
    return float(sum(pricing.price_row(r) for r in rows if r.get("stage") == "merge"))


def project(saved: Path, units: list[str], cfg: Any, cap: float, old: str, month_cents_used: int) -> dict[str, Any]:
    """``{"units": {unit: {...}}, "total_usd", "cap_usd", "limit_usd",
    "refused"}``. A unit's spend counts against the next one's, as the job's
    one cap does. The total is held to the limit the job runs under
    (``visit_once.money``): the least of ``--cap``, the firm's per-job cap and
    what the month's budget leaves, read from the broker's allowance
    (``month_cents_used``)."""
    from ..stages import visit_once as vo

    out: dict[str, Any] = {"units": {}, "total_usd": None, "cap_usd": float(cap), "limit_usd": None, "refused": None}
    total = 0.0
    limit = float(cap)
    with tempfile.TemporaryDirectory(prefix="redo-plan-") as tmp:
        for u in units:
            slug = _tree(Path(tmp), Path(saved), u)
            if slug is None:
                out["refused"] = f"unit {u}: no merged text saved to plan from"
                return out
            job = SimpleNamespace(
                redo_of=old, cap_usd=float(cap), month_cents_used=int(month_cents_used),
                data_root=Path(tmp) / "no-ledger", slug=slug.name, units=[],
            )  # fmt: skip
            sr = SimpleNamespace(slug_dir=slug, unit=SimpleNamespace(unit=u), cfg=cfg, job=job, log=lambda _m: None)
            money = vo.money(sr)  # type: ignore[arg-type]
            if money is None:
                out["refused"] = "no rate card on this host: the redo cannot be priced"
                return out
            limit = min(limit, money[0])
            merge = _merge_usd(Path(saved), u, money[2])
            union = (slug / "runs" / u / "merged_union.md").read_text(encoding="utf-8")
            p = vo.make_plan(sr, union, vo._calls(), start_spent=total + merge)  # type: ignore[arg-type]
            row = {"merge_usd": round(merge, 2), "visit_once": vo.plan_dict(p), "after_usd": round(p.reserve, 2)}
            why = vo._refuses(sr, p)  # type: ignore[arg-type]
            out["units"][u] = row
            if why is not None:
                out["refused"] = f"unit {u}: visit_once would not start: {why}"
                return out
            if why := _short(row["visit_once"]):
                out["refused"] = f"unit {u}: {why}"
                return out
            total += merge + row["visit_once"]["projected_compose_usd"] + p.reserve
    out["total_usd"], out["limit_usd"] = round(total, 2), round(limit, 2)
    if total > limit:
        out["refused"] = f"the projected total {total:.2f} USD is over the limit of {limit:.2f} USD"
    return out


def _short(plan: dict[str, Any]) -> str | None:
    """A redo must compose every eligible visit (``stages/visit_once_redo``):
    a plan that cannot reach them all, or composes none, would only hold."""
    eligible, selected = int(plan.get("eligible") or 0), int(plan.get("selected") or 0)
    if selected < eligible:
        return f"only {selected} of {eligible} eligible visit(s) fit the limit; the redo would hold at visit_once"
    if selected == 0:
        return "no visit to write once (none eligible): the redo would change nothing"
    return None


def check(projection: dict[str, Any]) -> None:
    """Raises Refused when the projection refuses the redo; nothing is staged."""
    why = projection.get("refused")
    if why:
        raise Refused(f"redo_refused:projection: {why}; nothing was staged or queued")


__all__ = ["RUN_FILES", "SLUG_LINKS", "check", "project"]
