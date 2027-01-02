"""A task past its memory ceiling stops with a named ending, never a silent kernel kill (2026-12-09).

A workspace driver grew to 11 GB cutting a discovery task's exhibits and the kernel killed it with no ending
("rc=137 no driver line"). The made-up driver here grows in steps; the ceiling stops it, its ending printed.
"""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path
from typing import Any

import pytest

from document_deliverables.support import memory_ceiling
from document_deliverables.coordinator import seat_task

ROOT = Path(__file__).resolve().parents[3]

#: A made-up driver: the guard at a 150 MB ceiling, then memory taken 20 MB at a time up to 3 GB.
_GROWING = """
import sys, time
from document_deliverables.support import memory_ceiling
memory_ceiling.guard("JOB1", ceiling=150 * 2**20, interval=0.05)
held = []
for _ in range(150):
    held.append(bytearray(20 * 2**20))
    time.sleep(0.03)
print("WORKRUNNER_END JOB1 delivered not_read=0 second=0", flush=True)
"""


def test_a_driver_past_its_ceiling_prints_the_named_ending_and_is_stopped() -> None:
    done = subprocess.run(  # noqa: S603 - this interpreter and a fixed made-up driver
        [sys.executable, "-c", _GROWING],
        capture_output=True, text=True, timeout=60, env={**os.environ, "PYTHONPATH": str(ROOT)},
        start_new_session=True,  # its own process group, as bin/ops-coordinator-run starts the driver
    )  # fmt: skip
    ends = [line for line in done.stdout.splitlines() if line.startswith("WORKRUNNER_END ")]
    assert ends[-1:] == ["WORKRUNNER_END JOB1 memory_ceiling not_read=0 second=0"]
    assert done.returncode != 0
    assert "memory ceiling:" in done.stderr


def test_under_the_ceiling_nothing_is_stopped() -> None:
    stopped: list[int] = []
    done = memory_ceiling.guard("J", ceiling=10**12, read=lambda: 10**6, kill=lambda: stopped.append(1), interval=0.01)
    try:
        import time

        time.sleep(0.1)
    finally:
        done.set()
    assert stopped == []


def test_the_ceiling_is_the_setting_else_a_share_of_the_machine() -> None:
    assert memory_ceiling.ceiling_bytes({"OPS_WORKRUNNER_MEMORY_MB": "512"}) == 512 * 2**20
    total = os.sysconf("SC_PHYS_PAGES") * os.sysconf("SC_PAGE_SIZE")
    assert memory_ceiling.ceiling_bytes({}) == total * memory_ceiling.PERCENT // 100
    assert memory_ceiling.ceiling_bytes({"OPS_WORKRUNNER_MEMORY_MB": "junk"}) == total * memory_ceiling.PERCENT // 100


def test_the_group_is_every_process_of_the_drivers_group_read_from_proc(tmp_path: Path) -> None:
    page = os.sysconf("SC_PAGE_SIZE")
    for pid, comm, pgrp, pages in ((10, "python", 10, 100), (11, "a (b) c", 10, 50), (12, "other", 99, 7000)):
        (tmp_path / str(pid)).mkdir()
        (tmp_path / str(pid) / "stat").write_text(f"{pid} ({comm}) S 1 {pgrp} {pgrp} 0 -1\n")
        (tmp_path / str(pid) / "statm").write_text(f"9999 {pages} 0 0 0 0 0\n")
    (tmp_path / "self").mkdir()
    (tmp_path / "13").mkdir()  # a process that ended between the listing and the read
    assert memory_ceiling.group_rss(10, proc=tmp_path) == 150 * page


def test_the_driver_starts_the_guard_for_its_task(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    started: list[str] = []
    monkeypatch.setattr(memory_ceiling, "guard", lambda task, **_: started.append(task))

    def ran(task_id: str, **_: Any) -> str:
        return "delivered"

    monkeypatch.setattr(seat_task, "run_task", ran)
    monkeypatch.setattr("document_deliverables.seat.calls.seat_calls.RealSeat", lambda *a, **k: None)
    task = "01M9E4DAE4XK8806PC35Q27SHN"
    assert seat_task.main([task, "--seat-app", "hermes-x", "--repo", str(tmp_path), "--home", str(tmp_path)]) == 0
    assert started == [task]
