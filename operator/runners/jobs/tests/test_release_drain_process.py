"""A release pauses a running job and the job resumes with nothing paid twice:
the whole path as processes, not as a fake child.

The REAL lane (its own ``build_lane``), the REAL broker on a unix socket, the
real ``child.run_child`` spawning a real process that runs the real
``jobs.__main__`` with the lane's own subcommand (``release_drain_child.py``,
built on the host matrix's child). What is faked, and only this: the work
before the verdict is a four-stage walk whose two paid calls are lines in a
file (no model, no cost), and the verdict is the host matrix's delivered
verdict built by the lane's own verdict class.

Each case: a job runs; while it runs the quiesce marker gains ``drain`` naming
the lane's own fingerprint, either between two stages or while a paid call is
in flight; the lane asks the child to pause, the child exits 76 at its next
checkpoint, the job stays claimed with no failed or held row, the heartbeat
lists it, and nothing starts while the marker stands. Then either the marker
clears and the same daemon resumes it, or the daemon is replaced and a fresh
one resumes it at boot; either way the job is delivered and each paid call
happened exactly once. A marker naming another fingerprint never asks.
"""

from __future__ import annotations

import json
import sqlite3
import threading
import time
from pathlib import Path
from typing import Any

import host_matrix_kit
import pytest
from host_matrix_cells import Run
from host_matrix_kit import build_broker, freeze_broker_clock, seed_random, serve
from host_matrix_lanes import remove

from jobs import lane_fingerprint, quiesce, release_drain, stop_request

CHILD = Path(__file__).resolve().parent / "release_drain_child.py"
FP = "c0ffee"
LANES = ("medchron", "drafting")


def _paid(r: Run) -> list[str]:
    p = r.seat.run_dir / "drain-control" / "calls.jsonl"
    if not p.exists():
        return []
    return [json.loads(line)["stage"] for line in p.read_text(encoding="utf-8").splitlines()]


def _daemon_json(r: Run) -> dict[str, Any]:
    (p,) = list(r.seat.run_dir.glob(f"*jobs/{r.job_id}/daemon.json"))
    return json.loads(p.read_text(encoding="utf-8"))


def _bad_rows(r: Run) -> list[str]:
    conn = sqlite3.connect(r.seat.audit_db)
    try:
        rows = conn.execute("SELECT action_type FROM audit_log").fetchall()
    finally:
        conn.close()
    return [a for (a,) in rows if a.endswith(("_FAILED", "_HELD"))]


def _marker(r: Run, fp: str) -> None:
    doc = {"until": r.seat.clock() + 3600, "by": "fleet", "reason": "release", "drain": {r.lane.LANE: fp}}
    (r.seat.run_dir / quiesce.NAME).write_text(json.dumps(doc), encoding="utf-8")


def _steer(r: Run, at: str, stage: str, fp: str) -> threading.Thread:
    """Arm the pause point; when the child reaches it, write the marker, wait
    until the lane has asked the job to pause (or a few seconds, when it must
    not ask), then let the child go on."""
    ctl = r.seat.run_dir / "drain-control"
    ctl.mkdir(exist_ok=True)
    (ctl / "mode.json").write_text(json.dumps({"at": at, "stage": stage}), encoding="utf-8")
    seen: dict[str, Any] = {}

    def run() -> None:
        end = time.monotonic() + 30
        while not (ctl / f"{at}-{stage}").exists() and time.monotonic() < end:
            time.sleep(0.05)
        _marker(r, fp)
        asked = time.monotonic() + (3.0 if fp != FP else 30.0)
        while time.monotonic() < asked:
            if any(r.seat.run_dir.glob(f"*jobs/*/{stop_request.NAME}")):
                seen["asked"] = True
                break
            time.sleep(0.05)
        (ctl / "go").write_text("1")

    t = threading.Thread(target=run, daemon=True)
    t.start()
    t.seen = seen  # type: ignore[attr-defined]
    return t


def _seat(tmp_path: Path, mp: Any, lane: str) -> Run:
    r = Run(tmp_path, mp, lane, "delivered")
    r.setup()
    mp.setattr(host_matrix_kit, "CHILD", CHILD)
    prints = r.seat.root / lane_fingerprint.NAME
    prints.write_text(json.dumps({"medchron": FP, "drafting": FP}), encoding="utf-8")
    mp.setenv(lane_fingerprint.ENV, str(prints))
    r.broker = build_broker(r.seat)
    freeze_broker_clock(mp, r.seat)
    seed_random(mp)
    return r


def _pause(r: Run, at: str, stage: str) -> None:
    """The job runs, the release asks it to pause at ``at``/``stage``: it pauses."""
    r.submit()
    steer = _steer(r, at, stage, FP)
    assert r.lane.tick() == "interrupted"
    steer.join(5)
    assert steer.seen.get("asked")  # type: ignore[attr-defined]
    st = _daemon_json(r)
    assert st["state"] == "running" and st[release_drain.FIELD]["fingerprint"] == FP
    assert not st.get("infra_requeues")
    assert _bad_rows(r) == []
    launched = len(r.launches.rows)
    for _ in range(3):
        r.advance(60)
        assert r.lane.tick() is None
    assert len(r.launches.rows) == launched == 1
    hb = json.loads((r.seat.run_dir / f"{r.lane.HEARTBEAT}.json").read_text(encoding="utf-8"))
    assert hb["paused_for_release"] == [{"job_id": r.job_id, "lane": r.lane.LANE, "fingerprint": FP}]


def _finished(r: Run) -> None:
    st = _daemon_json(r)
    assert st["state"] == "delivered" and not st.get(release_drain.FIELD)
    assert _paid(r) == ["read", "compose"]  # each paid call once, across the pause
    assert len(r.launches.rows) == 2
    assert _bad_rows(r) == []


CASES = [("boundary", "read"), ("inflight", "read"), ("inflight", "compose")]


@pytest.mark.parametrize("lane", LANES)
@pytest.mark.parametrize(("at", "stage"), CASES)
def test_a_paused_job_resumes_in_the_same_daemon_when_the_release_ends(tmp_path, monkeypatch, lane, at, stage):
    r = _seat(tmp_path, monkeypatch, lane)
    try:
        with serve(r.seat, r.broker) as port:
            r.build(port)
            _pause(r, at, stage)
            (r.seat.run_dir / quiesce.NAME).unlink()
            assert r.lane.tick() == "delivered"
            _finished(r)
            r.lane.heartbeat(running=None)
            hb = json.loads((r.seat.run_dir / f"{r.lane.HEARTBEAT}.json").read_text(encoding="utf-8"))
            assert hb["paused_for_release"] == []
    finally:
        remove(r.sock_dir)


@pytest.mark.parametrize("lane", LANES)
def test_a_paused_job_resumes_at_boot_when_the_daemon_is_replaced(tmp_path, monkeypatch, lane):
    r = _seat(tmp_path, monkeypatch, lane)
    try:
        with serve(r.seat, r.broker) as port:
            r.build(port)
            _pause(r, "inflight", "read")
            # The daemon dies while the job is paused; the release ends; a fresh one boots.
            (r.seat.run_dir / quiesce.NAME).unlink()
            r.build(port)
            assert r.lane.tick() == "delivered"
            _finished(r)
    finally:
        remove(r.sock_dir)


@pytest.mark.parametrize("lane", LANES)
def test_a_release_for_another_fingerprint_never_asks_the_job_to_pause(tmp_path, monkeypatch, lane):
    r = _seat(tmp_path, monkeypatch, lane)
    try:
        with serve(r.seat, r.broker) as port:
            r.build(port)
            r.submit()
            steer = _steer(r, "boundary", "read", "beef00")
            assert r.lane.tick() == "delivered"
            steer.join(5)
            assert not steer.seen.get("asked")  # type: ignore[attr-defined]
            assert _paid(r) == ["read", "compose"] and len(r.launches.rows) == 1
            assert not _daemon_json(r).get(release_drain.FIELD)
    finally:
        remove(r.sock_dir)


def _rows(r: Run) -> list[tuple[str, dict[str, Any]]]:
    conn = sqlite3.connect(r.seat.audit_db)
    try:
        rows = conn.execute("SELECT action_type, metadata FROM audit_log ORDER BY rowid").fetchall()
    finally:
        conn.close()
    return [(a, json.loads(md or "{}")) for a, md in rows]


def test_a_drafting_pause_moves_the_triage_clock_so_a_long_job_is_not_called_stuck(tmp_path, monkeypatch):
    """The pause leaves one internal progress row (``DRAFTING_JOB_PROGRESS``,
    which the portal files as an instrument, never firm activity), and the
    hourly triage's stuck rule (``work_health.job_items``) measures from it: a
    job that ran ``run_minutes`` less one minute, then paused, is not stuck ten
    minutes into the pause. FALSIFIER: the same rows without it are stuck."""
    from datetime import datetime, timedelta, timezone

    from bin.lib import work_health

    r = _seat(tmp_path, monkeypatch, "drafting")
    try:
        with serve(r.seat, r.broker) as port:
            r.build(port)
            _pause(r, "boundary", "read")
            rows = _rows(r)
    finally:
        remove(r.sock_dir)
    progress = [md for a, md in rows if a == "DRAFTING_JOB_PROGRESS"]
    assert progress == [{"job_id": r.job_id, "stage": release_drain.PAUSED_STAGE, "progress": None}]
    (running,) = [md for a, md in rows if a == "DRAFTING_JOB_RUNNING"]

    cfg = work_health.load_config()
    limit = timedelta(minutes=cfg.lanes["drafting"].run_minutes)
    start = datetime(2026, 12, 1, 12, tzinfo=timezone.utc)
    paused_at = start + limit - timedelta(minutes=1)
    now = paused_at + timedelta(minutes=10)

    def stuck(ledger: list[tuple[datetime, str, dict[str, Any]]]) -> list[str]:
        feed = [{"ts": ts.isoformat(), "action_type": a, "metadata": md} for ts, a, md in ledger]
        return [i.kind for i in work_health.job_items("example", feed, cfg, now) if i.kind == "job_stuck"]

    ran = [(start, "DRAFTING_JOB_RUNNING", running)]
    assert stuck(ran) == ["job_stuck"]
    assert stuck([*ran, (paused_at, "DRAFTING_JOB_PROGRESS", progress[0])]) == []
