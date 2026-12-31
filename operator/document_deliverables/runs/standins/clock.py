"""A manual clock, file-backed so a restarted runner reads the same time.

``now`` only moves when told to (``set``), and the harness sets it to an
absolute value computed from the script, so moving it twice after a kill is
harmless. ``monotonic`` is real time: a step's timeout is wall time.
"""

from __future__ import annotations

import time
from pathlib import Path

from document_deliverables.runs.standins._db import connect

_DDL = "CREATE TABLE IF NOT EXISTS clock (id INTEGER PRIMARY KEY CHECK (id = 1), now REAL NOT NULL)"
START = 1_800_000_000.0


class ManualClock:
    def __init__(self, db: Path | str, *, start: float = START) -> None:
        self._conn = connect(db, _DDL)
        self._conn.execute("INSERT OR IGNORE INTO clock (id, now) VALUES (1, ?)", (start,))
        self._now = float(self._conn.execute("SELECT now FROM clock WHERE id = 1").fetchone()[0])

    def now(self) -> float:
        return self._now

    def set(self, value: float) -> None:
        if value < self._now:
            raise ValueError("the manual clock does not go back")
        self._conn.execute("UPDATE clock SET now = ? WHERE id = 1", (value,))
        self._now = value

    def advance(self, seconds: float) -> None:
        self.set(self._now + seconds)

    def monotonic(self) -> float:
        return time.monotonic()


class SystemClock:
    def now(self) -> float:
        return time.time()

    def monotonic(self) -> float:
        return time.monotonic()
