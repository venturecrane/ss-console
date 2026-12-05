"""A redo's projection before it starts: what it will spend, against its cap. $0.

WHY (docs/plans/chron-visit-once/plan.md, "Redo (#4315)"; from 2026-12-03 the
visit-first form, plan chron-visit-first; the A&P redo runs under a hard
cap). A redo cuts every visit out of the delivered job's pages
(``visit_cut``), writes each one once (``map``), checks it (``visit_check``)
and runs every stage after it again. ``redo_form`` prints this beside the
request on ``--dry-run``, and refuses to stage or submit a redo whose
projected total is over the limit it would run under (``--cap``, the firm's
per-job cap or what the month's budget leaves, whichever is least), or whose
pages cut to no visit.

Per unit, from the delivered job's saved work and nothing else:

* ``visits``: the cut, in memory, writing nothing (``visits.__main__``'s
  measure): visits, packets, residual windows, set-aside pages;
* ``label_usd``: ``visit_cut``'s labelling of every record page no saved
  answer labels (``visits.label_price``; ``labelling`` says it in words);
* ``map_usd``: every packet priced as the writer is projected to cost
  (``visit_price.packets_usd``);
* ``check_usd``: ``visit_check``'s repair requests (``visit_price.CHECK_SHARE``
  of the writer);
* ``after_usd``: the delivered job's own spend on every stage from the merge
  on (the redo pays each again; its reused answers are not counted off).
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from ..hand_delivery import Refused

#: Ledger stage names of the paid calls before the merge, which a redo seeds
#: or pays again as ``map`` (projected here): vision, billing, the writer
#: ("compose") and its repair.
LEDGER_BEFORE = frozenset({"vision", "billing", "billing_extract", "compose", "map", "repair", "repair_truncated"})


def money(cfg: Any, cap: float, month_cents_used: int) -> tuple[float, Any] | None:
    """(the limit the job runs under, the rate card), or None when no rate
    card can be read: the least of ``--cap``, the firm's per-job cap and what
    the month's budget leaves (``limits.check_before_paid``)."""
    from .. import budget, paid

    try:
        pricing = paid.load_pricing()
    except (OSError, ValueError, KeyError, budget.BudgetError):
        return None
    limit = min(float(cap), float(cfg.per_job_cap_usd))
    return min(limit, float(cfg.monthly_budget_usd) - int(month_cents_used) / 100.0), pricing


def _after_usd(saved: Path, unit: str, pricing: Any) -> float:
    from ..stages.base import read_jsonl

    rows = read_jsonl(saved / "runs" / unit / "usage-ledger.jsonl")
    return float(sum(pricing.price_row(r) for r in rows if str(r.get("stage") or "") not in LEDGER_BEFORE))


def _read(saved: Path) -> Any:
    """A unit file's page text where the redo will read it: a path into a
    job's data folder in the saved work as the seed points it
    (``redo_seed.local``), and a missing one raises, so the projection refuses
    (``project``); any other path as written, else the same name under the
    saved ``text/`` (a copy moved from where it was written)."""
    from .redo_seed import foreign, local

    def read(f: dict[str, Any]) -> str:
        raw = str(f.get("text_path") or "")
        p = local(saved, raw)
        if not p.is_file() and foreign(raw, Path(saved).name) is None:
            p = saved / "text" / p.name
        return p.read_text(encoding="utf-8", errors="replace")

    return read


def _cut(saved: Path, unit: str, cfg: Any, pricing: Any) -> tuple[dict[str, Any], list[int], Any] | str:
    """(the cut's counts, each packet's characters, the labelling it pays
    for), or why there is none. The cut reads the saved labeller answers
    (``label_price.Pending``), as the redo's ``visit_cut`` reuses them."""
    from .. import llm
    from ..stages.base import read_json
    from .visits import index as IX, label_price as LP
    from .visits.cut import PartitionError, cut
    from .visits.packets import build
    from .visits.record import counts

    files = [f for f in read_json(saved / "units" / f"{unit}.json", []) if f.get("compose", True)]
    if not files:
        return "no composed files saved to cut"
    lab = LP.Pending(saved / "runs" / unit, llm.model_for(cfg, IX.TIER))
    try:
        c = cut(files, cfg, _read(saved), labels=lab)
    except PartitionError as exc:
        return f"visit_cut would refuse: the partition invariant failed ({exc})"
    except OSError as exc:
        return f"visit_cut would fail: a page text file the saved work names is not there ({exc.filename})"
    packets = build(c, int(cfg.get("levers", "compose_max_tokens", 128000)))
    due = LP.Due(lab.due_pages, lab.due_requests, LP.usd(lab.due_requests, lab.due_pages, lab.due_chars, cfg, pricing))
    return counts(c, packets), [len(p.text) for p in packets], due


def project(saved: Path, units: list[str], cfg: Any, cap: float, old: str, month_cents_used: int) -> dict[str, Any]:
    """``{"units": {unit: {...}}, "total_usd", "cap_usd", "limit_usd",
    "refused"}``. A unit's spend counts against the next one's, as the job's
    one cap does. ``old`` names the delivered job (kept for the printout's
    callers; nothing here reads it)."""
    from . import visit_price

    out: dict[str, Any] = {"units": {}, "total_usd": None, "cap_usd": float(cap), "limit_usd": None, "refused": None}
    got = money(cfg, cap, month_cents_used)
    if got is None:
        out["refused"] = "no rate card on this host: the redo cannot be priced"
        return out
    limit, pricing = got
    total = 0.0
    from .visits.label_price import Due

    labelling = Due(0, 0, 0.0)
    for u in units:
        cut = _cut(Path(saved), u, cfg, pricing)
        if isinstance(cut, str):
            out["refused"] = f"unit {u}: {cut}"
            return out
        n, chars, due = cut
        if not n["visits"]:
            out["refused"] = f"unit {u}: no visit to write once (the pages cut to none): the redo would change nothing"
            return out
        writer = visit_price.packets_usd(chars, cfg, pricing)
        row = {
            "visits": n,
            "label_usd": round(due.usd, 2),
            "labelling": due.line(),
            "map_usd": round(writer, 2),
            "check_usd": round(visit_price.CHECK_SHARE * writer, 2),
            "after_usd": round(_after_usd(Path(saved), u, pricing), 2),
        }
        out["units"][u] = row
        total += due.usd + writer * (1 + visit_price.CHECK_SHARE) + row["after_usd"]
        labelling = Due(labelling.pages + due.pages, labelling.requests + due.requests, labelling.usd + due.usd)
    out["total_usd"], out["limit_usd"] = round(total, 2), round(limit, 2)
    out["labelling"] = labelling.line()
    if labelling.pages:  # the cut ran without the labels the run will pay for: it finds fewer visits
        out["floor"] = (f"{labelling.pages} record pages have no saved label, so this cut finds fewer visits than "
                        "the run will: map_usd, check_usd and total_usd are a floor, not an estimate")  # fmt: skip
    if total > limit:
        out["refused"] = f"the projected total {total:.2f} USD is over the limit of {limit:.2f} USD"
    return out


def check(projection: dict[str, Any]) -> None:
    """Raises Refused when the projection refuses the redo; nothing is staged."""
    why = projection.get("refused")
    if why:
        raise Refused(f"redo_refused:projection: {why}; nothing was staged or queued")


__all__ = ["LEDGER_BEFORE", "check", "money", "project"]
