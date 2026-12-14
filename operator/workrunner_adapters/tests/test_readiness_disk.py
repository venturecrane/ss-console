"""The readiness sweep cannot fill the workspace's disk (readiness_disk.py; the 2026-12-14 quick run filled it).

Every job and folder here is invented; the free space is a monkeypatched ``shutil.disk_usage``, never this
machine's. The variations: a floor set by its percent on a large filesystem and by its GiB on a small one; a
replay that lays out nested inputs, delivered and examples folders and runner state; a replay that raises
after laying out; a disk that crosses the floor between the first and second replay of a kind, and between
kinds; a snapshots cache over its cap whose oldest snapshot is the one this run uses.
"""

from __future__ import annotations

import json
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


def _key(tag: str) -> str:
    return (tag.encode().hex() + "0" * 32)[:32]


def _snap(root: Path, name: str, size: int, age_s: float, manifest: bool = True) -> Path:
    """A snapshot as the builder leaves it (a key-named folder holding its manifest), or, without ``manifest``,
    any other folder of that size and age."""
    p = root / name
    (p / "files").mkdir(parents=True)
    (p / "files" / "blob").write_bytes(b"x" * size)
    if manifest:
        (p / disk.SNAPSHOT_MANIFEST).write_text(json.dumps({"format": 2, "key": name}))
    when = time.time() - age_s
    os.utime(p, (when, when))
    return p


def test_the_snapshots_cache_evicts_least_recently_used_and_keeps_the_one_in_use(tmp_path: Path) -> None:
    root = tmp_path / "snapshots"
    inuse, old, mid, new = _key("inuse"), _key("old"), _key("mid"), _key("new")
    _snap(root, inuse, 4000, 400)  # the oldest, but this run replays it
    _snap(root, old, 4000, 300)
    _snap(root, mid, 4000, 200)
    _snap(root, new, 4000, 100)
    got = disk.evict(root, 9000, in_use={inuse})
    assert sorted(p.name for p in root.iterdir()) == sorted([inuse, new])
    assert got["evicted"] == 2 and got["kept_bytes"] <= 9000


def test_the_manifest_name_is_the_one_the_builder_writes() -> None:
    from workrunner_adapters import readiness_snapshot as snapshot

    assert disk.SNAPSHOT_MANIFEST == snapshot.MANIFEST


def test_a_folder_that_is_not_provably_a_snapshot_is_skipped_never_deleted(tmp_path: Path) -> None:
    root = tmp_path / "snapshots"
    _snap(root, _key("nomanifest"), 4000, 900, manifest=False)  # a key's shape, no manifest
    _snap(root, "notakey", 4000, 900)  # a manifest, not a key's name
    wrong = _snap(root, _key("wrongkey"), 4000, 900, manifest=False)
    (wrong / disk.SNAPSHOT_MANIFEST).write_text(json.dumps({"key": _key("other")}))  # names another key
    _snap(root, ".build-0123456789ab-x", 4000, 99999, manifest=False)  # a build under way, or left behind
    real = _snap(root, _key("real"), 4000, 10)
    got = disk.evict(root, 0, in_use=set())
    assert got["skipped_not_snapshot"] == 4 and got["evicted"] == 1
    assert not real.exists() and len(list(root.iterdir())) == 4


def _fake_home(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """The reviewer's case: a home folder whose live folders are older than anything, given as the snapshots root."""
    home = tmp_path / "home"
    for name in ("workrunner/01JLIVEJOB/inputs", "work/fake-firm", "archive", "cases", "inbox", "outbox"):
        (home / name).mkdir(parents=True)
        (home / name / "kept.txt").write_text("live")
        os.utime(home / name.split("/")[0], (1.0, 1.0))
    monkeypatch.setenv("HOME", str(home))
    return home


def test_a_home_folder_given_as_the_snapshots_root_loses_nothing(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    home = _fake_home(tmp_path, monkeypatch)
    before = sorted(str(p.relative_to(home)) for p in home.rglob("*"))
    got = disk.evict(home, 0, in_use=set())
    assert got["evicted"] == 0 and got["skipped_not_snapshot"] == 6
    assert sorted(str(p.relative_to(home)) for p in home.rglob("*")) == before


@pytest.mark.parametrize(
    ("out", "snaps", "code"),
    [
        ("{tmp}/out", "{home}", "root_is_home_or_above"),
        ("{tmp}/out", "{tmp}", "root_is_home_or_above"),  # an ancestor of the home folder
        ("{tmp}/out", "/", "root_is_home_or_above"),
        ("{home}", "{tmp}/snaps", "root_is_home_or_above"),
        ("{tmp}/out", "{home}/workrunner", "root_holds_live_folder:workrunner"),
        ("{home}/cases", "{tmp}/snaps", "root_holds_live_folder:cases"),
        ("{tmp}/out", "{home}/work/fake-firm/snaps", "root_inside_live_folder:work"),
        ("{home}/workrunner/01JLIVEJOB/out", "{tmp}/snaps", "root_inside_live_folder:workrunner"),
        ("{tmp}/out", "{home}/.venvs/tools/x", "root_inside_live_folder:.venvs"),
        ("{tmp}/repo/operator/runners/jobs", "{tmp}/snaps", "root_holds_live_folder:.venv"),  # the live jobs venv
        ("{tmp}/snaps/out", "{tmp}/snaps", "snapshots_root_holds_out"),
        ("{tmp}/out", "{tmp}/out/snaps", "out_holds_snapshots_root"),
    ],
)
def test_a_root_on_the_firms_live_work_is_refused_at_config(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: Any, out: str, snaps: str, code: str
) -> None:
    home = _fake_home(tmp_path, monkeypatch)
    before = sorted(str(p.relative_to(home)) for p in home.rglob("*"))
    seats: list[Any] = []
    fill = {"tmp": str(tmp_path), "home": str(home)}
    with pytest.raises(SystemExit) as ended:
        readiness_sweep.main(["--firm", "no-such-firm", "--out", out.format(**fill), "--repo", str(tmp_path / "repo"),
                              "--snapshots-dir", snaps.format(**fill)], seat_of=lambda *a: seats.append(a))  # fmt: skip
    assert ended.value.code == disk.EXIT_REFUSED == 2
    assert code in capsys.readouterr().out
    assert seats == [] and sorted(str(p.relative_to(home)) for p in home.rglob("*")) == before


def _planted(root: Path) -> Path:
    """A snapshots root holding a live-looking job home (a fake ``workrunner``) with a planted manifest that
    names its own folder, the oldest entry there."""
    live = root / "workrunner"
    (live / "01JLIVEJOB" / "inputs").mkdir(parents=True)
    (live / "01JLIVEJOB" / "inputs" / "kept.pdf").write_bytes(b"x" * 4000)
    (live / disk.SNAPSHOT_MANIFEST).write_text(json.dumps({"format": 2, "key": "workrunner"}))
    os.utime(live, (1.0, 1.0))
    return live


def test_a_live_looking_folder_with_a_planted_manifest_is_never_deleted(tmp_path: Path) -> None:
    root = tmp_path / "snaps"
    live = _planted(root)
    real = _snap(root, _key("real"), 100, 10)
    got = disk.evict(root, 0, in_use=set())
    assert (live / "01JLIVEJOB" / "inputs" / "kept.pdf").exists() and not real.exists()
    assert got["skipped_not_snapshot"] == 1 and got["evicted"] == 1


def test_the_same_folder_inside_a_fake_work_folder_is_refused(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: Any
) -> None:
    home = _fake_home(tmp_path, monkeypatch)
    root = home / "work" / "fake-firm" / "snaps"
    live = _planted(root)
    seats: list[Any] = []
    with pytest.raises(SystemExit) as ended:
        readiness_sweep.main(["--firm", "no-such-firm", "--out", str(tmp_path / "out"), "--repo", str(tmp_path / "repo"),
                              "--snapshots-dir", str(root)], seat_of=lambda *a: seats.append(a))  # fmt: skip
    assert ended.value.code == disk.EXIT_REFUSED
    assert "root_inside_live_folder:work" in capsys.readouterr().out
    assert seats == [] and (live / "01JLIVEJOB" / "inputs" / "kept.pdf").exists()


def test_a_second_concurrent_sweep_exits_busy(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: Any) -> None:
    monkeypatch.setattr(disk.shutil, "disk_usage", Disk(1000 * GIB, [900 * GIB]))
    snaps = tmp_path / "snaps"
    held = disk.run_lock(snaps)  # the first sweep, still running
    assert held is not None
    seats: list[Any] = []
    try:
        code = readiness_sweep.main(["--firm", "no-such-firm", "--out", str(tmp_path / "out"), "--repo",
                                     str(tmp_path / "repo"), "--snapshots-dir", str(snaps)],
                                    seat_of=lambda *a: seats.append(a))  # fmt: skip
    finally:
        os.close(held)
    assert code == disk.EXIT_BUSY and seats == []
    assert "READINESS busy" in capsys.readouterr().out
    again = disk.run_lock(snaps)  # released with the first: the next sweep may run
    assert again is not None
    os.close(again)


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
