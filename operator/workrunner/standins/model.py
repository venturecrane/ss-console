"""The model stand-in: every call costs one fixed price and is recorded, so paid calls can be counted.

Builder A adds what the rows need beyond this (a reply that varies with the
request is already here: the reply is derived from the request's hash).
"""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any

from workrunner.ports.model import ModelReply
from workrunner.standins._db import connect

_DDL = """
CREATE TABLE IF NOT EXISTS model_calls (
    seq INTEGER PRIMARY KEY AUTOINCREMENT, idem_key TEXT NOT NULL, request_json TEXT NOT NULL
)
"""


class StandinModel:
    def __init__(self, db: Path | str, *, price_micros: int) -> None:
        self._conn = connect(db, _DDL)
        self._price = price_micros

    def price(self, request: dict[str, Any]) -> int:
        return self._price

    def call(self, idem_key: str, request: dict[str, Any]) -> ModelReply:
        text = json.dumps(request, sort_keys=True)
        self._conn.execute("INSERT INTO model_calls (idem_key, request_json) VALUES (?, ?)", (idem_key, text))
        digest = hashlib.sha256(text.encode()).hexdigest()[:12]
        return ModelReply(content={"text": f"reply-{digest}"}, cost_micros=self._price, usage={"calls": 1})

    def calls(self) -> list[dict[str, Any]]:
        rows = self._conn.execute("SELECT idem_key, request_json FROM model_calls ORDER BY seq").fetchall()
        return [{"idem_key": r[0], "request": json.loads(r[1])} for r in rows]
