"""The stand-ins' own SQLite file. Separate from the runner's, so a stand-in's record of every call
survives exactly as an outside system's would: the runner cannot roll it back.
"""

from __future__ import annotations

import sqlite3
from pathlib import Path


def connect(path: Path | str, ddl: str) -> sqlite3.Connection:
    conn = sqlite3.connect(str(path), isolation_level=None, timeout=5.0)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=DELETE")
    conn.execute("PRAGMA synchronous=FULL")
    for statement in ddl.split(";"):
        if statement.strip():
            conn.execute(statement)
    return conn
