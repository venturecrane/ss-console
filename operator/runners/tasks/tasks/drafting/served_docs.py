"""The other side's parties, read from the matter record's caption."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any


def load(path: Path, default: Any) -> Any:
    try:
        return json.loads(path.read_text(encoding="utf-8")) if path.is_file() else default
    except ValueError:
        return default


def other_side(data: Path) -> list[str]:
    """The other side's parties in the task's caption record, when one is on disk
    (a form set's asking party when its form fields carry no text)."""
    cap = load(Path(data) / "caption.json", {})
    rows = cap.get("parties") if isinstance(cap, dict) else None
    return [str(r["name"]) for r in rows or [] if isinstance(r, dict) and r.get("side") != "client" and r.get("name")]
