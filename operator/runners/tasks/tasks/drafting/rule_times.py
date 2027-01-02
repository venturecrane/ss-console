"""The time an installed layout rule was said, or a library file accepted, as the
order of precedence compares them (``layout_precedence``)."""

from __future__ import annotations

from datetime import datetime, timezone


def when(at: str) -> datetime | None:
    """``at`` as an aware UTC time, or None when it is not ISO 8601."""
    text = str(at or "").strip()
    if not text:
        return None
    try:
        got = datetime.fromisoformat(text.replace("Z", "+00:00"))
    except ValueError:
        return None
    return got if got.tzinfo else got.replace(tzinfo=timezone.utc)


__all__ = ["when"]
