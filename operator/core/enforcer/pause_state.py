"""Is the Operator paused on this seat? The one reader of the seat's stop file.

A client's Pause, and SMD's own cost or fault stop, both leave ``HARD_STOP`` in the file ``core/enforcer/pause.py``
keeps. The gateway asks here through ``shared/cost_breaker.py``. Everything outside it (the kinds, a handed request, a
write to the client's system by a named writer, an approved letter) asks the connector SDK's ``seat_stop.py``, a
byte-for-byte copy of this file that ``bin/gen-skill-shared.py`` writes: their environments have no ``core``. Standard
library only, and read-only: asking never makes the file.

No file is a seat nobody has paused (a fresh Machine). A file that is there and cannot be read is held like a pause,
with a word of its own, never taken for "not paused"."""

from __future__ import annotations

import os
import sqlite3
from pathlib import Path
from typing import Any, Literal

ENV = "SMD_STICKY_STOP_DB_PATH"
DEFAULT_PATH = "/opt/data/smd/sticky_stop.db"

HARD_STOP = "HARD_STOP"
UNKNOWN = "unknown"
#: What :func:`held` answers: the two reasons nothing new may start.
PAUSED = "seat_paused"
UNREAD = "seat_stop_unread"

_ORDER = ("OK", "WARN", "SOFT_STOP", HARD_STOP)
_LEVEL = "SELECT level FROM sticky_stop_state"
_WHOLE = "SELECT level, reason, condition, updated_at FROM sticky_stop_state"


class Unread(Exception):
    """There is a stop file, or may be one, and it could not be read."""


def rows(path: str | None = None, *, whole: bool = False) -> list[tuple[Any, ...]] | None:
    """Each row on file: its level, or with ``whole`` its level, reason, condition and time. None when there is no
    stop file; :class:`Unread` when it cannot be read. With no ``path``, the seat's own, looked up each time."""
    db = path if path is not None else os.environ.get(ENV, "").strip() or DEFAULT_PATH
    try:
        os.stat(db)  # not os.path.exists: it answers False for a file in a folder this process may not search
    except (FileNotFoundError, NotADirectoryError):
        return None
    except (OSError, ValueError) as exc:
        raise Unread(f"{type(exc).__name__}: {exc}") from exc
    try:
        conn = sqlite3.connect(f"{Path(db).absolute().as_uri()}?mode=ro", uri=True)
        try:
            if not whole:
                return conn.execute(_LEVEL).fetchall()
            try:
                return conn.execute(_WHOLE).fetchall()
            except sqlite3.OperationalError:  # a file from before the cause was kept: the level is what matters
                return [(name, None, None, None) for (name,) in conn.execute(_LEVEL).fetchall()]
        finally:
            conn.close()
    except Exception as exc:
        raise Unread(f"{type(exc).__name__}: {exc}") from exc


def state(path: str | None = None) -> Literal["ok", "paused", "unread"]:
    """``paused`` when any row is stopped, ``unread`` when that could not be told (no reading of the file, or rows
    of which none holds a level anyone knows), else ``ok``, a seat with no stop file included."""
    try:
        levels = {row[0] for row in rows(path, whole=True) or ()}
    except Unread:
        return "unread"
    if HARD_STOP in levels:
        return "paused"
    return "ok" if not levels or levels.intersection(_ORDER) else "unread"


def level(path: str | None = None) -> str | None:
    """The worst level any row on the seat holds, as stored. None when there is no stop file; ``unknown`` when
    there is one and it cannot be read (never a made-up OK)."""
    try:
        found = rows(path)
    except Unread:
        return UNKNOWN
    if found is None:
        return None
    levels = [str(row[0]) for row in found]
    return max(levels, key=lambda name: _ORDER.index(name) if name in _ORDER else 0, default="OK")


def held(path: str | None = None) -> str:
    """Why nothing new may start on this seat: ``seat_paused``, ``seat_stop_unread``, or "" when it may. Asked of
    :func:`level`, so rows of which none holds a level anyone knows do not hold here, as they never have; they are
    ``unread`` to :func:`state`."""
    return {HARD_STOP: PAUSED, UNKNOWN: UNREAD}.get(level(path) or "", "")


__all__ = [
    "DEFAULT_PATH",
    "ENV",
    "HARD_STOP",
    "PAUSED",
    "UNKNOWN",
    "UNREAD",
    "Unread",
    "held",
    "level",
    "rows",
    "state",
]
