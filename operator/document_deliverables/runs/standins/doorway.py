"""The doorway stand-in: an outside system that records every act applied to it, and holds records to read.

Variants (the scenario World): ``lookup=False`` keeps no lookup (an act's
outcome after a kill cannot be known); ``fault="applied_then_raised"`` applies
an act and then raises, once per key; ``fault="readback_mismatch"`` reads back
something other than what was sent. Builder A owns this file from here.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from document_deliverables.runs.ports.errors import NotSupported, ReceiverError
from document_deliverables.runs.standins._db import connect

FAULTS = ("none", "applied_then_raised", "readback_mismatch")
_DDL = """
CREATE TABLE IF NOT EXISTS doorway_applied (
    seq INTEGER PRIMARY KEY AUTOINCREMENT, idem_key TEXT NOT NULL, verb TEXT NOT NULL, target TEXT NOT NULL,
    payload_json TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS doorway_records (
    seq INTEGER PRIMARY KEY AUTOINCREMENT, target TEXT NOT NULL, record TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS doorway_items (
    target TEXT NOT NULL, item TEXT NOT NULL, content TEXT NOT NULL, PRIMARY KEY (target, item)
)
"""


class StandinDoorway:
    def __init__(self, db: Path | str, *, lookup: bool = True, fault: str = "none") -> None:
        if fault not in FAULTS:
            raise ValueError(fault)
        self._conn = connect(db, _DDL)
        self._lookup = lookup
        self._fault = fault

    def seed_records(self, target: str, records: tuple[str, ...]) -> None:
        for record in records:
            self._conn.execute("INSERT INTO doorway_records (target, record) VALUES (?, ?)", (target, record))

    def seed_items(self, target: str, items: tuple[tuple[str, str], ...]) -> None:
        """Items one at a time by id: listed as records, each opened with the query {"item": id}."""
        self.seed_records(target, tuple(item for item, _ in items))
        for item, content in items:
            self.change_item(target, item, content)

    def change_item(self, target: str, item: str, content: str) -> None:
        self._conn.execute(
            "INSERT INTO doorway_items (target, item, content) VALUES (?, ?, ?) "
            "ON CONFLICT (target, item) DO UPDATE SET content = excluded.content",
            (target, item, content),
        )

    def perform(self, idem_key: str, verb: str, target: str, payload: dict[str, Any]) -> dict[str, Any]:
        before = self.applied_count(idem_key)
        self._conn.execute(
            "INSERT INTO doorway_applied (idem_key, verb, target, payload_json) VALUES (?, ?, ?, ?)",
            (idem_key, verb, target, json.dumps(payload, sort_keys=True)),
        )
        if self._fault == "applied_then_raised" and before == 0:
            raise ReceiverError(f"applied {idem_key} and then failed")
        return {"idem_key": idem_key, "applied": before + 1}

    def lookup(self, idem_key: str) -> dict[str, Any] | None:
        if not self._lookup:
            raise NotSupported("this receiver keeps no lookup")
        n = self.applied_count(idem_key)
        return {"idem_key": idem_key, "applied": n} if n else None

    def read_back(self, idem_key: str, receipt: dict[str, Any]) -> dict[str, Any]:
        if not self._lookup:
            raise NotSupported("this receiver cannot be read back; its acknowledgement is the read-back")
        row = self._conn.execute(
            "SELECT payload_json FROM doorway_applied WHERE idem_key = ? ORDER BY seq DESC", (idem_key,)
        ).fetchone()
        held = json.loads(row[0]) if row is not None else {}
        if self._fault == "readback_mismatch":
            held = {**held, "altered": True}
        return held

    def read(self, target: str, query: dict[str, Any]) -> Any:
        if "item" in query:
            row = self._conn.execute(
                "SELECT content FROM doorway_items WHERE target = ? AND item = ?", (target, str(query["item"]))
            ).fetchone()
            return row[0] if row is not None else None
        rows = self._conn.execute("SELECT record FROM doorway_records WHERE target = ? ORDER BY seq", (target,))
        return [r[0] for r in rows]

    def applied_count(self, idem_key: str) -> int:
        return int(
            self._conn.execute("SELECT COUNT(*) FROM doorway_applied WHERE idem_key = ?", (idem_key,)).fetchone()[0]
        )

    def applied(self) -> list[dict[str, Any]]:
        rows = self._conn.execute("SELECT idem_key, verb, target FROM doorway_applied ORDER BY seq").fetchall()
        return [{"idem_key": r[0], "verb": r[1], "target": r[2]} for r in rows]
