"""A document job whose work run is deferred ends its sitting at once, never spinning to the wall."""

from __future__ import annotations

import time
from pathlib import Path

import pytest

from workrunner.ports.worker import WorkerReply, WorkTask
from workrunner_adapters import seat_job
from workrunner_adapters.tests.test_seat_job import JOB, FakeSeat


class Late:
    """Every run finds no time left before the wall (CliWorker ``no_time_left``)."""

    def __init__(self) -> None:
        self.runs = 0

    def run(self, idem_key: str, task: WorkTask) -> WorkerReply:
        self.runs += 1
        return WorkerReply(ok=False, usage_micros=0, error_code="no_time_left")


def test_a_document_job_deferred_for_no_time_left_ends_the_sitting_without_spinning(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # The driver's deadline 20 seconds from now: without the deferral check it would spin until then.
    monkeypatch.setattr(seat_job, "WALL_S", int(time.monotonic() - seat_job.STARTED) + seat_job.DELIVER_MARGIN_S + 20)
    seat, worker = FakeSeat(), Late()
    started = time.monotonic()
    end = seat_job.run_job(JOB, home_root=tmp_path, seat=seat, make_worker=lambda: worker, cap_usd=20.0)
    assert end.startswith("continue:"), end
    assert time.monotonic() - started < 10
    assert worker.runs == 1 and "file" not in seat.ops and "stop" not in seat.ops
