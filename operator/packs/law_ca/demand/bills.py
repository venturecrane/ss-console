"""A demand's admitted bills: the amounts, code's total of them, and the amounts two reads disagreed on.

A bill row is ``{"agreed", "amount", "said"}``: an amount is admitted only where both reads agreed, the total is
code's own sum of those, and a disputed amount may never reach a letter (demand/checks.py).
"""

from __future__ import annotations

import re
from typing import Any

_AMOUNT = re.compile(r"^\$?\s*(\d{1,3}(?:,\d{3})+|\d+)(?:\.(\d{1,2}))?$")


def cents(raw: Any) -> int | None:
    """An amount in cents: "$1,234.56", "1234.5", or a number of dollars; None for anything else."""
    if isinstance(raw, bool):
        return None
    if isinstance(raw, (int, float)):
        return round(raw * 100) if raw >= 0 else None
    found = _AMOUNT.match(str(raw or "").strip())
    if not found:
        return None
    dollars = int(found.group(1).replace(",", ""))
    part = (found.group(2) or "").ljust(2, "0")
    return dollars * 100 + int(part or 0)


def money(amount: int) -> str:
    """``$1,234.56``: dollars with the cents always written, as a demand's table writes a charge."""
    dollars, rest = divmod(int(amount), 100)
    return f"${dollars:,}.{rest:02d}"


def admitted(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    return [r for r in rows if r["agreed"]]


def total(rows: list[dict[str, Any]]) -> int:
    """Code's total: the sum of the admitted amounts, nothing else."""
    return sum(int(r["amount"]) for r in admitted(rows))


def disputed_amounts(rows: list[dict[str, Any]]) -> set[int]:
    """Every amount a read gave for a charge that was not admitted at that amount."""
    out = set()
    for r in rows:
        for said in r.get("said") or []:
            value = cents(said)
            if value is not None:
                out.add(value)
    return out
