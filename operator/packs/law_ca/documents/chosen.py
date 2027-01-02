"""What the client workspace chose for a job before it ran: whose examples, base and rules, and each file's tier.

The files a job's attorney takes are chosen by document_deliverables/library/by_hand/library_choice.py (the matter's responsible
attorney, or one the request names; for each kind of set, that attorney's own examples, else the firm's), which
writes this record beside the examples. A folder with no record has none: every example is read.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

#: Beside the examples a job reads.
CHOICE = "choice.json"


def read(folder: Path | None) -> dict[str, Any]:
    """The record, or {} where there is none."""
    try:
        raw = json.loads((folder / CHOICE).read_text(encoding="utf-8")) if folder is not None else {}
    except (OSError, ValueError):
        return {}
    return raw if isinstance(raw, dict) else {}


__all__ = ["CHOICE", "read"]
