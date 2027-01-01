"""People stand-ins: the client (answers), the approver and the helper. Builder B owns this file from here.

Each records the requests delivered to it. Their answers reach the runner as
signals (core/signals.py ``receive``), which the harness sends at the moment
the scenario says; these classes never decide anything themselves.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from document_deliverables.runs.standins._db import connect

_DDL = """
CREATE TABLE IF NOT EXISTS people_requests (
    seq INTEGER PRIMARY KEY AUTOINCREMENT, who TEXT NOT NULL, kind TEXT NOT NULL, idem_key TEXT NOT NULL,
    body_json TEXT NOT NULL
)
"""


class _Recorder:
    who = ""

    def __init__(self, db: Path | str) -> None:
        self._conn = connect(db, _DDL)

    def _record(self, kind: str, idem_key: str, body: dict[str, Any]) -> None:
        self._conn.execute(
            "INSERT INTO people_requests (who, kind, idem_key, body_json) VALUES (?, ?, ?, ?)",
            (self.who, kind, idem_key, json.dumps(body, sort_keys=True)),
        )

    def lookup(self, idem_key: str) -> bool:
        row = self._conn.execute(
            "SELECT COUNT(*) FROM people_requests WHERE who = ? AND idem_key = ?", (self.who, idem_key)
        ).fetchone()
        return int(row[0]) > 0

    def echo(self, task_id: int, field: str) -> int | None:
        """The id named by ``field`` in the newest request delivered for the task: what a person replies to."""
        found = None
        for request in self.requests():
            if request["body"].get("job_id") == task_id and field in request["body"]:
                found = int(request["body"][field])
        return found

    def requests(self) -> list[dict[str, Any]]:
        rows = self._conn.execute(
            "SELECT kind, idem_key, body_json FROM people_requests WHERE who = ? ORDER BY seq", (self.who,)
        ).fetchall()
        return [{"kind": r[0], "idem_key": r[1], "body": json.loads(r[2])} for r in rows]


class StandinClient(_Recorder):
    """ClientAnswers. The harness sends a client's answers as signals, so there is nothing to poll."""

    who = "client"

    def poll(self) -> list[dict[str, Any]]:
        return []


class StandinApprover(_Recorder):
    who = "approver"

    def request(self, idem_key: str, about: dict[str, Any]) -> None:
        self._record("approval", idem_key, about)


class StandinHelper(_Recorder):
    who = "helper"

    def request(self, idem_key: str, obstacle: dict[str, Any]) -> None:
        self._record("clear", idem_key, obstacle)

    def step_in(self, idem_key: str, obstacle: dict[str, Any]) -> None:
        self._record("step_in", idem_key, obstacle)
