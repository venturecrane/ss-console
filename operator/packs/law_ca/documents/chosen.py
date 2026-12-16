"""What the client workspace chose for a job before it ran: whose examples, base and rules, and each file's tier.

The workspace route lays out only the files the job's attorney takes (workrunner_adapters/library_choice.py:
the one named as the signer, else the attorney who sent the request, else the matter's; for each kind of set, that attorney's own
examples, else the firm's) and writes this record beside the examples. The job names the attorney in its
briefs and keeps the record in its draft step's result. A job with no record (a rehearsal, a job laid out
before the choice) reads every example as before, and its briefs are as before.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

#: Beside the examples a job reads.
CHOICE = "choice.json"
_SOURCE = {"matter": "the matter's responsible attorney", "request": "named in the request",
           "sender": "who sent the request"}  # fmt: skip


def read(folder: Path | None) -> dict[str, Any]:
    """The record, or {} where there is none."""
    try:
        raw = json.loads((folder / CHOICE).read_text(encoding="utf-8")) if folder is not None else {}
    except (OSError, ValueError):
        return {}
    return raw if isinstance(raw, dict) else {}


def attorney_words(record: dict[str, Any]) -> str | None:
    """The attorney as a brief names them ("Lee Park, the matter's responsible attorney"), or None."""
    raw = record.get("attorney")
    who: dict[str, Any] = raw if isinstance(raw, dict) else {}
    name = str(who.get("name") or "").strip()
    return f"{name}, {_SOURCE.get(str(who.get('source')), 'the attorney')}" if name else None


__all__ = ["CHOICE", "attorney_words", "read"]
