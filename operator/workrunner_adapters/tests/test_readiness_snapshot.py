"""A replayed job's seat inputs laid out once into a kept snapshot (readiness_snapshot.py), on invented jobs.

The real replay (readiness_sweep ``replay_one``, the dry sitting on the stub) of a chronology only the seat keeps
(test_readiness_sweep ``WorkspaceSeat``) is snapshotted once and replayed from it: the second replay makes no
seat read but the fresh reads of the request's words (its timing log, readiness_bound ``Timed``, holds no other,
and the seat's own call log moves by no other). A changed key rebuilds; a build whose seat read could not reach the seat, or raised, leaves no snapshot
and ends ``snapshot_<code>``. A doorway's unit tests use a small invented replay: a read today's code adds is
answered by one rebuild, and a write never passes.
"""

from __future__ import annotations

from dataclasses import replace
from pathlib import Path
from typing import Any

import pytest

from workrunner_adapters import readiness_snapshot as snapshot
from workrunner_adapters import readiness_sweep
from workrunner_adapters.readiness_bound import SEAT_OPS, Timed
from workrunner_adapters.readiness_disk import PULLS
from workrunner_adapters.readiness_finder import Saved
from workrunner_adapters.seat_kept import REQUEST_WORD_READS
from workrunner_adapters.tests.test_readiness_sweep import CHRON, KEPT, WorkspaceSeat, stand_in  # noqa: F401 - the fixture this file's tests ask for by name

REQUEST = Saved(KEPT, CHRON, "seat_envelope", False, 0.0)


class CountingSeat(WorkspaceSeat):
    """The fake seat, each call it answers written to a log a forked replay child shares with the test."""

    def __init__(self, log: Path, refuse: dict[str, str] | None = None, crash: str | None = None) -> None:
        super().__init__(crash=crash)
        self.log, self.refuse = log, refuse or {}

    def __call__(self, op: str, args: dict[str, Any]) -> dict[str, Any]:
        with self.log.open("a", encoding="utf-8") as f:
            f.write(op + "\n")
        if op in self.refuse:
            return {"ok": False, "error": self.refuse[op]}
        return super().__call__(op, args)


def _calls(log: Path) -> list[str]:
    return log.read_text(encoding="utf-8").split() if log.is_file() else []


def _seat_reads(where: Path) -> list[str]:
    """The seat reads a replay made, from its own timing log (readiness_bound ``Timed``)."""
    log = where / SEAT_OPS
    return (
        [line for line in log.read_text(encoding="utf-8").splitlines() if line.startswith("start")]
        if log.is_file()
        else []
    )


def _replay(s: Saved, where: Path, seat: Any, cfg: snapshot.SnapConfig) -> dict[str, Any]:
    return snapshot.replayed(readiness_sweep.replay_one, s, where, seat, 300.0, where.parent / "no-lane-data", cfg)


def _snapshots(cfg: snapshot.SnapConfig) -> list[str]:
    """The snapshots root's entries but the matter pulls' caches (pull_cache.py), which a build keeps on purpose."""
    return sorted(p.name for p in cfg.root.iterdir() if p.name != PULLS) if cfg.root.is_dir() else []


@pytest.mark.usefixtures("stand_in")
def test_a_second_replay_reads_the_snapshot_and_makes_no_seat_read(tmp_path: Path) -> None:
    """No seat read but those whose answer carries the request's words (seat_kept ``REQUEST_WORD_READS``: here the
    queued envelope), which every replay reads fresh and no snapshot keeps (test_readiness_snapshot_words.py)."""
    cfg = snapshot.SnapConfig(tmp_path / "snapshots", 300.0)
    log = tmp_path / "seat-calls.log"
    seat = CountingSeat(log)
    first = _replay(REQUEST, tmp_path / "out" / "01", seat, cfg)
    assert first["snapshot"]["state"] == "built", first
    built_calls = _calls(log)
    assert "chron_envelope" in built_calls and "pull_matter" in built_calls  # the build read the seat, once
    assert _snapshots(cfg) == [snapshot.key_of(REQUEST)]
    assert _kept_reads(tmp_path / "out" / "01") == []  # even the first replay served from the snapshot

    second = _replay(REQUEST, tmp_path / "out" / "02", seat, cfg)
    assert second["snapshot"]["state"] == "kept" and second["snapshot"]["served"] >= 2, second
    assert [c for c in _calls(log)[len(built_calls) :] if c not in REQUEST_WORD_READS] == []  # nothing else read
    assert _kept_reads(tmp_path / "out" / "02") == [] and second["seat_ops"].keys() <= REQUEST_WORD_READS
    assert (second["outcome"], second.get("code")) == (first["outcome"], first.get("code"))
    served = (tmp_path / "out" / "02" / "snapshot-served.log").read_text(encoding="utf-8")
    assert "pull_matter" in served and list((tmp_path / "out" / "02" / "filed").iterdir())  # run on the kept pull


def _kept_reads(where: Path) -> list[str]:
    """The replay's seat reads but the fresh reads of a request's words."""
    return [line for line in _seat_reads(where) if line.split()[1] not in REQUEST_WORD_READS]


@pytest.mark.usefixtures("stand_in")
def test_a_changed_key_rebuilds(tmp_path: Path) -> None:
    cfg = snapshot.SnapConfig(tmp_path / "snapshots", 300.0)
    log = tmp_path / "seat-calls.log"
    _replay(REQUEST, tmp_path / "out" / "01", CountingSeat(log), cfg)
    before = len(_calls(log))
    moved = replace(REQUEST, seat_marker="the seat's record moved")
    assert snapshot.key_of(moved) != snapshot.key_of(REQUEST)
    again = _replay(moved, tmp_path / "out" / "02", CountingSeat(log), cfg)
    assert again["snapshot"]["state"] == "built" and len(_calls(log)) > before
    assert len(_snapshots(cfg)) == 2
    forced = _replay(moved, tmp_path / "out" / "03", CountingSeat(log), replace(cfg, refresh=True))
    assert forced["snapshot"]["state"] == "built"


@pytest.mark.usefixtures("stand_in")
@pytest.mark.parametrize(
    ("seat_args", "code"),
    [
        ({"refuse": {"pull_matter": "seat_unreachable:no answer from the seat"}}, "snapshot_seat_unreachable"),
        ({"crash": KEPT}, "snapshot_raised_KeyError"),
    ],
)
def test_a_failed_build_leaves_no_snapshot_and_names_its_code(tmp_path: Path, seat_args: dict[str, Any],
                                                             code: str) -> None:  # fmt: skip
    cfg = snapshot.SnapConfig(tmp_path / "snapshots", 300.0)
    got = _replay(REQUEST, tmp_path / "out" / "01", CountingSeat(tmp_path / "calls.log", **seat_args), cfg)
    assert (got["outcome"], got["code"]) == ("not_replayable", code), got
    assert _snapshots(cfg) == []  # no snapshot, and no half-built folder left behind


def test_a_partial_pull_is_never_kept() -> None:
    got = {"ok": True, "files": 1, "not_read": [{"name": "x.pdf", "why": "not_downloaded"}]}
    assert snapshot.failure_of("pull_matter", got) == "pull_not_downloaded"
    held = {"ok": True, "files": 1, "not_read": [{"name": "x.pdf", "why": "refused"}]}
    assert snapshot.failure_of("pull_matter", held) == ""  # the seat's own lasting answer: kept as it is


# -- the doorway on an invented replay ----------------------------------------------------------------

#: The reads the invented replay makes, as today's code would: changed between runs by the test.
OPS: list[str] = []


class TinySeat:
    def __init__(self, log: Path) -> None:
        self.log = log

    def __call__(self, op: str, args: dict[str, Any]) -> dict[str, Any]:
        with self.log.open("a", encoding="utf-8") as f:
            f.write(op + "\n")
        if op == "pull_matter":
            (Path(args["dest"]) / "intake.pdf").write_bytes(b"%PDF invented")
        return {"ok": True, "op": op, "dest": args.get("dest", "")}


def tiny_replay(s: Saved, where: Path, seat: Any, timeout_s: float, lane_data: Path,
                snap: tuple[str, str] | None = None) -> dict[str, Any]:  # fmt: skip
    assert snap is not None
    door = snapshot.Door(Timed(seat, where), where, Path(snap[1]), snap[0])
    (where / "inputs").mkdir(parents=True, exist_ok=True)
    answers = [door(op, {"matter_id": "m-1", "dest": str(where / "inputs")}) for op in OPS]
    ok = all(a.get("ok") and a.get("dest") == str(where / "inputs") for a in answers)
    ok = ok and (where / "inputs" / "intake.pdf").is_file()
    return {"outcome": "reached_filing" if ok else "stopped", "code": "" if ok else "bad_answer"}


def test_a_read_todays_code_adds_is_answered_by_one_rebuild(tmp_path: Path) -> None:
    cfg = snapshot.SnapConfig(tmp_path / "snapshots", 60.0)
    seat = TinySeat(tmp_path / "calls.log")
    s = Saved("01JINVENTEDINVENTEDINVENTE", "memo", "seat_envelope", False, 0.0)
    OPS[:] = ["pull_matter", "library"]
    first = snapshot.replayed(tiny_replay, s, tmp_path / "out" / "01", seat, 60.0, tmp_path, cfg)
    assert first["outcome"] == "reached_filing" and first["snapshot"]["state"] == "built", first
    OPS[:] = ["pull_matter", "library", "voice"]  # today's code reads one thing more
    second = snapshot.replayed(tiny_replay, s, tmp_path / "out" / "02", seat, 60.0, tmp_path, cfg)
    assert second["outcome"] == "reached_filing" and second["snapshot"]["state"] == "built", second
    assert _calls(tmp_path / "calls.log").count("voice") == 1
    third = snapshot.replayed(tiny_replay, s, tmp_path / "out" / "03", seat, 60.0, tmp_path, cfg)
    assert third["snapshot"] == {"key": snapshot.key_of(s)[:12], "state": "kept", "served": 3}


def test_the_doorway_never_passes_a_write(tmp_path: Path) -> None:
    seat = TinySeat(tmp_path / "calls.log")
    door = snapshot.Door(seat, tmp_path / "root", tmp_path / "snap", "record")
    (tmp_path / "snap").mkdir()
    assert door("file", {"matter_id": "m-1", "name": "x.docx", "path": "/x"}) == {
        "ok": False,
        "error": "snapshot_write_refused",
    }
    assert door("demand_deliver", {"job": "j", "record": {}, "confirm": "abc"})["error"] == "snapshot_write_refused"
    assert not (tmp_path / "calls.log").exists()


def test_snapshots_are_never_kept_under_the_repo(tmp_path: Path) -> None:
    repo = Path(__file__).resolve().parents[3]
    a = readiness_sweep.build_parser().parse_args(
        ["--firm", "f", "--out", str(tmp_path), "--snapshots-dir", str(repo / "snapshots")]
    )
    with pytest.raises(SystemExit):
        readiness_sweep.snap_config(a, repo)
    a = readiness_sweep.build_parser().parse_args(["--firm", "f", "--out", str(tmp_path)])
    assert readiness_sweep.snap_config(a, repo).root == Path.home() / "readiness" / "snapshots"
