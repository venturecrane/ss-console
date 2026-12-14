"""A snapshot build cut at its limit keeps what it measured (readiness_snapshot ``build_facts``). Invented ids and bytes.

WHY (2026-12-14): the sweep's top tool fault was ``snapshot_timeout:pull_matter`` on five kinds, and nothing was left
to tell a slow pull from a hung one: the build's scratch, its seat-ops.log and the pull's own log with it, is removed
when the build fails. Now the failed build's row carries each seat op's seconds (an open call with how long it had
run) and how far the matter's pull got, counts only.
"""

from __future__ import annotations

import json
import time
from pathlib import Path
from typing import Any

from workrunner_adapters import readiness_bound, readiness_snapshot
from workrunner_adapters.readiness_bound import Timed
from workrunner_adapters.readiness_finder import Saved


def slow_pull(s: Saved, where: Path, seat: Any, timeout_s: float, lane_data: Path, snap: Any = None) -> dict[str, Any]:
    """A replay whose matter pull fetches two files, then waits on a third past the build's limit."""
    timed = Timed(lambda op, args: {"ok": True}, where)
    timed("library", {})
    timed._line(f"start pull_matter {time.time():.0f}")
    pull = where / "home" / s.job_id / "inputs" / ".pull"
    (pull / "raw").mkdir(parents=True)
    for n, data in ((1, b"%PDF one"), (2, b"%PDF two!")):
        (pull / "raw" / f"f{n}.pdf").write_bytes(data)
        with (pull / "pulled.jsonl").open("a") as log:
            log.write(json.dumps({"id": f"f{n}", "ok": True}) + "\n")
    with (pull / "pulled.jsonl").open("a") as log:
        log.write(json.dumps({"id": "f3", "ok": False}) + "\n")
    time.sleep(30)
    return {"ending": "finished"}


def test_a_build_cut_mid_pull_keeps_its_seconds_and_how_far_the_pull_got(tmp_path: Path, monkeypatch: Any) -> None:
    monkeypatch.setattr(readiness_bound, "GRACE_S", 0.0)
    cfg = readiness_snapshot.SnapConfig(root=tmp_path / "snaps", build_timeout_s=1.5)
    s = Saved("01JPULL", "memo", "seat_ledger", False, 0.0, lane="drafting")
    got = readiness_snapshot.replayed(slow_pull, s, tmp_path / "where", None, 60.0, tmp_path / "lane", cfg)
    assert got["code"] == "snapshot_timeout:pull_matter", got
    ops = got["seat_ops"]
    assert ops["library"]["calls"] == 1 and ops["pull_matter"]["open"] == 1
    assert 1.0 <= ops["pull_matter"]["open_s"] <= 30.0  # how long the cut call had run
    assert got["snapshot"]["pull"] == {
        "files_tried": 3,
        "files_ok": 2,
        "files_failed": 1,
        "mint_failed": 0,
        "bytes": 17,
    }
    assert got["snapshot"]["build_timeout_s"] == 1.5 and got["snapshot"]["state"] == "build_failed"
    assert not list((tmp_path / "snaps").iterdir())  # still nothing partial kept


def test_a_start_line_without_a_date_still_reads_open(tmp_path: Path) -> None:
    (tmp_path / readiness_bound.SEAT_OPS).write_text("start pull_matter\n")  # a log from before the date
    ops = readiness_bound.seat_ops(tmp_path)
    assert ops["pull_matter"]["open"] == 1 and "open_s" not in ops["pull_matter"]
    assert readiness_snapshot.pull_facts(tmp_path) == {}


def test_a_failed_builds_seat_calls_are_summed_codes_only(tmp_path: Path) -> None:
    """The pull's seat calls, noted beside the matter it lays out (jobs/seat.py ``note_call``): by op and ending, the
    statuses Smokeball gave, the slowest HTTP call and the slowest seat call."""
    log = tmp_path / "home" / "01JX" / "inputs" / "seat-calls.jsonl"
    log.parent.mkdir(parents=True)
    rows = [
        {"op": "list", "s": 2.1, "end": "ok", "http_codes": {"200": 2}, "http": [{"c": "200", "s": 0.9}]},
        {"op": "mint", "s": 270.0, "end": "timeout_seat", "http_codes": {"200": 1, "429": 5},
         "http": [{"c": "429", "s": 0.3}, {"c": "200", "s": 41.5}]},
    ]  # fmt: skip
    log.write_text("".join(json.dumps(r) + "\n" for r in rows))
    got = readiness_snapshot.seat_call_facts(tmp_path)
    assert got == {"calls": {"list:ok": 1, "mint:timeout_seat": 1}, "http_codes": {"200": 3, "429": 5},
                   "slowest_http_s": 41.5, "slowest_call_s": 270.0}  # fmt: skip
    assert readiness_snapshot.build_facts({}, tmp_path)["seat_calls"] == got
