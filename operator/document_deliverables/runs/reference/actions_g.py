"""The stand-in worker for the second-agent rows (scenario table, D45): the batches kind's worker, plus the
advised kind's draft runs and the second agent's consults.

A draft run reads its knobs from its brief: the first ``fails`` draft runs of the task fail with ``code``
(a run that was made costs DRAFT_COST_MICROS; one that never got to work costs nothing) and leave one partial
file, later ones succeed. A consult (key ``second-<round>``) reads the knobs from the failed run's brief the
runner laid out for it: its first ``second_codes`` runs come back with those codes, and after that round N
writes ``answers[N-1]`` as second.json (a string as it is, anything else as JSON). Every run is recorded before
it answers, and a consult records the names of the files it was shown, so a row can check what it saw.
"""

from __future__ import annotations

import json
import sqlite3
from collections.abc import Callable
from pathlib import Path
from typing import Any

from document_deliverables.runs.core import spend
from document_deliverables.runs.ports.worker import WorkerReply, WorkTask
from document_deliverables.runs.reference.actions_f import BatchWorker, call_key_of
from document_deliverables.runs.reference.scenarios.schema_second import DRAFT_COST_MICROS, SECOND_COST_MICROS

_DDL = (
    "CREATE TABLE IF NOT EXISTS consults_seen (seq INTEGER PRIMARY KEY AUTOINCREMENT, job_id INTEGER NOT NULL, "
    "call_key TEXT NOT NULL, files_json TEXT NOT NULL, obstacle_json TEXT)"
)
_NOT_WORKED = ("usage_limit", "no_time_left")
PARTIAL = "partial.txt"


class SecondWorker(BatchWorker):
    def __init__(self, db: Path, on_run: Callable[[], None] | None = None) -> None:
        super().__init__(db, on_run)
        self._conn.execute(_DDL)

    def run(self, idem_key: str, task: WorkTask) -> WorkerReply:
        key = call_key_of(idem_key)
        if key == "draft":
            return self._draft(idem_key, task)
        if key.startswith("second-"):
            return self._consult(idem_key, key, task)
        return super().run(idem_key, task)

    def _record(self, idem_key: str, key: str, task: WorkTask) -> int:
        """Record the run; returns how many runs of the task came before it under keys like this one."""
        task_id, generation, _ = spend.parse_call_idem_key(idem_key)
        like = "second-%" if key.startswith("second-") else key
        before = int(
            self._conn.execute(
                "SELECT COUNT(*) FROM worker_runs WHERE job_id = ? AND call_key LIKE ?", (task_id, like)
            ).fetchone()[0]
        )
        self._conn.execute(
            "INSERT INTO worker_runs (job_id, generation, call_key, ceiling) VALUES (?, ?, ?, ?)",
            (task_id, generation, key, int(task["limits"]["max_cost_micros"])),
        )
        if self._on_run is not None:
            self._on_run()
        return before

    def _draft(self, idem_key: str, task: WorkTask) -> WorkerReply:
        before = self._record(idem_key, "draft", task)
        knobs = json.loads(task["brief"])["draft"]
        if before < int(knobs["fails"]):
            code = str(knobs["code"])
            if code in _NOT_WORKED:
                return WorkerReply(ok=False, usage_micros=0, error_code=code)
            out = Path(task["out_dir"])
            out.mkdir(parents=True, exist_ok=True)
            (out / PARTIAL).write_text(f"partial draft {before + 1}\n", encoding="utf-8")
            return WorkerReply(ok=False, usage_micros=DRAFT_COST_MICROS, error_code=code)
        return WorkerReply(ok=True, result={"drafted": True}, usage_micros=DRAFT_COST_MICROS)

    def _consult(self, idem_key: str, key: str, task: WorkTask) -> WorkerReply:
        before = self._record(idem_key, key, task)
        inputs = Path(task["inputs_dir"])
        shown = sorted(str(p.relative_to(inputs)) for p in inputs.rglob("*") if p.is_file())
        obstacle = inputs / "obstacle.json"
        task_id = spend.parse_call_idem_key(idem_key)[0]
        self._conn.execute(
            "INSERT INTO consults_seen (job_id, call_key, files_json, obstacle_json) VALUES (?, ?, ?, ?)",
            (task_id, key, json.dumps(shown), obstacle.read_text() if obstacle.is_file() else None),
        )
        knobs = _knobs(inputs)
        codes = list(knobs.get("second_codes") or [])
        if before < len(codes):
            code = str(codes[before])
            return WorkerReply(ok=False, usage_micros=0 if code in _NOT_WORKED else SECOND_COST_MICROS, error_code=code)
        answers = list(knobs.get("answers") or [])
        rnd = int(key.removeprefix("second-"))
        if rnd <= len(answers):
            answer = answers[rnd - 1]
            out = Path(task["out_dir"])
            out.mkdir(parents=True, exist_ok=True)
            text = answer if isinstance(answer, str) else json.dumps(answer)
            (out / "second.json").write_text(text, encoding="utf-8")
            (out / "stray.txt").write_text("a file the runner must not keep\n", encoding="utf-8")
        return WorkerReply(ok=True, usage_micros=SECOND_COST_MICROS)


def _knobs(inputs: Path) -> dict[str, Any]:
    """The draft knobs from the newest failed run's brief the runner laid out."""
    for brief in sorted((inputs / "briefs").glob("*.txt"), reverse=True):
        try:
            return dict(json.loads(brief.read_text(encoding="utf-8"))["draft"])
        except (ValueError, KeyError, TypeError):
            continue
    return {}


def consults_seen(db: sqlite3.Connection, task_id: int) -> list[tuple[str, list[str], Any]]:
    """Each consult's key, the files it was shown and its obstacle.json, in order."""
    if db.execute("SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'consults_seen'").fetchone() is None:
        return []
    return [
        (r[0], json.loads(r[1]), json.loads(r[2]) if r[2] else None)
        for r in db.execute(
            "SELECT call_key, files_json, obstacle_json FROM consults_seen WHERE job_id = ? ORDER BY seq", (task_id,)
        )
    ]
