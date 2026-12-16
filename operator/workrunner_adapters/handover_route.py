"""Which route a hand-over row takes, decided once per row and kept in its home.

Since 2026-12-15 every hand-over reason (workspace_broker/handover.py ``REASONS``) takes the four-step route:
prepared, the job runner's agent, code's check, the finish (handover_job ``to_monitor``). No person at SMD reviews
before the Operator files or replies, and every unfinished job goes to the workspace with no list of reasons.

A row already under way when that change shipped keeps the route it started on: a row whose home holds a file-mode
pin (handover_staged ``PIN``, written on its first claim) and whose reason is not ``request`` (the one reason that
took four steps before) ran the walled runner, its filings held for SMD's staged check, and finishes that way. A row
that names no matter never takes the walled route, which cannot run without one: it goes to the job runner's agent
with its request laid out, whatever its reason or pin. The route is written to the row's home on its first decision, so the route, code's check and the finish read the same
answer every time. Standard library only.
"""

from __future__ import annotations

from pathlib import Path

from workrunner_adapters.handover_staged import PIN
from workrunner_adapters.seat_home import write_whole

ROUTE = "route"
FOUR_STEP, WALLED = "four_step", "walled"
#: The one reason that took the four-step route before every reason did.
_BEFORE = "request"


def _decided(home: Path, reason: str, started: bool, matter: bool = True) -> str:
    path = home / ROUTE
    if path.is_file():
        return WALLED if path.read_text(encoding="utf-8").strip() == WALLED else FOUR_STEP
    return WALLED if started and matter and reason != _BEFORE else FOUR_STEP


def route(home: Path, reason: str, started: bool, matter: bool = True) -> str:
    """The row's route, written on the first decision. ``started``: the row's home held its file-mode pin before
    this claim wrote one (handover_job reads it first). ``matter``: the row names a matter."""
    got = _decided(home, reason, started, matter)
    if not (home / ROUTE).is_file():
        write_whole(home / ROUTE, got + "\n")
    return got


def four_step(home: Path, reason: str) -> bool:
    """Whether the row took the four-step route (its result checked by code before anything is filed). Reads only."""
    return _decided(home, reason, (home / PIN).exists()) == FOUR_STEP


__all__ = ["FOUR_STEP", "ROUTE", "WALLED", "four_step", "route"]
