"""What the harness does for the many-batch rows: the stand-in worker the batches kind runs on, and a drain
while a batch's run is with the worker (scenario table, D38 and D42)."""

from __future__ import annotations

import json
import sqlite3
from collections.abc import Callable
from pathlib import Path
from typing import TYPE_CHECKING

from document_deliverables.runs.core import drain as drain_core
from document_deliverables.runs.core import spend
from document_deliverables.runs.ports.worker import WorkerReply, WorkTask
from document_deliverables.runs.reference.scenarios.schema_batch import BATCH_COST_MICROS, DrainInCall

if TYPE_CHECKING:
    from document_deliverables.runs.reference.harness import Driver

_DDL = (
    "CREATE TABLE IF NOT EXISTS worker_runs (seq INTEGER PRIMARY KEY AUTOINCREMENT, job_id INTEGER NOT NULL, "
    "generation INTEGER NOT NULL, call_key TEXT NOT NULL, ceiling INTEGER NOT NULL)"
)
# What a failed run reports it cost: a bad run was made and paid; one that never got to work cost nothing.
_FAIL_COST = {"bad_exit": BATCH_COST_MICROS, "usage_limit": 0, "no_time_left": 0}


def call_key_of(idem_key: str) -> str:
    """The call key a work run was asked under, from its idem key (``spend.call_idem_key``)."""
    return idem_key.split(":")[3]


class BatchWorker:
    """D38: reads the batch and the ``fail`` list from the brief; the first ``times`` runs of a failing batch
    come back with its code, later runs succeed. Every run is recorded in the stand-ins' file (task, generation,
    call key, the ceiling it was given) before it answers, so a runner killed after a run counts it."""

    def __init__(self, db: Path, on_run: Callable[[], None] | None = None) -> None:
        self._conn = sqlite3.connect(db, isolation_level=None)
        self._conn.execute(_DDL)
        self._on_run = on_run

    def run(self, idem_key: str, task: WorkTask) -> WorkerReply:
        task_id, generation, _ = spend.parse_call_idem_key(idem_key)
        key = call_key_of(idem_key)
        before = int(
            self._conn.execute(
                "SELECT COUNT(*) FROM worker_runs WHERE job_id = ? AND call_key = ?", (task_id, key)
            ).fetchone()[0]
        )
        self._conn.execute(
            "INSERT INTO worker_runs (job_id, generation, call_key, ceiling) VALUES (?, ?, ?, ?)",
            (task_id, generation, key, int(task["limits"]["max_cost_micros"])),
        )
        if self._on_run is not None:
            self._on_run()  # the run is with the worker now: the harness may act (D42)
        brief = json.loads(task["brief"])
        batch = int(brief["batch"])
        for fail in brief.get("fail") or []:
            if int(fail["batch"]) == batch and before < int(fail["times"]):
                code = str(fail["code"])
                return WorkerReply(ok=False, usage_micros=_FAIL_COST.get(code, BATCH_COST_MICROS), error_code=code)
        return WorkerReply(ok=True, result={"batch": batch}, usage_micros=BATCH_COST_MICROS)


def drain_in_call(driver: Driver, action: DrainInCall, index: int) -> None:
    """Ask for a drain while a run is in flight; the run settles and the step pauses at its next check."""
    drain_core.request(driver.store, now=driver.clock.now())


def worker_runs(db: sqlite3.Connection, task_id: int, call_key: str, generation: int = 1) -> int:
    row = db.execute(
        "SELECT COUNT(*) FROM worker_runs WHERE job_id = ? AND call_key = ? AND generation = ?",
        (task_id, call_key, generation),
    ).fetchone()
    return int(row[0])


def ceilings(db: sqlite3.Connection, task_id: int) -> set[int]:
    return {int(r[0]) for r in db.execute("SELECT ceiling FROM worker_runs WHERE job_id = ?", (task_id,))}


def has_runs_table(db: sqlite3.Connection) -> bool:
    return (
        db.execute("SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'worker_runs'").fetchone() is not None
    )
