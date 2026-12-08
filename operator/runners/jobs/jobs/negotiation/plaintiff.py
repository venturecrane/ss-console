"""Whose an event is on a matter with more than one plaintiff: the name a read gives, matched by code to
exactly one plaintiff's Negotiation Details tab. Pure: no I/O.

WHY (2026-12-08). The seat writes only the first plaintiff's tab (``enter_outcomes``). Before this, an event
no read placed on another plaintiff was entered on that first tab, so an offer to the second plaintiff of a
joint matter could land on the first plaintiff's row. Now, on such a matter, an event is entered only when a
read names its plaintiff and that name matches exactly one tab, the first one; anything else is surfaced,
never entered. A name matches a tab when one's words (honorifics left out) all appear in the other's, so
"Ms. Garcia" or "Maria Garcia" matches the tab of Maria Garcia, and a surname two plaintiffs share matches
both, which is not exactly one.
"""

from __future__ import annotations

import re
from typing import Any

HONORIFICS = frozenset({"mr", "mrs", "ms", "miss", "mx", "dr", "jr", "sr"})


def words(name: str) -> frozenset[str]:
    """A name's words, lower case, honorifics and initials left out."""
    found = re.findall(r"[a-z0-9]+", (name or "").lower())
    return frozenset(w for w in found if w not in HONORIFICS and len(w) > 1)


def tab_of(name: Any, tabs: list[dict[str, Any]]) -> dict[str, Any] | None:
    """The one tab whose plaintiff ``name`` names, or None (no name, a tab with no name, none or several)."""
    said = words(name) if isinstance(name, str) else frozenset()
    if not said:
        return None
    hits = []
    for tab in tabs:
        have = words(str(tab.get("name") or ""))
        if have and (said <= have or have <= said):
            hits.append(tab)
    return hits[0] if len(hits) == 1 else None


__all__ = ["HONORIFICS", "tab_of", "words"]
