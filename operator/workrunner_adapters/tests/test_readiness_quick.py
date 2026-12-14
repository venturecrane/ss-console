"""The readiness sweep's quick pass (readiness_quick.py) on invented requests: one replay per kind, the newest
replayable one; several kinds at once, each in its own process, the report rewritten as each kind ends; and a
kind whose child crashes recorded as crashed while the others finish."""

from __future__ import annotations

import json
import time
from pathlib import Path
from typing import Any

from workrunner_adapters import readiness_quick as quick
from workrunner_adapters.readiness_finder import Saved
from workrunner_adapters.tests.test_readiness_sweep import WorkspaceSeat, _where


def test_the_quick_pass_picks_one_per_kind_the_newest_replayable() -> None:
    requests = [
        Saved("01JA", "memo", "workspace_home", False, 100.0),
        Saved("01JB", "memo", "workspace_home", True, 200.0),  # the newest saved one
        Saved("01JC", "memo", "seat_ledger", False, 0.0, lane="drafting"),
        Saved("01JD", "chronology", "seat_ledger", False, 0.0, lane="medchron"),  # its envelope is never rebuilt
        Saved("01JE", "depo_outline", "seat_ledger", False, 0.0, lane="drafting"),
        Saved("01JF", "depo_outline", "seat_ledger", False, 0.0, lane="drafting"),
    ]
    assert [s.job_id for s in quick.quick_pick(requests, "memo")] == ["01JB"]
    assert quick.quick_pick(requests, "chronology") == []
    assert [s.job_id for s in quick.quick_pick(requests, "depo_outline")] == ["01JF"]


KINDS = ["discovery_response", "mediation_brief", "memo", "depo_outline"]


def test_kinds_run_n_at_once_the_report_is_rewritten_as_each_ends_and_a_crash_stops_none(
    tmp_path: Path, monkeypatch: Any
) -> None:
    times = tmp_path / "times"
    times.mkdir()
    out = tmp_path / "out"

    def fake_kind(kind: str, head: dict[str, Any], picks: list[Saved], *_rest: Any) -> dict[str, Any]:
        began = time.monotonic()
        seen = json.loads((out / "readiness.json").read_text(encoding="utf-8"))["kinds"]
        done = sorted(k for k, v in seen.items() if v["verdict"] not in ("in_progress",))
        time.sleep(0.6)
        (times / kind).write_text(json.dumps({"began": began, "ended": time.monotonic(), "saw_done": done}))
        if kind == "mediation_brief":
            raise KeyError("a defect in one kind")
        return {**head, **quick.EMPTY, "verdict": "reached_filing", "picked": [s.job_id for s in picks]}

    monkeypatch.setattr(quick, "quick_kind", fake_kind)
    report = quick.run_quick(_where(tmp_path), WorkspaceSeat(), out, kinds=KINDS, parallel=2, timeout_s=60.0)

    kinds = report["kinds"]
    assert kinds["mediation_brief"]["verdict"] == "crashed"
    assert [k.split(" at ")[0] for k in kinds["mediation_brief"]["crashed_by"]] == ["KeyError"]  # class, no words
    assert [kinds[k]["verdict"] for k in ("discovery_response", "memo", "depo_outline")] == ["reached_filing"] * 3
    assert report["mode"] == "quick" and report["complete"] is True

    spans = {k: json.loads((times / k).read_text()) for k in KINDS}
    most = max(sum(1 for o in spans.values() if o["began"] < s["ended"] and s["began"] < o["ended"])
               for s in spans.values())  # fmt: skip
    assert most == 2, spans  # two at once, never more
    later = sorted(spans, key=lambda k: spans[k]["began"])[2:]
    assert all(spans[k]["saw_done"] for k in later), spans  # a slot opens only after a kind's result is written

    written = json.loads((out / "readiness.json").read_text(encoding="utf-8"))
    assert written["kinds"].keys() == set(KINDS) and written["complete"] is True
    assert kinds["memo"]["picked"] == ["01JMEMOMEMOMEMOMEMOMEMOMEM"]  # the seat's own kept memo, one replay


def test_a_quick_pass_replays_through_the_real_replay_from_a_snapshot(tmp_path: Path) -> None:
    from workrunner_adapters.readiness_snapshot import SnapConfig

    snaps = SnapConfig(tmp_path / "snapshots", 300.0)
    report = quick.run_quick(_where(tmp_path), WorkspaceSeat(), tmp_path / "out", kinds=["memo", "depo_outline"],
                             timeout_s=300.0, snaps=snaps)  # fmt: skip
    memo = report["kinds"]["memo"]
    assert memo["counts"]["replayed"] == 1 and memo["replays"][0]["snapshot"]["state"] == "built", memo
    assert memo["replays"][0]["seat_ops"] == {}  # every seat read came from the snapshot
    assert report["kinds"]["depo_outline"]["verdict"] == "never_requested"
    assert "gates" in memo and len(list(snaps.root.iterdir())) == 1
