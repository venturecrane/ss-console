"""The one rule for a command sent over ``fly ssh console`` under a local wait (the Machine stops it before the
caller gives up), for the tools under bin/: the task runner's ``seat_bound``, loaded from its file, since
the task runner is not on these tools' import path. Nothing of the rule is copied here."""

from __future__ import annotations

import importlib.util
from pathlib import Path

_SRC = Path(__file__).resolve().parents[2] / "document_deliverables" / "seat" / "wire" / "seat_bound.py"
_spec = importlib.util.spec_from_file_location("smd_seat_bound", _SRC)
if _spec is None or _spec.loader is None:  # pragma: no cover - the file ships in the same tree
    raise ImportError(f"the seat bound rule is missing ({_SRC})")
_rule = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(_rule)

timeout_words = _rule.timeout_words
bounded = _rule.bounded
raise_if_timed_out = _rule.raise_if_timed_out

__all__ = ["bounded", "raise_if_timed_out", "timeout_words"]
