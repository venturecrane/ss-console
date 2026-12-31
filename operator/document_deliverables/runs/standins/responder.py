"""The responder stand-in: records every delivery, so a response sent twice is visible after a kill.

Variants: ``lookup=False`` keeps no record it can be asked about (like email);
``fault="applied_then_raised"`` delivers and then raises, once per key.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from document_deliverables.runs.ports.errors import NotSupported, ReceiverError
from document_deliverables.runs.standins._db import connect

_DDL = """
CREATE TABLE IF NOT EXISTS responder_sent (
    seq INTEGER PRIMARY KEY AUTOINCREMENT, idem_key TEXT NOT NULL, recipient TEXT NOT NULL,
    which TEXT NOT NULL, code TEXT, text TEXT NOT NULL, message_json TEXT NOT NULL
)
"""


class FileResponder:
    def __init__(self, db: Path | str, *, lookup: bool = True, fault: str = "none") -> None:
        if fault not in ("none", "applied_then_raised"):
            raise ValueError(fault)
        self._conn = connect(db, _DDL)
        self._lookup = lookup
        self._fault = fault

    def send(self, idem_key: str, to: str, message: dict[str, Any]) -> None:
        before = self._count(idem_key)
        self._conn.execute(
            "INSERT INTO responder_sent (idem_key, recipient, which, code, text, message_json) VALUES (?, ?, ?, ?, ?, ?)",
            (idem_key, to, message["which"], message.get("code"), message["text"], json.dumps(message, sort_keys=True)),
        )
        if self._fault == "applied_then_raised" and before == 0:
            raise ReceiverError(f"delivered {idem_key} and then failed")

    def lookup(self, idem_key: str) -> bool:
        if not self._lookup:
            raise NotSupported("this responder keeps no record of what it sent")
        return self._count(idem_key) > 0

    def _count(self, idem_key: str) -> int:
        return int(
            self._conn.execute("SELECT COUNT(*) FROM responder_sent WHERE idem_key = ?", (idem_key,)).fetchone()[0]
        )

    def sent(self) -> list[dict[str, Any]]:
        """Every delivery in order: ``{"idem_key", "to", "which", "code", "text"}``."""
        rows = self._conn.execute("SELECT * FROM responder_sent ORDER BY seq").fetchall()
        return [
            {"idem_key": r["idem_key"], "to": r["recipient"], "which": r["which"], "code": r["code"], "text": r["text"]}
            for r in rows
        ]
