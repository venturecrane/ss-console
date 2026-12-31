"""The check's $0 replay over documents already delivered (result_check ``replay``): each document checked as a
new one against its matter's ``prepared/`` and ``inputs/``, counts only, never a word of the documents.
"""

from __future__ import annotations

import shutil
import tempfile
from pathlib import Path
from typing import Any

from document_deliverables.support import result_check


def replay(folder: Path, work_kind: str = "", klass: str = "", pack: str = "law_ca") -> dict[str, Any]:
    """The check over each past document in ``folder/documents``: counts only."""
    counts: dict[str, int] = {}
    documents = (
        sorted(p for p in (folder / "documents").iterdir() if p.is_file()) if (folder / "documents").is_dir() else []
    )
    refused = broke = 0
    for doc in documents:
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp)
            for part in (result_check.PREPARED, "inputs"):
                if (folder / part).is_dir():
                    shutil.copytree(folder / part, home / part)
            result = {"form": "new_document", "files": [{"path": str(doc), "name": doc.name}]}
            row = {"id": "replay", "matter_id": "replay", "reason": "replay", "document_class": klass,
                   "envelope": {"work_kind": work_kind}}  # fmt: skip
            try:
                got = result_check.run(home, row, result, pack=pack, owed="replay", replay=True)
            except Exception:  # noqa: BLE001 - one past document the check cannot read is counted, never the end
                broke += 1
                continue
        refused += 0 if got.ok else 1
        for code in {f["code"] for f in got.findings} | {f"note:{n['code']}" for n in got.notes}:
            counts[code] = counts.get(code, 0) + 1
    return {"documents": len(documents), "refused": refused, "crashed": broke, "codes": dict(sorted(counts.items()))}


__all__ = ["replay"]
