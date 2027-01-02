"""The one-machine rule, in SMD's hourly work triage.

A seat runs ONE machine. On 2026-11-16 a second machine came back
after a host failure, and the office seat sent its morning list twice
(destroyed, vfy_01M7JHGS6DWDENGD1V1T02Q5MY). More than one ``started`` machine
is an item, unless the newest started in the last ``MACHINE_GRACE`` (a deploy
or release tick replacing the machine runs two for a moment; Fly's machine list
carries no release marker, so the age is the only signal). Read through the
fleet's Fly client (``bin/lib/fleet/fly.py``), only when work-health runs with
``--machines`` on a host with a Fly credential (the smd-ops triage); elsewhere it
is a named gap, never an all-clear.

Pure except ``read_machines``.
"""

from __future__ import annotations

import shutil
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any, Optional

from bin.lib import seat_dirs
from bin.lib.work_health import Item, item, parse_ts

MACHINE_GRACE = timedelta(minutes=15)


def machine_items(seat: str, machines: list[dict[str, Any]], now: datetime) -> list[Item]:
    started = [m for m in machines if str(m.get("state") or "") == "started"]
    if len(started) <= 1:
        return []
    created = [parse_ts(m.get("created_at")) for m in started]
    stamps = [c for c in created if c is not None]
    newest = max(stamps) if stamps else now
    if now - newest < MACHINE_GRACE:
        return []
    return [
        item(
            seat,
            "machines",
            f"machines:{len(started)}",
            newest,
            f"{len(started)} machines are started for this seat; it must run one (two run every schedule twice: "
            "the 2026-11-16 double morning list).",
            "List them (fly machines list) and destroy the extra one, keeping the one the newest release deployed.",
        )
    ]


def read_machines(seat: str, repo: Path) -> tuple[Optional[list[dict[str, Any]]], str]:
    """(machines, "") or (None, why it could not be checked here). A seat stopped
    on purpose (seat.yaml ``paused:``) is not counted: zero machines is its choice."""
    if seat in seat_dirs.paused_slugs(repo / "operator" / "customers"):
        return None, "the seat is paused"
    if shutil.which("fly") is None:
        return None, "no fly CLI on this host"
    from bin.lib.fleet import ids
    from bin.lib.fleet.fly import Fly, FlyTokens
    from bin.lib.fleet.runner import CommandRunner, ToolingError

    try:
        return Fly(CommandRunner(), str(repo), FlyTokens.from_environ()).machines(ids.app_name(seat)), ""
    except ToolingError as exc:
        return None, f"{type(exc).__name__}: {str(exc)[:160]}"


__all__ = ["machine_items", "read_machines"]
