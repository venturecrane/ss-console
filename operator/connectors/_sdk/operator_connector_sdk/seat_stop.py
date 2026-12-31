"""Is the Operator paused on this seat? The one reader of the seat's stop file.

A client's Pause, and SMD's own cost or fault stop, both leave ``HARD_STOP`` in the file the gateway's breaker keeps
(``hermes-smd-overlay/shared/cost_breaker.py``). The gateway holds its own turns on it; everything outside the gateway
(the job lanes, the hand-over, a write to the client's system by a named writer) asks here. Standard library only, and
read-only: asking never makes the file.

No file is a seat nobody has paused (a fresh Machine). A file that is there and cannot be read is held like a pause,
with a word of its own, never taken for "not paused"."""

from __future__ import annotations

import os
import sqlite3
from pathlib import Path

ENV = "SMD_STICKY_STOP_DB_PATH"
DEFAULT_PATH = "/opt/data/smd/sticky_stop.db"

HARD_STOP = "HARD_STOP"
UNKNOWN = "unknown"
#: What :func:`held` answers: the two reasons nothing new may start.
PAUSED = "seat_paused"
UNREAD = "seat_stop_unread"

_ORDER = ("OK", "WARN", "SOFT_STOP", HARD_STOP)


def level(path: str | None = None) -> str | None:
    """The worst level any persona on the seat is at. None when there is no stop file; ``unknown`` when there is one
    and it cannot be read (never a made-up OK). With no ``path``, the seat's own, looked up each time."""
    db = path if path is not None else os.environ.get(ENV, "").strip() or DEFAULT_PATH
    try:
        os.stat(db)  # not os.path.exists: it answers False for a file in a folder this process may not search
    except (FileNotFoundError, NotADirectoryError):
        return None
    except (OSError, ValueError):
        return UNKNOWN
    try:
        conn = sqlite3.connect(f"{Path(db).absolute().as_uri()}?mode=ro", uri=True)
        try:
            levels = [str(row[0]) for row in conn.execute("SELECT level FROM sticky_stop_state").fetchall()]
        finally:
            conn.close()
    except Exception:  # noqa: BLE001 - whatever keeps a reader from the stop, it could not look
        return UNKNOWN
    return max(levels, key=lambda name: _ORDER.index(name) if name in _ORDER else 0, default="OK")


def held(path: str | None = None) -> str:
    """Why nothing new may start on this seat: ``seat_paused``, ``seat_stop_unread``, or "" when it may."""
    return {HARD_STOP: PAUSED, UNKNOWN: UNREAD}.get(level(path) or "", "")


__all__ = ["DEFAULT_PATH", "ENV", "HARD_STOP", "PAUSED", "UNKNOWN", "UNREAD", "held", "level"]
