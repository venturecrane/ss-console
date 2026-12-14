"""The readiness sweep cannot fill the workspace's disk (readiness_disk.py; the 2026-12-14 quick run filled it).

Every job and folder here is invented; the free space is a monkeypatched ``shutil.disk_usage``, never this
machine's. The variations: a floor set by its percent on a large filesystem and by its GiB on a small one; a
replay that lays out nested inputs, delivered and examples folders and runner state; a replay that raises
after laying out; a disk that crosses the floor between the first and second replay of a kind, and between
kinds; a snapshots cache over its cap whose oldest snapshot is the one this run uses.
"""

from __future__ import annotations

import os
import shutil
import time
from collections import namedtuple
from pathlib import Path
from typing import Any

import pytest

from workrunner_adapters import readiness_disk as disk
from workrunner_adapters import readiness_quick as quick
from workrunner_adapters import readiness_sweep
from workrunner_adapters.readiness_finder import Saved

GIB = disk.GIB
Usage = namedtuple("Usage", "total used free")
JOBS = [Saved(f"01JDISK{n}DISKDISKDISKDISKDISKD"[:26], "memo", "seat_ledger", False, float(n), lane="drafting")
        for n in range(1, 4)]  # fmt: skip


class Disk:
    """A filesystem whose free space is set by the test: a list read one value per check, the last repeated."""

    def __init__(self, total: int, free: list[int]) -> None:
        self.total, self.free, self.reads = total, list(free), 0

    def __call__(self, _path: Any) -> Usage:
        free = self.free[min(self.reads, len(self.free) - 1)]
        self.reads += 1
        return Usage(self.total, self.total - free, free)


def _lay_out(where: Path, job: str) -> None:
    """What a replay lays out: its re-laid inputs, delivered and examples folders, runner state, its result."""
    for rel in (f"home/{job}/inputs/records/a.pdf", f"home/{job}/delivered/draft.docx", "today-library/examples/x.docx",
                "state/work/step-1/out.bin", "filed/draft.docx"):  # fmt: skip
        p = where / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_bytes(b"x" * 4096)
    (where / "replay-result.json").write_text('{"outcome": "reached_filing"}')
    (where / "seat-ops.log").write_text("op pull_matter 1.0 ok\n")
    (where / "state.db").write_bytes(b"x" * 4096)  # a top-level file that is not a small result: goes too


def _fake_wall(raise_on: str | None = None) -> Any:
    def fake(_one: Any, s: Saved, where: Path, *_rest: Any) -> dict[str, Any]:
        _lay_out(where, s.job_id)
        if s.job_id == raise_on:
            raise RuntimeError("the sweep's own defect")
        return {"outcome": "reached_filing", "seat_ops": {}}

    return fake


def test_the_floor_is_the_larger_of_its_gib_and_its_percent() -> None:
    g = disk.Guard()
    assert g.floor(1000 * GIB) == 150 * GIB  # 15% of a large filesystem
    assert g.floor(50 * GIB) == 20 * GIB  # 20 GiB on a small one
    assert disk.Guard(min_free_gib=5, min_free_pct=1).floor(100 * GIB) == 5 * GIB


def test_the_floor_refuses_to_start_and_reads_no_seat(tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
                                                      capsys: Any) -> None:  # fmt: skip
    monkeypatch.setattr(disk.shutil, "disk_usage", Disk(200 * GIB, [25 * GIB]))  # 15% of 200 = 30 GiB floor
    seats: list[Any] = []
    code = readiness_sweep.main(["--firm", "no-such-firm", "--out", str(tmp_path / "out"), "--repo",
                                 str(tmp_path / "repo"), "--snapshots-dir", str(tmp_path / "snaps")],
                                seat_of=lambda *a: seats.append(a))  # fmt: skip
    assert code == disk.EXIT_DISK_LOW != 0
    assert seats == []  # refused before the seat is touched
    assert "READINESS disk_low" in capsys.readouterr().out
    report = (tmp_path / "out" / "readiness.json").read_text()
    assert '"ended": "disk_low"' in report


def test_a_floor_set_lower_lets_the_same_disk_start(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(disk.shutil, "disk_usage", Disk(200 * GIB, [25 * GIB]))
    assert disk.Guard((tmp_path / "not-made-yet",), min_free_gib=10, min_free_pct=5).low() is None


def test_each_replays_lay_out_is_removed_once_its_row_is_had(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(readiness_sweep, "_bounded_by_wall", _fake_wall())
    out = tmp_path / "out"
    swept = readiness_sweep.sweep_kind("memo", JOBS[:2], out, object(), 60.0, tmp_path / "none")
    assert [r["outcome"] for r in swept["replays"]] == ["reached_filing"] * 2
    for n in ("01", "02"):
        left = sorted(p.name for p in (out / "replays" / "memo" / n).iterdir())
        assert left == ["replay-result.json", "seat-ops.log"]  # the small result files only
    assert all(r["bytes_written"] >= 6 * 4096 for r in swept["replays"])  # measured before it went
    assert swept["bytes_written"] == sum(r["bytes_written"] for r in swept["replays"])


def test_a_replay_that_raises_has_its_lay_out_removed_too(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(readiness_sweep, "_bounded_by_wall", _fake_wall(raise_on=JOBS[0].job_id))
    out = tmp_path / "out"
    with pytest.raises(RuntimeError):
        readiness_sweep.sweep_kind("memo", JOBS[:1], out, object(), 60.0, tmp_path / "none")
    where = out / "replays" / "memo" / "01"
    assert not [p for p in where.iterdir() if p.is_dir()]
    assert not (where / "state.db").exists()


def test_disk_low_ends_a_replay_mid_run_as_an_input_failure_and_stops(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: Any
) -> None:
    monkeypatch.setattr(readiness_sweep, "_bounded_by_wall", _fake_wall())
    # Plenty before the first replay, under the 20 GiB floor before the second.
    monkeypatch.setattr(disk.shutil, "disk_usage", Disk(100 * GIB, [60 * GIB, 19 * GIB]))
    guard = disk.Guard((tmp_path,))
    swept = readiness_sweep.sweep_kind("memo", JOBS, tmp_path / "out", object(), 60.0, tmp_path / "none",
                                       guard=guard)  # fmt: skip
    codes = [(r["outcome"], r.get("code")) for r in swept["replays"]]
    assert codes == [("reached_filing", None), ("not_run", "disk_low"), ("not_run", "not_run:disk_low")]
    assert swept["counts"] == {"replayed": 1, "reached_filing": 1, "not_run": 2}  # never counted replayed
    assert swept["disk_low"] is True
    assert not (tmp_path / "out" / "replays" / "memo" / "02").exists()  # never begun
    assert "READINESS disk_low" in capsys.readouterr().out
    from workrunner_adapters.readiness_pick import input_failure

    assert input_failure(swept["replays"][1]) == "disk_low"  # the quick pass reads it as an input failure
    # A kind whose only row is disk_low has no job verdict from it.
    only = readiness_sweep.sweep_kind("memo", JOBS[:1], tmp_path / "out2", object(), 60.0, tmp_path / "none",
                                      guard=guard)  # fmt: skip
    verdict = readiness_sweep.verdict({"state": "loaded"}, only["by_source"], True, 1)
    assert verdict == "untested"


def test_disk_low_in_one_kind_stops_the_whole_run(tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
                                                 capsys: Any) -> None:  # fmt: skip
    from workrunner_adapters.tests.test_readiness_sweep import WorkspaceSeat, _where

    ran: list[str] = []

    def fake_kind(kind: str, *_a: Any, **_k: Any) -> dict[str, Any]:
        ran.append(kind)
        empty = {"counts": {}, "by_source": {}, "stopped_by_code": {}, "crashed_by": {}, "saved_cursor_by_state": {},
                 "replays": [], "fallback_steps": {"n": 0, "steps": {}}, "bytes_written": 7}  # fmt: skip
        return empty | {"disk_low": True}

    monkeypatch.setattr(readiness_sweep, "sweep_kind", fake_kind)
    monkeypatch.setattr(disk.shutil, "disk_usage", Disk(100 * GIB, [10 * GIB]))
    report = readiness_sweep.run(_where(tmp_path), WorkspaceSeat(), tmp_path / "out", kinds=["memo", "depo_outline"],
                                 guard=disk.Guard((tmp_path,)))  # fmt: skip
    assert ran == ["memo"]
    assert report["kinds"]["depo_outline"]["verdict"] == "not_run:disk_low"
    assert report["ended"] == "disk_low" and report["complete"] is False
    assert report["disk"]["bytes_written"] == 7 and report["disk"]["free_bytes"] == 10 * GIB
    assert "READINESS disk bytes_written=7 free_bytes=" in capsys.readouterr().out


def test_the_quick_pass_starts_no_kind_below_the_floor(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from workrunner_adapters.tests.test_readiness_sweep import WorkspaceSeat, _where

    started: list[str] = []
    monkeypatch.setattr(quick, "quick_kind", lambda kind, *a: started.append(kind) or {})
    monkeypatch.setattr(disk.shutil, "disk_usage", Disk(100 * GIB, [10 * GIB]))
    report = quick.run_quick(_where(tmp_path), WorkspaceSeat(), tmp_path / "out", kinds=["memo", "depo_outline"],
                             guard=disk.Guard((tmp_path,)))  # fmt: skip
    assert started == []
    assert {k["verdict"] for k in report["kinds"].values()} == {"not_run:disk_low"}
    assert report["ended"] == "disk_low"


def _snap(root: Path, name: str, size: int, age_s: float) -> Path:
    p = root / name
    (p / "files").mkdir(parents=True)
    (p / "files" / "blob").write_bytes(b"x" * size)
    when = time.time() - age_s
    os.utime(p, (when, when))
    return p


def test_the_snapshots_cache_evicts_least_recently_used_and_keeps_the_one_in_use(tmp_path: Path) -> None:
    root = tmp_path / "snapshots"
    _snap(root, "inuse", 4000, 400)  # the oldest, but this run replays it
    _snap(root, "old", 4000, 300)
    _snap(root, "mid", 4000, 200)
    _snap(root, "new", 4000, 100)
    got = disk.evict(root, 9000, in_use={"inuse"})
    assert sorted(p.name for p in root.iterdir()) == ["inuse", "new"]
    assert got["evicted"] == 2 and got["kept_bytes"] <= 9000


def test_a_build_under_way_is_never_evicted_and_a_stale_one_is(tmp_path: Path) -> None:
    root = tmp_path / "snapshots"
    _snap(root, ".build-busy", 4000, 60)
    _snap(root, ".build-stale", 4000, disk.BUSY_BUILD_S + 60)
    _snap(root, "kept", 100, 10)
    disk.evict(root, 0, in_use={"kept"})
    assert sorted(p.name for p in root.iterdir()) == [".build-busy", "kept"]


def test_a_served_snapshot_becomes_the_most_recently_used(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from workrunner_adapters import readiness_snapshot as snapshot

    cfg = snapshot.SnapConfig(tmp_path / "snapshots", 60.0)
    s = JOBS[0]
    final = cfg.root / snapshot.key_of(s)
    final.mkdir(parents=True)
    (final / snapshot.MANIFEST).write_text(f'{{"format": {snapshot.FORMAT}, "built_at": {int(time.time())}}}')
    os.utime(final, (1.0, 1.0))
    monkeypatch.setattr(snapshot, "bounded", lambda *a: {"outcome": "reached_filing"})
    snapshot.replayed(lambda *a: {}, s, tmp_path / "where", object(), 60.0, tmp_path / "none", cfg)
    assert final.stat().st_mtime > time.time() - 60
    shutil.rmtree(cfg.root)
