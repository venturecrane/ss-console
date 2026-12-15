"""What one Claude Code session has spent so far, from its own usage records, in dollars.

Read by bin/ops-supervise to stop a code-started workspace session at its row's cap. The records are the
session's transcript (``<config>/projects/<project>/<session id>.jsonl``) and its sub-agents' transcripts
(``<config>/projects/<project>/<session id>/**/*.jsonl``): every assistant message carries the API's
``usage``. One message is written as several lines (one per content block), each with the same id, so each id
is counted once, at its largest output count. Dollars come from the jobs runner's own pricing
(``jobs.budget.Pricing`` over ``adapter/cost_telemetry/anthropic_pricing.json``), never from a table here; a
model the table does not price is refused, so the cap can never be read as zero.

    python session_cost.py --session <id> [--config-dir <dir>] [--pricing <file>]

prints ``COST <dollars> messages=<n>`` (exit 0), or ``COST_UNKNOWN <why>`` (exit 3). Never a word of the
transcript itself. Run with PYTHONPATH holding operator/runners/jobs.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import sys
from pathlib import Path
from typing import Any

PRICING = Path(__file__).resolve().parents[2] / "adapter" / "cost_telemetry" / "anthropic_pricing.json"
SESSION_ID = re.compile(r"^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$")


def transcripts(config: Path, session: str) -> list[Path]:
    """The session's own transcript and every transcript under its folder (its sub-agents)."""
    root = config / "projects"
    found = sorted(root.glob(f"*/{session}.jsonl"))
    for folder in sorted(root.glob(f"*/{session}")):
        if folder.is_dir():
            found += sorted(folder.rglob("*.jsonl"))
    return found


def _row(message: dict[str, Any]) -> dict[str, Any] | None:
    usage = message.get("usage")
    if not isinstance(usage, dict):
        return None
    row = {
        "model": str(message.get("model") or ""),
        "in": int(usage.get("input_tokens") or 0),
        "out": int(usage.get("output_tokens") or 0),
        "cache_read": int(usage.get("cache_read_input_tokens") or 0),
        "cache_write": int(usage.get("cache_creation_input_tokens") or 0),
    }
    created = usage.get("cache_creation")
    if isinstance(created, dict) and int(created.get("ephemeral_1h_input_tokens") or 0):
        row["cache_write_1h"] = int(created["ephemeral_1h_input_tokens"])
    return row


def usage_rows(paths: list[Path]) -> list[dict[str, Any]]:
    """One priced row per assistant message id, its largest output count kept."""
    by_id: dict[str, dict[str, Any]] = {}
    for path in paths:
        try:
            lines = path.read_text(encoding="utf-8", errors="replace").splitlines()
        except OSError:
            continue
        for n, line in enumerate(lines):
            try:
                entry = json.loads(line)
            except ValueError:
                continue
            message = entry.get("message") if isinstance(entry, dict) else None
            if not isinstance(message, dict) or entry.get("type") != "assistant":
                continue
            row = _row(message)
            if row is None:
                continue
            key = str(message.get("id") or f"{path}:{n}")
            if key not in by_id or row["out"] >= by_id[key]["out"]:
                by_id[key] = row
    return [r for r in by_id.values() if r["in"] or r["out"] or r["cache_read"] or r["cache_write"]]


def spent(config: Path, session: str, pricing: Path = PRICING) -> tuple[float, int]:
    """(dollars, messages) for the session; raises ValueError when a row cannot be priced."""
    from jobs.budget import BudgetError, Pricing

    rows = usage_rows(transcripts(config, session))
    try:
        table = Pricing.load(pricing)
        return sum(table.price_row(r) for r in rows), len(rows)
    except (BudgetError, OSError, ValueError, KeyError) as exc:
        raise ValueError(str(exc).splitlines()[0][:160]) from exc


def main(argv: list[str]) -> int:
    ap = argparse.ArgumentParser(prog="session_cost.py")
    ap.add_argument("--session", required=True)
    ap.add_argument("--config-dir", default=os.environ.get("CLAUDE_CONFIG_DIR") or str(Path.home() / ".claude"))
    ap.add_argument("--pricing", default=str(PRICING))
    a = ap.parse_args(argv)
    if not SESSION_ID.match(a.session):
        print("COST_UNKNOWN not_a_session_id")
        return 3
    try:
        dollars, n = spent(Path(a.config_dir), a.session, Path(a.pricing))
    except ValueError as exc:
        print(f"COST_UNKNOWN {exc}")
        return 3
    print(f"COST {dollars:.4f} messages={n}")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
