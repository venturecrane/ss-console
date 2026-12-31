"""What a lead's run really spent when it left no result (killed, or the machine stopped under it): its session
transcript's usage since the run began, the lead's own messages and its workers', priced by the console's one
table (runners/tasks budget.Pricing over adapter/cost_telemetry/anthropic_pricing.json). bin/ops-supervisor asks it.

    python -m document_deliverables.support.lead_spend run <session id> --since <ISO UTC> [--projects ~/.claude/projects]
    python -m document_deliverables.support.lead_spend rows <row home>...
    python -m document_deliverables.support.lead_spend conversation <lead dir> <row home>...

``run`` prints dollars, or ``unknown`` when no transcript is found or a model has no price (bin/ops-supervisor then
counts what the run was given). ``rows`` prints what the rows' own paid reads spent (``row_tools prepare`` and
``read``, each row's ``worker-runs/``; a read reserved and never settled counted whole), so the stop covers them.
``conversation`` prints all a conversation has spent, as bin/ops-supervisor's runaway stop and a lead's side runs
(prepare_reads ``side_ceiling``) both count it.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import sys
from collections.abc import Iterable
from pathlib import Path

PRICING = Path(__file__).resolve().parents[2] / "adapter" / "cost_telemetry" / "anthropic_pricing.json"


def spent(projects: Path, sid: str, since: str, pricing_path: Path = PRICING) -> float | None:
    from tasks.budget import BudgetError, Pricing
    from tasks.ledger import session_rows

    if (rows := session_rows(projects, sid, since)) is None:
        return None
    pricing = Pricing.load(pricing_path)
    try:
        return sum(pricing.price_row(r) for r in rows)
    except BudgetError:
        return None


def by_model(ledgers: Iterable[Path]) -> dict[str, float]:
    """What the calls in these usage ledgers cost, by model; {} when one has no price, or the ledgers or the
    prices cannot be read: whoever settles a run by this still settles it."""
    from tasks.budget import BudgetError, Pricing

    out: dict[str, float] = {}
    try:
        pricing = Pricing.load(PRICING)
        for path in ledgers:
            for row in map(json.loads, path.read_text(encoding="utf-8").splitlines()):
                out[row["model"]] = out.get(row["model"], 0.0) + pricing.price_row(row)
    except (BudgetError, OSError, ValueError, KeyError, TypeError):
        return {}
    return out


def projects_dir() -> Path:
    return Path(os.environ.get("CLAUDE_CONFIG_DIR") or Path.home() / ".claude") / "projects"


def conversation(lead: Path, homes: list[Path], projects: Path | None = None) -> float:
    """What a conversation's runs since its last delivery cost (``runs/base`` names the last run before it): its
    lead's session transcript since the first of them, one read (a resumed run's JSON total_cost_usd is the whole
    session's, so it is never added up), else all they were given; and its open rows' own paid runs (``rows``)."""
    from document_deliverables.support.prepare_reads import row_spent

    base = int(re.sub(r"\D", "", _text(lead / "base")) or 0)
    runs = {int(g.stem): g for g in (lead / "runs").glob("*.given") if g.stem.isdigit() and int(g.stem) > base}
    total = sum(float(re.sub(r"[^0-9.]", "", _text(g)) or 0) for g in runs.values())
    if runs:
        read = spent(projects or projects_dir(), _text(lead / "sid"), _text(lead / "runs" / f"{min(runs)}.since"))
        total = total if read is None else read
    return total + sum(row_spent(h) for h in homes)


def _text(path: Path) -> str:
    try:
        return path.read_text(encoding="utf-8", errors="replace").strip()
    except OSError:
        return ""


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="python -m document_deliverables.support.lead_spend")
    sub = ap.add_subparsers(dest="cmd", required=True)
    run = sub.add_parser("run")
    run.add_argument("sid")
    run.add_argument("--since", required=True)
    run.add_argument("--projects", default=str(projects_dir()))
    sub.add_parser("rows").add_argument("homes", nargs="*")
    conv = sub.add_parser("conversation")
    conv.add_argument("lead")
    conv.add_argument("homes", nargs="*")
    a = ap.parse_args(argv)
    if a.cmd == "conversation":
        print(f"{conversation(Path(a.lead), [Path(h) for h in a.homes]):.4f}")
        return 0
    if a.cmd == "rows":
        from document_deliverables.support.prepare_reads import row_spent

        print(f"{sum(row_spent(Path(h)) for h in a.homes):.4f}")
        return 0
    got = spent(Path(a.projects), a.sid, a.since)
    print("unknown" if got is None else f"{got:.4f}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
