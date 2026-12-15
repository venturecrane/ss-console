"""Which plaintiff's Negotiation Details tab an event goes on, on a matter with more than one plaintiff's tab.
Pure.

The reads say it: on such a matter each event a read names carries ``plaintiff``, the name the making message
gives (or null: for all of them together, or not said). Code matches a name to exactly one tab
(``plaintiff.tab_of``). Per making message of a document, two of the three reads must agree (the same
two-of-three as ``decide``'s; ``decide.Named`` carries no plaintiff, so the tab is chosen here, beside the
decide call, and each tab is decided on its own plan):

* two or more whose names match the same tab: that plaintiff's tab;
* two or more naming no plaintiff: the first plaintiff's tab, the row's note opening "Joint, all
  plaintiffs." (the approved shape, ``rows.py``) and the firm's email saying "for all plaintiffs";
* anything else (a name that matches no tab or several, a split): surfaced, never entered (``SPLIT``).

A read that names one message for two different plaintiffs votes for nothing. On a matter with one tab the
name is ignored.
"""

from __future__ import annotations

from collections import Counter
from dataclasses import dataclass
from typing import Any

from . import plaintiff as plaintiff_mod

SPLIT = (
    "on a matter with more than one plaintiff an event is entered only when two of the three reads name the "
    "same plaintiff's tab, or two say it is for all of them"
)
JOINT_NOTE = "Joint, all plaintiffs. "
VOTES = 2
#: A read's naming of no plaintiff, and of a name that matches no tab or several.
_JOINT, _NONE = "joint", "none"


@dataclass(frozen=True)
class Route:
    """Where one message's events go: ``pidx`` (a tab) and ``joint``, or nowhere (``pidx`` None)."""

    pidx: int | None
    joint: bool = False


def _whose(name: Any, tabs: list[dict[str, Any]]) -> Any:
    """A read's naming: the tab index it matches, ``_JOINT`` (no name), or ``_NONE`` (no one tab)."""
    if not isinstance(name, str) or not plaintiff_mod.words(name):
        return _JOINT
    tab = plaintiff_mod.tab_of(name, tabs)
    return int(tab.get("plaintiff_index") or 0) if tab is not None else _NONE


def routes(reads: list[list[dict[str, Any]]], tabs: list[dict[str, Any]]) -> dict[int, Route]:
    """``{message: Route}`` for every message the reads name in one document. ``tabs``: the matter's tabs, the
    first plaintiff's first."""
    messages = sorted({int(n["message"]) for r in reads for n in r if isinstance(n.get("message"), int)})
    first = int(tabs[0].get("plaintiff_index") or 0)
    out: dict[int, Route] = {}
    for m in messages:
        votes: Counter[Any] = Counter()
        for read in reads:
            said = {_whose(n.get("plaintiff"), tabs) for n in read if n.get("message") == m}
            if len(said) == 1:
                votes[next(iter(said))] += 1
        agreed = [v for v, c in votes.items() if c >= VOTES and v != _NONE]
        if len(agreed) != 1:
            out[m] = Route(None)
        elif agreed[0] == _JOINT:
            out[m] = Route(first, joint=True)
        else:
            out[m] = Route(int(agreed[0]))
    return out


def only(reads: list[list[dict[str, Any]]], keep: set[int]) -> list[list[dict[str, Any]]]:
    """The reads, each cut to the events on the messages ``keep`` names."""
    return [[n for n in read if n.get("message") in keep] for read in reads]


def joint_note(note: str, most: int) -> str:
    txt = note if note.startswith(JOINT_NOTE) else JOINT_NOTE + note
    return txt if len(txt) <= most else txt[: most - 4].rsplit(" ", 1)[0] + "..."


__all__ = ["JOINT_NOTE", "SPLIT", "Route", "joint_note", "only", "routes"]
