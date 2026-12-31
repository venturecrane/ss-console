"""The model stand-in: every call costs one fixed price and is recorded, so paid calls can be counted.

A plain request gets a reply derived from the request's hash. A tool-call
exchange (``run_agent``'s request, whose brief carries ``turns``) gets the
reply the brief's ``turns`` names for this turn (scenario table, D35): a tool
call by name, ``open_item:<id>``, or ``finish`` with the reference the most
recent ``open_item`` result held. Past the end of ``turns`` the last entry repeats.
"""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any

from document_deliverables.runs.ports.model import ModelReply
from document_deliverables.runs.standins._db import connect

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
        scripted = _scripted_turn(request)
        if scripted is not None:
            return ModelReply(content=scripted, cost_micros=self._price, usage={"calls": 1})
        digest = hashlib.sha256(text.encode()).hexdigest()[:12]
        return ModelReply(content={"text": f"reply-{digest}"}, cost_micros=self._price, usage={"calls": 1})

    def calls(self) -> list[dict[str, Any]]:
        rows = self._conn.execute("SELECT idem_key, request_json FROM model_calls ORDER BY seq").fetchall()
        return [{"idem_key": r[0], "request": json.loads(r[1])} for r in rows]


_OPEN = "open_item:"


def _scripted_turn(request: dict[str, Any]) -> dict[str, Any] | None:
    """The reply ``turns`` names for this turn of a tool-call exchange, or None for any other request."""
    brief, messages = request.get("brief"), request.get("messages")
    if not isinstance(brief, dict) or not isinstance(messages, list) or not brief.get("turns"):
        return None
    turns = [str(t) for t in brief["turns"]]
    said = sum(1 for m in messages if m.get("role") == "assistant")
    entry = turns[min(said, len(turns) - 1)]
    if entry == "finish":
        return {"finish": {"ref": _last_opened(messages)}}
    if entry.startswith(_OPEN):
        return {"tool_call": {"name": "open_item", "input": {"item": entry.removeprefix(_OPEN)}}}
    return {"tool_call": {"name": entry, "input": {}}}


def _last_opened(messages: list[dict[str, Any]]) -> Any:
    opened = {m["tool_call"]["id"] for m in messages if m.get("tool_call", {}).get("name") == "open_item"}
    results = [m["result"] for m in messages if m.get("role") == "tool" and m.get("tool_call_id") in opened]
    refs = [r["ref"] for r in results if isinstance(r, dict) and "ref" in r]
    return refs[-1] if refs else None
