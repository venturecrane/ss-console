"""The readiness sweep (workrunner_adapters/readiness_sweep.py) on a litigation status list, at $0.

A fake workspace holds one saved litigation request: its home with its kept envelope and, for the sweep that
reaches filing, the job dir of a past run of the list with its saved reads. The sweep replays it through the
dry sitting (litigation_dry.py doors: the dry seat backend, the stub model client) on the REAL broker and lane
of test_litigation_dry_sitting.py, with a seat that refuses any write and no network. ``delivered`` counts as
reached filing; with no saved reads the list holds on its own gates and counts as stopped by its
``could_not:<stage>``. The workspace's own lane data is copied once into the sweep's scratch, never written.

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

from workrunner_adapters import litigation_sitting as ls
from workrunner_adapters import readiness_sweep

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


def _sweep(seat, tmp_path, monkeypatch, pricing_path, *, with_reads: bool) -> tuple[dict[str, Any], Path, Path]:
    broker, lane, _db = seat
    jid = _waiting(seat)
    before = broker.litigation._db.read(jid)
    past = _past_run(tmp_path, pricing_path) if with_reads else None
    w = _workspace(tmp_path, lane, jid, past)
    data = w.home / ls.DATA
    tree = _tree(data)
    out = tmp_path / "out"
    monkeypatch.setattr(ls, "run_child", _with_run(_child(_tenant(), pricing_path, out, monkeypatch, {})))
    report = readiness_sweep.run(w, _ReadOnlySeat(lane), out, timeout_s=300.0)
    assert broker.litigation._db.read(jid) == before, "the ledger row never moved"
    assert _tree(data) == tree, "the workspace's own lane data was copied, never written"
    assert (out / "lane-data" / ls.DATA).is_dir()  # the copy the replays take from, in the sweep's scratch
    return report["kinds"][KIND], out, data


def test_a_saved_litigation_request_with_its_reads_reaches_filing(
    seat, tmp_path, monkeypatch, pricing_path, no_network
) -> None:
    got, out, _data = _sweep(seat, tmp_path, monkeypatch, pricing_path, with_reads=True)
    assert got["counts"] == {"replayed": 1, "reached_filing": 1}, got
    assert got["verdict"] == "reached_filing" and got["replays"][0]["outcome"] == "reached_filing"
    assert any((out / "replays" / KIND / "01" / "filed").iterdir())
    assert no_network == []


def test_a_saved_litigation_request_with_no_reads_stops_at_its_stage(
    seat, tmp_path, monkeypatch, pricing_path, no_network
) -> None:
    got, out, _data = _sweep(seat, tmp_path, monkeypatch, pricing_path, with_reads=False)
    assert got["counts"] == {"replayed": 1, "stopped": 1}, got
    ((code, n),) = got["stopped_by_code"].items()
    assert n == 1 and code.startswith("could_not:") and got["verdict"] == "stopped"
    assert not (out / "replays" / KIND / "01" / "filed").exists()
    assert no_network == []
