"""The library stand-in: a client's Document Library holding the examples a row's World names.

Builder A owns this file from here (a library that cannot be looked at raises
LibraryUnavailable; ``unavailable=True`` already does).
"""

from __future__ import annotations

import hashlib
from pathlib import Path
from typing import Any

from document_deliverables.runs.ports.errors import LibraryUnavailable
from document_deliverables.runs.standins._db import connect

_DDL = """
CREATE TABLE IF NOT EXISTS library_docs (
    id TEXT PRIMARY KEY, document_kind TEXT NOT NULL, text TEXT NOT NULL
)
"""


class StandinLibrary:
    def __init__(self, db: Path | str, *, unavailable: bool = False) -> None:
        self._conn = connect(db, _DDL)
        self._unavailable = unavailable

    def seed(self, document_kind: str, doc_ids: tuple[str, ...]) -> None:
        for doc_id in doc_ids:
            self._conn.execute(
                "INSERT OR IGNORE INTO library_docs (id, document_kind, text) VALUES (?, ?, ?)",
                (doc_id, document_kind, f"the text of {doc_id}"),
            )

    def examples(self, document_kind: str) -> list[dict[str, Any]]:
        self._check()
        rows = self._conn.execute(
            "SELECT id, text FROM library_docs WHERE document_kind = ? ORDER BY id", (document_kind,)
        ).fetchall()
        return [{"id": r[0], "fingerprint": _fp(r[1])} for r in rows]

    def read(self, doc_id: str) -> dict[str, Any]:
        self._check()
        row = self._conn.execute("SELECT text FROM library_docs WHERE id = ?", (doc_id,)).fetchone()
        if row is None:
            raise KeyError(doc_id)
        return {"id": doc_id, "text": row[0], "fingerprint": _fp(row[0])}

    def _check(self) -> None:
        if self._unavailable:
            raise LibraryUnavailable("the library could not be looked at")


def _fp(text: str) -> str:
    return hashlib.sha256(text.encode()).hexdigest()
