"""What a lead's run really spent when it left no result (killed, or the machine stopped under it): its session
transcript's usage since the run began, the lead's own messages and its workers', priced by the console's one
table (runners/jobs budget.Pricing over adapter/cost_telemetry/anthropic_pricing.json). bin/ops-monitor asks it.

    python -m workrunner_adapters.lead_spend run <session id> --since <ISO UTC> [--projects ~/.claude/projects]
    python -m workrunner_adapters.lead_spend rows <row home>...

``run`` prints dollars, or ``unknown`` when no transcript is found or a model has no price (bin/ops-monitor then
counts what the run was given). ``rows`` prints what the rows' own paid reads spent (``row_tools prepare`` and
``read``, each row's ``worker-runs/``; a read reserved and never settled counted whole), so the stop covers them.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path
from typing import Any

PRICING = Path(__file__).resolve().parents[1] / "adapter" / "cost_telemetry" / "anthropic_pricing.json"


def _row(message: dict[str, Any]) -> dict[str, Any]:
    u = message.get("usage") or {}
    hour = (u.get("cache_creation") or {}).get("ephemeral_1h_input_tokens") if isinstance(u, dict) else 0
    row = {
        "model": str(message.get("model") or ""),
        "in": int(u.get("input_tokens") or 0),
        "out": int(u.get("output_tokens") or 0),
        "cache_read": int(u.get("cache_read_input_tokens") or 0),
        "cache_write": int(u.get("cache_creation_input_tokens") or 0),
    }
    if hour:
        row["cache_write_1h"] = int(hour)
    return row


def transcripts(projects: Path, sid: str) -> list[Path]:
    """The session's own transcript and its workers' (``<sid>/subagents/*.jsonl``), in any project folder."""
    own = sorted(projects.glob(f"*/{sid}.jsonl"))
    return own + sorted(projects.glob(f"*/{sid}/subagents/*.jsonl"))


def usage_rows(files: list[Path], since: str) -> list[dict[str, Any]]:
    """One row per API message at or after ``since``: a message streamed over several lines counts once."""
    seen: dict[str, dict[str, Any]] = {}
    for f in files:
        for line in f.read_text(encoding="utf-8", errors="replace").splitlines():
            try:
                rec = json.loads(line)
            except ValueError:
                continue
            msg = rec.get("message") if isinstance(rec, dict) else None
            # To the second: a transcript's "...:05.120Z" is a message of the run that began at "...:05Z".
            if not isinstance(msg, dict) or not msg.get("usage") or str(rec.get("timestamp") or "")[:19] < since[:19]:
                continue
            seen[str(msg.get("id") or f"{f.name}:{len(seen)}")] = _row(msg)
    return list(seen.values())


def spent(projects: Path, sid: str, since: str, pricing_path: Path = PRICING) -> float | None:
    files = transcripts(projects, sid)
    if not files:
        return None
    from jobs.budget import BudgetError, Pricing

    pricing = Pricing.load(pricing_path)
    try:
        return sum(pricing.price_row(r) for r in usage_rows(files, since) if r["model"] != "<synthetic>")
    except BudgetError:
        return None


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="python -m workrunner_adapters.lead_spend")
    sub = ap.add_subparsers(dest="cmd", required=True)
    run = sub.add_parser("run")
    run.add_argument("sid")
    run.add_argument("--since", required=True)
    home = Path(os.environ.get("CLAUDE_CONFIG_DIR") or Path.home() / ".claude")
    run.add_argument("--projects", default=str(home / "projects"))
    sub.add_parser("rows").add_argument("homes", nargs="*")
    a = ap.parse_args(argv)
    if a.cmd == "rows":
        from workrunner_adapters.prepare_reads import row_spent

        print(f"{sum(row_spent(Path(h)) for h in a.homes):.4f}")
        return 0
    got = spent(Path(a.projects), a.sid, a.since)
    print("unknown" if got is None else f"{got:.4f}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
