"""The readiness sweep (workrunner_adapters/readiness_sweep.py) on a litigation status list, at $0.

A fake workspace holds one saved litigation request: its home with its kept envelope and, for the sweep that
reaches filing, the job dir of a past run of the list with its saved reads. The sweep replays it through the
dry sitting (litigation_dry.py doors: the dry seat backend, the stub model client) on the REAL broker and lane
of test_litigation_dry_sitting.py, with a seat that refuses any write and no network. ``delivered`` counts as
reached filing; with no saved reads the list holds on its own gates and counts as stopped by its
``could_not:<stage>``. The workspace's own lane data is copied once into the sweep's scratch, never written: the
replay's job reads from that copy while the run is under way, and the copy is gone once the run ends, as is each
replay's laid-out scratch once its row is had (readiness_disk ``prune_replay``).

Every name, id and value here is invented."""

from __future__ import annotations

import json
import shutil
import sys
from pathlib import Path
from typing import Any


sys.path.insert(0, str(Path(__file__).resolve().parents[3]))

from test_litigation_dry_sitting import (
    _child,
    _past_run,
    _quick_readback,  # noqa: F401 - pytest finds the imported fixture by name
    _ReadOnlySeat,
    _real_data,
    _tenant,
    _tree,
    _with_run,
    no_network,  # noqa: F401 - pytest finds the imported fixture by name
)
from test_litigation_workspace import _waiting, seat  # noqa: F401 - pytest finds the imported fixture by name

from tasks.litigation import manifest
from workrunner_adapters import litigation_sitting as ls
from workrunner_adapters import readiness_disk, readiness_sweep

KIND = "litigation_status"


def _workspace(tmp_path: Path, lane: Any, jid: str, past: Path | None) -> readiness_sweep.Where:
    """The workspace: the lane's own data, and the saved request's home (its kept envelope, a past run's job dir)."""
    root = _real_data(tmp_path).parent  # tmp/workspace, holding litigation-data
    home = root / jid
    home.mkdir()
    (home / ls.ENVELOPE).write_text((lane.queue / f"{jid}.json").read_text())
    if past is not None:
        shutil.copytree(past / ls.JOB, home / ls.JOB)
    ws = {"workspaces": {"fake-firm": {"seat_app": "hermes-fake-firm", "workrunner": {"enabled_kinds": [KIND]}}}}
    (tmp_path / "workspaces.json").write_text(json.dumps(ws))
    return readiness_sweep.Where("fake-firm", tmp_path / "repo", root, tmp_path / "cases", tmp_path / "logs",
                                 tmp_path / "secrets", workspaces=tmp_path / "workspaces.json")  # fmt: skip


def _recording(run_child: Any, seen: dict[str, str], out: Path, log: Path) -> Any:
    """``run_child`` that also writes, from inside the replay (its own process), whether the sweep's scratch copy
    of the lane's data was there and which data folder the job was given to read."""

    def recorded(*a: Any, **k: Any) -> Any:
        got = run_child(*a, **k)
        log.write_text(json.dumps({"lane_copy": (out / "lane-data" / ls.DATA).is_dir(),
                                   "data_read": seen.get(manifest.DATA_ENV, "")}))  # fmt: skip
        return got

    return recorded


def _keeping_filed(monkeypatch, kept: list[list[str]]) -> None:
    """Each replay's filings listed just before its scratch is removed (the sweep's own ``prune_replay``)."""
    real = readiness_disk.prune_replay

    def prune(where: Path) -> None:
        filed = where / "filed"
        kept.append(sorted(p.name for p in filed.iterdir()) if filed.is_dir() else [])
        real(where)

    monkeypatch.setattr(readiness_disk, "prune_replay", prune)


def _sweep(seat, tmp_path, monkeypatch, pricing_path, *, with_reads: bool) -> tuple[dict[str, Any], Path, Path]:
    broker, work_kind, _db = seat
    jid = _waiting(seat)
    before = broker.litigation._db.read(jid)
    past = _past_run(tmp_path, pricing_path) if with_reads else None
    w = _workspace(tmp_path, work_kind, jid, past)
    data = w.home / ls.DATA
    tree = _tree(data)
    out = tmp_path / "out"
    seen: dict[str, str] = {}
    log = tmp_path / "replay-saw.json"
    child = _with_run(_child(_tenant(), pricing_path, out, monkeypatch, seen))
    monkeypatch.setattr(ls, "run_child", _recording(child, seen, out, log))
    filed: list[list[str]] = []
    _keeping_filed(monkeypatch, filed)
    report = readiness_sweep.run(w, _ReadOnlySeat(work_kind), out, timeout_s=300.0)
    assert broker.litigation._db.read(jid) == before, "the ledger row never moved"
    assert _tree(data) == tree, "the workspace's own lane data was copied, never written"
    saw = json.loads(log.read_text())
    assert saw["lane_copy"] is True  # the copy the replays take from was in the sweep's scratch during the run
    read = Path(saw["data_read"]).resolve()
    assert read.is_relative_to(out.resolve()) and not read.is_relative_to(data.resolve())  # never the workspace's
    assert not (out / "lane-data").exists()  # and gone once the run ended
    assert not [p for p in (out / "replays" / KIND / "01").iterdir() if p.is_dir()]  # its laid-out scratch too
    report["kinds"][KIND]["filed_before_prune"] = filed
    return report["kinds"][KIND], out, data


def test_a_saved_litigation_request_with_its_reads_reaches_filing(
    seat, tmp_path, monkeypatch, pricing_path, no_network
) -> None:
    got, out, _data = _sweep(seat, tmp_path, monkeypatch, pricing_path, with_reads=True)
    assert got["counts"] == {"replayed": 1, "reached_filing": 1}, got
    assert got["verdict"] == "reached_filing" and got["replays"][0]["outcome"] == "reached_filing"
    assert got["filed_before_prune"] and got["filed_before_prune"][0]  # it filed into its scratch, before the prune
    assert no_network == []


def test_a_saved_litigation_request_with_no_reads_stops_at_its_stage(
    seat, tmp_path, monkeypatch, pricing_path, no_network
) -> None:
    got, out, _data = _sweep(seat, tmp_path, monkeypatch, pricing_path, with_reads=False)
    assert got["counts"] == {"replayed": 1, "stopped": 1}, got
    ((code, n),) = got["stopped_by_code"].items()
    assert n == 1 and code.startswith("could_not:") and got["verdict"] == "stopped"
    assert got["filed_before_prune"] == [[]]  # nothing filed into its scratch
    assert no_network == []
