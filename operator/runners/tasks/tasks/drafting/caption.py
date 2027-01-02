"""Which side of a court paper's caption is the firm's client, by the matter record's party names."""

from __future__ import annotations

import difflib
from typing import Any

from . import caption_rules as rules


def _parties(record: dict[str, Any]) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """(client-side, other-side) parties as ``{name, contact_id}``. A record
    without ``parties`` (a seat's own reader) gives plaintiffs as the client
    side and defendants as the other, with no contact to write to."""
    if isinstance(record.get("parties"), list):
        rows = [p for p in record["parties"] if isinstance(p, dict) and p.get("name")]
        return [p for p in rows if p.get("side") == "client"], [p for p in rows if p.get("side") == "other"]
    return (
        [{"name": n} for n in record.get("plaintiffs") or [] if n],
        [{"name": n} for n in record.get("defendants") or [] if n],
    )


def _ratio(a: str, b: str) -> float:
    return difflib.SequenceMatcher(None, " ".join(rules.tokens(a)), " ".join(rules.tokens(b))).ratio()


def _score(caption: list[dict[str, Any]], record: list[dict[str, Any]]) -> float:
    return sum(max((_ratio(c["value"], p["name"]) for p in record), default=0.0) for c in caption)


def client_side(caption: dict[str, Any], record: dict[str, Any]) -> str:
    """Which caption side ("plaintiffs" or "defendants") is the firm's client:
    the one whose names best match the record's client roles."""
    ours, theirs = _parties(record)
    pl, df = caption.get("plaintiffs") or [], caption.get("defendants") or []
    straight = _score(pl, ours) + _score(df, theirs)
    crossed = _score(df, ours) + _score(pl, theirs)
    return "defendants" if crossed > straight else "plaintiffs"
