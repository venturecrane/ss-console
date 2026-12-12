"""What the negotiation watch keeps of a held row, and the proof block of its delivered verdict.

The rows themselves are read and checked in the firm's workspace (``plan_by_workspace``,
``enter_by_workspace``); the seat enters them. A row the check held after a document's last try is
kept in the lane's state (``held.json``) so SMD sees it, never dropped (``remember``).
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

HELD_FILE = "held.json"


def remember(state: Path, items: list[dict[str, Any]]) -> None:
    """Keep the holds a document's last try left, in the lane's state, so a
    hold is never lost when its document's cursor moves on."""
    if not items:
        return
    p = state / HELD_FILE
    try:
        have = json.loads(p.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        have = []
    seen = {(h.get("file_id"), h.get("amount"), h.get("date")) for h in have}
    for h in items:
        if (h.get("file_id"), h.get("amount"), h.get("date")) not in seen:
            have.append(h)
    state.mkdir(parents=True, exist_ok=True)
    tmp = p.with_name(f".{p.name}.tmp")
    tmp.write_text(json.dumps(have, indent=1), encoding="utf-8")
    tmp.replace(p)


def proof(counts: dict[str, int]) -> dict[str, Any]:
    """The delivered verdict's proof block (``jobs.proof.gate``). ``rows``:
    rows written AND read back. A run that confirmed none delivered nothing to
    file (a run with no new offers is a legitimate delivery of nothing); a
    read-back that disagreed rides as an alert, so SMD is paged while the run's
    "not entered, please check" notices still go out. The check is the
    workspace's, so the seat's block says ``code_only``."""
    rows = int(counts.get("rows_read_back") or 0)
    alerts = []
    if counts.get("offers_held_final"):
        alerts.append("review_held")
    if counts.get("rows_readback_mismatch"):
        alerts.append("readback_mismatch")
    out: dict[str, Any] = {
        "readback": "confirmed",
        "rows": rows,
        "review": "code_only",
        "review_cents": 0,
        "review_model": "",
        "alerts": alerts,
    }
    if rows == 0:
        out["nothing_to_file"] = True
    return out


__all__ = ["HELD_FILE", "proof", "remember"]
