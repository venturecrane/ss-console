"""The jobs runner on the path, as the workspace runs the seat driver (bin/ops-workrunner-run's PYTHONPATH):
the driver names a delivery's folder by the drafting lane's own code (jobs/drafting/folder.py)."""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

_JOBS = str(Path(__file__).resolve().parents[2] / "runners" / "jobs")
if _JOBS not in sys.path:
    sys.path.insert(0, _JOBS)


@pytest.fixture(autouse=True)
def _own_seat_slots(tmp_path_factory: pytest.TempPathFactory, monkeypatch: pytest.MonkeyPatch) -> None:
    """Each test's seat slots are its own (jobs/seat_slots.py): never this account's real ones, nor another test's."""
    monkeypatch.setenv("SMD_SEAT_SLOTS_DIR", str(tmp_path_factory.mktemp("slots")))
