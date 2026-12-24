"""Which requests need somebody at SMD, for the hourly triage (bin/lib/work_health_control.py).

The record is root's alone, and the triage reads the seat as the agent. So the loop writes, at the end of each round,
what is waiting now: ids, states, codes and times, and nobody's words. It is written whole each time, so a request
that moved on is gone from it, and one that stops being written says the loop has stopped.
"""

from __future__ import annotations

import json
import time
from pathlib import Path
from typing import Any

from control.coordinator import read
from control.live import switch

NAME = "control-waiting.json"


def write(store: Path, now: float, folder: Path | None = None) -> None:
    at = (folder or switch.folder()) / NAME
    part = at.with_name(f".{NAME}.tmp")
    part.write_text(json.dumps({"at": now, "requests": read.raised(store)}), encoding="utf-8")
    part.chmod(0o644)
    part.replace(at)


def told(now: float | None = None, folder: Path | None = None) -> dict[str, Any] | None:
    """What was written last and how long ago, or None on a seat whose loop never wrote."""
    at = (folder or switch.folder()) / NAME
    if not at.is_file():
        return None
    said = json.loads(at.read_text(encoding="utf-8"))
    return {"age_s": max(0.0, (time.time() if now is None else now) - said["at"]), "requests": said["requests"]}


__all__ = ["NAME", "told", "write"]
