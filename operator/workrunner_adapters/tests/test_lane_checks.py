"""The lane checks where the records lane and the revision path call them (2026-12-07): the scan finds the
imports it must, the driver never takes a records job in a python that cannot run it, and a rehearsal checks
its own lane."""

from __future__ import annotations

from pathlib import Path

import pytest

from workrunner_adapters import lane_python, rehearse_job, sitting_lanes
from workrunner_adapters.tests.records_fakes import RecordsSeat
from workrunner_adapters.tests.test_lane_python import contract_modules, lane_code


def test_the_scan_sees_the_imports_it_must_see() -> None:
    """A scan that finds nothing proves nothing: the records kind and a revision both import the contract."""
    assert "records_contract.limits" in contract_modules(lane_code("records"))
    assert "records_contract.relate" in contract_modules(lane_code("drafting"))


def test_a_records_job_in_a_python_that_cannot_run_it_is_never_taken(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(lane_python, "missing", lambda lane: ["records_contract"] if lane == "records" else [])
    monkeypatch.setitem(lane_python.CHECKING, "on", True)  # as the command line sets it
    seat = RecordsSeat()
    ending, _ = sitting_lanes.run_lane(
        "01HRJJJJJJJJJJJJJJJJJJJJJJ", home=tmp_path, seat=seat, make_worker=lambda: None, cap_usd=1.0
    )
    assert ending == "stale_install:records"
    assert "records_take" not in seat.ops


def test_a_rehearsal_checks_its_own_lane(monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    monkeypatch.setattr(lane_python, "missing", lambda lane: ["olefile"] if lane == "chron" else [])
    assert rehearse_job.main(["--case", "/nonexistent-case", "--out", "o", "--state", "s"]) == 2
    assert "cannot run chron" in capsys.readouterr().err
