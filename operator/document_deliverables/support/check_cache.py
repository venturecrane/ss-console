"""The checking agent's cache (check_agent.py), ``<home>/checked.json``: each unit's final findings and the material
its asks added, and each confirming verdict, by hash; merged with any other check's entries under a lock and written
atomically.
"""

from __future__ import annotations

import fcntl
import hashlib
import json
import os
import threading
from pathlib import Path
from typing import Any

from document_deliverables.support.check_questions import Material, Question, Unit

CACHE = "checked.json"


class Cache:
    """``<home>/checked.json``: each unit's findings, each confirming verdict and each plant's caught numbers, by
    hash."""

    def __init__(self, home: Path) -> None:
        self.path = Path(home) / CACHE
        try:
            doc = json.loads(self.path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            doc = {}
        doc = doc if isinstance(doc, dict) else {}
        answers, confirms = doc.get("answers"), doc.get("confirms")
        self.answers: dict[str, Any] = dict(answers) if isinstance(answers, dict) else {}
        self.confirms: dict[str, str] = dict(confirms) if isinstance(confirms, dict) else {}
        self._lock = threading.Lock()

    def get(self, key: str) -> dict[str, Any] | None:
        """``{"findings": [...], "added": [[kind, label, text, layer], ...]}``: the final findings and the material the
        unit's asks added (so a cached refusal is held to the same pages); None when not cached."""
        with self._lock:
            got = self.answers.get(key)
        return got if isinstance(got, dict) and isinstance(got.get("findings"), list) else None

    def put(self, key: str, findings: dict[str, Any]) -> None:
        with self._lock:
            self.answers[key] = findings
            self._save()

    def confirmed(self, key: str) -> str | None:
        with self._lock:
            return self.confirms.get(key)

    def confirm(self, key: str, verdict: str) -> None:
        with self._lock:
            self.confirms[key] = verdict
            self._save()

    def _save(self) -> None:
        with open(self.path.with_name(f".{self.path.name}.lock"), "w") as lock:
            fcntl.flock(lock, fcntl.LOCK_EX)  # another check of this row may be writing: keep its entries too
            try:
                doc = json.loads(self.path.read_text(encoding="utf-8"))
            except (OSError, ValueError):
                doc = {}
            doc = doc if isinstance(doc, dict) else {}
            self.answers = {**(doc.get("answers") or {}), **self.answers}
            self.confirms = {**(doc.get("confirms") or {}), **self.confirms}
            mine = self.path.with_name(f".{self.path.name}.{os.getpid()}.{threading.get_ident()}.tmp")
            mine.write_text(json.dumps({"answers": self.answers, "confirms": self.confirms}), encoding="utf-8")
            os.replace(mine, self.path)


def key(q: Question, model: str, prefix: str, unit: Unit) -> str:
    """A unit's cache key: the question's version and brief, the model, the shared prefix and the unit itself."""
    sha = [hashlib.sha256(x.encode()).hexdigest() for x in (q.brief, prefix)]
    return hashlib.sha256(json.dumps([q.version, model, *sha, unit.digest()]).encode()).hexdigest()


def _material(m: Any) -> Material | None:
    ok = isinstance(m, list) and len(m) in (3, 4) and all(isinstance(x, str) for x in m)
    return Material(m[0], m[1], m[2], layer=m[3] if len(m) == 4 else "") if ok else None


def _dedupe(findings: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """One finding per (sentence, verdict, page)."""
    out, seen = [], set()
    for f in findings:
        at = (f.get("n"), f.get("verdict"), f.get("file"), f.get("page"))
        if at not in seen:
            seen.add(at)
            out.append(f)
    return out


__all__ = ["CACHE", "Cache", "key"]
