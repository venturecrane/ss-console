"""One usage ledger for every paid call, and no price table of its own.

Every paid call writes one row here (the frozen tree learned this the
expensive way: per-stage ledgers once captured 42% of real spend, because two
stages wrote no usage at all). Rows are the shape `budget.py` reads live for
the cap, and they now carry two fields the delivered ledgers lacked: `pages`,
the number of page images in the call, so a per-page unit cost is a sum and
not an after-the-fact join against `extracted.jsonl`; and `custom_id`, so a
batch row can be tied back to the item it paid for.

Dollars come from `budget.Pricing` (the console's `anthropic_pricing.json`
with its multipliers), never from a table in this file: the stage that once
printed a figure at a rate card two generations stale is why.

Best-effort by design: a ledger failure must never kill a paid call.
"""

from __future__ import annotations

import json
import os
import re
import sys
import threading
import time
from dataclasses import dataclass
from pathlib import Path
from types import SimpleNamespace
from typing import Any

from .budget import BudgetError, Pricing

#: One row is one ``write``; concurrent callers (the audit's claim workers, the
#: litigation read workers) take turns, so a row is never interleaved with
#: another and ``budget.refresh`` never prices a spliced line.
_APPEND = threading.Lock()


def _written_1h(usage: Any) -> int:
    """The cache-write tokens held for an hour (billed at the 1-hour premium),
    from the API's ``cache_creation`` breakdown; 0 when it is absent."""
    cc = getattr(usage, "cache_creation", None)
    got = cc.get("ephemeral_1h_input_tokens") if isinstance(cc, dict) else getattr(cc, "ephemeral_1h_input_tokens", 0)
    return int(got or 0)


def usage_dict(usage: Any) -> dict[str, int]:
    out = {
        "in": int(getattr(usage, "input_tokens", 0) or 0),
        "out": int(getattr(usage, "output_tokens", 0) or 0),
        "cache_read": int(getattr(usage, "cache_read_input_tokens", 0) or 0),
        "cache_write": int(getattr(usage, "cache_creation_input_tokens", 0) or 0),
    }
    # The part of cache_write held for an hour, only when there is one: every
    # row a 5-minute cache wrote stays exactly as it was.
    hour = _written_1h(usage)
    if hour:
        out["cache_write_1h"] = hour
    return out


def count_pages(messages: list[dict[str, Any]] | None) -> int:
    """Image blocks in the request: the pages a transcription or verdict read."""
    n = 0
    for m in messages or []:
        c = m.get("content")
        if isinstance(c, list):
            n += sum(1 for b in c if isinstance(b, dict) and b.get("type") == "image")
    return n


@dataclass
class Ledger:
    path: Path

    def record(
        self,
        stage: str,
        model: str,
        usage: Any,
        *,
        effort: str | None,
        cache: bool,
        batch: bool,
        pages: int = 0,
        custom_id: str | None = None,
        error: str | None = None,
    ) -> None:
        try:
            rec: dict[str, Any] = {
                "ts": time.strftime("%Y-%m-%dT%H:%M:%S"),
                "stage": stage,
                "model": model,
                **usage_dict(usage),
                "effort": effort,
                "cache": cache,
                "batch": batch,
                "pages": pages,
            }
            if custom_id is not None:
                rec["custom_id"] = custom_id
            if error is not None:
                rec["error"] = error
            line = json.dumps(rec) + "\n"
            with _APPEND:
                self.path.parent.mkdir(parents=True, exist_ok=True)
                with self.path.open("a", encoding="utf-8") as fh:
                    fh.write(line)
        except Exception as exc:  # noqa: BLE001 - never kill a paid call over its receipt
            # The receipt is how spend is reconciled against the budget; a
            # lost one is an undercount, so it is never lost silently.
            sys.stderr.write(f"jobs: usage receipt not written to {self.path} ({type(exc).__name__}: {exc})\n")


#: The ``error`` of a row for a request that was never sent, or was refused by
#: the API for its size before any work (``request_size.UNSENT``): zero usage,
#: on file so the attempt is visible, and never a paid call in a count.
UNSENT = "request_too_large"


def unsent(row: dict[str, Any]) -> bool:
    """True for a zero-usage row of a request the doorway stopped for its size."""
    return row.get("error") == UNSENT


def read_rows(path: Path) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    if not path.is_file():
        return rows
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line:
            continue
        try:
            rows.append(json.loads(line))
        except json.JSONDecodeError:
            continue
    return rows


#: Why the API stopped a message that ends a turn. One that calls a tool stops for ``tool_use``; one cut off says nothing.
TURN_ENDS = ("end_turn", "stop_sequence", "max_tokens")


def projects_dir() -> Path:
    """Where Claude Code keeps its sessions' transcripts on this machine."""
    return Path(os.environ.get("CLAUDE_CONFIG_DIR") or Path.home() / ".claude") / "projects"


def session_rows(projects: Path, session: str, since: str = "") -> list[dict[str, Any]] | None:
    """An agent session's paid messages at or after ``since``, each a row ``budget.Pricing`` prices, by its own
    transcript and those of the agents it started, in any project folder. None when there is no transcript."""
    found = [*sorted(projects.glob(f"*/{session}.jsonl")), *sorted(projects.glob(f"*/{session}/subagents/*.jsonl"))]
    used: dict[str, dict[str, Any]] = {}  # a message comes over several lines, its last one whole
    for path in found:
        for n, line in enumerate(path.read_text(encoding="utf-8", errors="replace").splitlines()):
            try:
                rec = json.loads(line)
                message = rec["message"]
                usage, model = message["usage"], str(message.get("model") or "")
            except (ValueError, KeyError, TypeError):
                continue
            # To the second: a transcript's "...:05.120Z" is a message of the run that began at "...:05Z".
            if usage and model != "<synthetic>" and str(rec.get("timestamp") or "")[:19] >= since[:19]:
                row = {"model": model, **usage_dict(SimpleNamespace(**usage))}
                used[str(message.get("id") or f"{path}:{n}")] = row
    return list(used.values()) if found else None


def session_usd(prices: Path, session: str, since: str = "", projects: Path | None = None) -> dict[str, float] | None:
    """What a session cost by model, by :func:`session_rows`. None when there is no transcript, or it used a model
    without a price: that is never nothing."""
    out: dict[str, float] = {}
    try:
        price, rows = Pricing.load(prices).price_row, session_rows(projects or projects_dir(), session, since)
        for row in rows or []:
            out[row["model"]] = out.get(row["model"], 0.0) + price(row)
    except (BudgetError, KeyError, ValueError, TypeError, AttributeError):
        return None
    return None if rows is None else out


def session_said(
    session: str, since: str, last: str, whole: re.Pattern[str], projects: Path | None = None
) -> list[str]:
    """Each message an agent session ended a turn with at or after ``since``, in order, up to ``last``, the one its
    result gives, by its own transcript. None that calls a tool, which is what it says between two looks, unless
    ``whole`` finds in it words that are complete by themselves; none said again whole in a later one, since lines of
    them are counted; nothing of the agents it started or of Claude Code's own notices. Empty when there is no
    transcript, it cannot be read, or it does not hold ``last``."""
    said: list[str] = []
    for path in sorted((projects or projects_dir()).glob(f"*/{session}.jsonl")):
        try:
            lines = path.read_text(encoding="utf-8", errors="replace").split("\n")  # a text may hold U+2028 as it is
        except OSError:
            return []
        for line in lines:
            try:
                rec = json.loads(line)
                message = rec["message"]
                stop, blocks = message["stop_reason"], message["content"]
                text = "\n".join(b["text"] for b in blocks if b["type"] == "text")
            except (ValueError, KeyError, TypeError):
                continue
            own = (
                rec.get("type") == "assistant" and not rec.get("isSidechain") and message.get("model") != "<synthetic>"
            )
            if own and text.strip() and str(rec.get("timestamp") or "")[:19] >= since[:19]:
                if stop in TURN_ENDS or (stop == "tool_use" and whole.search(text)):
                    said.append(text)
    while said and said[-1].strip() != last.strip():
        said.pop()
    return [text for n, text in enumerate(said, 1) if not any(text.strip() in later for later in said[n:])]


def report(path: Path, pricing: Pricing) -> str:
    """The per-stage table and JSON blob the frozen `ledger.py report` printed,
    priced by the shared table; an unknown model is counted, not zeroed."""
    rows = read_rows(path)
    by_stage: dict[str, dict[str, Any]] = {}
    unknown = 0
    for row in rows:
        if unsent(row):  # never sent: no call, no tokens, no dollars
            continue
        s = by_stage.setdefault(
            str(row.get("stage") or "?"),
            {
                "models": set(),
                "calls": 0,
                "in": 0,
                "out": 0,
                "cache_read": 0,
                "cache_write": 0,
                "batch": 0,
                "pages": 0,
                "dollars": 0.0,
            },
        )
        s["models"].add(str(row.get("model") or "?"))
        s["calls"] += 1
        for k in ("in", "out", "cache_read", "cache_write", "pages"):
            s[k] += int(row.get(k) or 0)
        s["batch"] += 1 if row.get("batch") else 0
        try:
            s["dollars"] += pricing.price_row(row)
        except BudgetError:
            unknown += 1
    hdr = (
        f"{'stage':12s} {'calls':>6s} {'in':>12s} {'out':>10s} {'cache_rd':>10s} {'cache_wr':>10s} "
        f"{'batch':>6s} {'pages':>6s} {'dollars':>9s}"
    )
    lines = [f"ledger: {path}", hdr]
    tot = {"calls": 0, "in": 0, "out": 0, "cache_read": 0, "cache_write": 0, "batch": 0, "pages": 0, "dollars": 0.0}
    tokens_by_stage: dict[str, Any] = {}
    dollars_by_stage: dict[str, float] = {}
    for stage in sorted(by_stage):
        s = by_stage[stage]
        lines.append(
            f"{stage:12s} {s['calls']:6d} {s['in']:12,d} {s['out']:10,d} {s['cache_read']:10,d} "
            f"{s['cache_write']:10,d} {s['batch']:6d} {s['pages']:6d} {s['dollars']:9.2f}"
        )
        for k in tot:
            tot[k] += s[k]
        tokens_by_stage[stage] = {
            "model": ",".join(sorted(s["models"])),
            "calls": s["calls"],
            "in": s["in"],
            "out": s["out"],
            "cache_read": s["cache_read"],
            "cache_write": s["cache_write"],
            "pages": s["pages"],
        }
        dollars_by_stage[stage] = round(s["dollars"], 4)
    lines.append(
        f"{'TOTAL':12s} {tot['calls']:6d} {tot['in']:12,d} {tot['out']:10,d} {tot['cache_read']:10,d} "
        f"{tot['cache_write']:10,d} {tot['batch']:6d} {tot['pages']:6d} {tot['dollars']:9.2f}"
    )
    lines.append(f"unknown-model rows (unpriced): {unknown}")
    blob = {
        "rate_card": pricing.source,
        "tokens_by_stage": tokens_by_stage,
        "dollars_by_stage": dollars_by_stage,
        "dollars_total": round(tot["dollars"], 4),
    }
    lines.append(json.dumps(blob, sort_keys=True))
    return "\n".join(lines)
