"""A sweep cut mid-replay is never silent (the #4617 proof run, 2026-12-13: 3600 s, no replay row).

The run's one job spent the cut inside its snapshot's one-time build, whose own limit (3600 s) was the whole run's,
and a row was written only once a replay returned. Now each replay's row is written before it runs, naming what
it is in (``snapshot_building`` or ``replaying``), and no replay or build runs past the sweep's own wall: one cut
there ends ``wall_reached:<what it was in>``. Every job here is invented.
"""

from __future__ import annotations

import copy
import time
from pathlib import Path
from typing import Any

import pytest

from workrunner_adapters import readiness_snapshot as snapshot
from workrunner_adapters import readiness_sweep
from workrunner_adapters.readiness_finder import Saved

JOB = Saved("01JCUTCUTCUTCUTCUTCUTCUTCU", "memo", "seat_ledger", False, 0.0, lane="drafting")


def test_a_replay_still_building_its_snapshot_is_already_in_the_report(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    seen: list[dict[str, Any]] = []

    def fake_replayed(*_a: Any) -> dict[str, Any]:
        return {"outcome": "reached_filing", "seat_ops": {}}

    monkeypatch.setattr(readiness_sweep, "replayed", fake_replayed)
    cfg = snapshot.SnapConfig(tmp_path / "snapshots", 300.0)
    swept = readiness_sweep.sweep_kind("memo", [JOB], tmp_path / "out", object(), 60.0, tmp_path / "none",
                                       time.monotonic() + 600, lambda t: seen.append(copy.deepcopy(t)), cfg)  # fmt: skip
    first = seen[0]["replays"]
    assert first == [{"job": JOB.job_id, "source": "seat_ledger", "hand_work": False, "outcome": "in_progress",
                      "code": "snapshot_building"}]  # fmt: skip
    assert [r["outcome"] for r in swept["replays"]] == ["reached_filing"]  # replaced by its end, never twice


def test_no_replay_runs_past_the_sweeps_wall_and_one_cut_there_says_so(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    limits: list[float] = []

    def fake_bounded(fn: Any, args: tuple[Any, ...], scratch: Path, timeout_s: float) -> dict[str, Any]:
        limits.append(timeout_s)
        return {"outcome": "stopped", "code": "replay_timeout:before_runner:pull_matter"}

    monkeypatch.setattr(readiness_sweep, "bounded", fake_bounded)
    swept = readiness_sweep.sweep_kind("memo", [JOB], tmp_path / "out", object(), 3600.0, tmp_path / "none",
                                       time.monotonic() + 2.0)  # fmt: skip
    assert limits and limits[0] <= 2.0  # held to the time the sweep has left
    (row,) = swept["replays"]
    assert row["code"] == "wall_reached:replay_timeout:before_runner:pull_matter"
