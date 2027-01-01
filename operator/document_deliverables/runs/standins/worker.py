"""The worker stand-in: runs an injected callable on the task, and counts its runs so a replay is visible."""

from __future__ import annotations

from collections.abc import Callable

from document_deliverables.runs.ports.worker import WorkerReply, WorkTask

Task = Callable[[WorkTask], WorkerReply]


def _nothing(task: WorkTask) -> WorkerReply:
    return WorkerReply(ok=False, error_code="no_output")


class StandinWorker:
    def __init__(self, task: Task = _nothing) -> None:
        self.task = task
        self.runs: list[str] = []

    def run(self, idem_key: str, task: WorkTask) -> WorkerReply:
        self.runs.append(idem_key)
        return self.task(task)
