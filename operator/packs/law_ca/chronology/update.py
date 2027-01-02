"""The order of a chronology's rows: a new one's by date, an update's new rows among the firm's own.

On an update each new row goes after the last row dated on or before it, and the
rows the document had keep their order.
"""

from __future__ import annotations

from typing import Any, TypeVar


#: A timeline row, as whatever the caller holds it by.
R = TypeVar("R")


def _sorted(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    return sorted(rows, key=lambda r: (r["date"] is None, r["date"] or ""))  # an undated entry last


def _placed(old: list[tuple[R, str | None]], new: list[tuple[R, str]]) -> list[tuple[R, bool]]:
    """The rows in their new order: each new row after the last row dated on or before it (a row is its
    bytes here, its cells in compose_check)."""
    items: list[tuple[R, str | None, bool]] = [(x, d, False) for x, d in old]
    for xml, when in sorted(new, key=lambda n: n[1]):
        at = 0
        for i, (_, d, _) in enumerate(items):
            if d is not None and d <= when:
                at = i + 1
        items.insert(at, (xml, when, True))
    return [(x, is_new) for x, _, is_new in items]
