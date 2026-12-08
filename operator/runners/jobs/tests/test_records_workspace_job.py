"""`jobs.records.workspace_job`: the firm's workspace takes a waiting records job, shows
its progress and cost, gives it back or ends it, and the seat's own records route never
runs it meanwhile (2026-12-07, the records kind onto the work runner; the take is every
lane's, ``jobs.workspace_take``).

Every test runs on the host matrix's real seat: the real records lane, the real broker
on its socket, the real records ledger and audit log, through the real lane-proof gate.
The seat starts with no proof for any lane (the ``lane_unproven`` ending), as the switch
leaves ``matter-records``; ``_prove`` re-opens it (a rollback)."""

from __future__ import annotations

import json
import logging
import sqlite3
from collections.abc import Iterator
from contextlib import contextmanager
from typing import Any

import pytest
from host_matrix_cells import Run
from host_matrix_kit import build_broker, freeze_broker_clock, serve
from host_matrix_lanes import remove

from jobs import lane_proof
from jobs.records import workspace_job as rj
from jobs import workspace_take as wt

BY = "workrunner"
KEY = "matter-records"
B = rj.BINDING


@contextmanager
def _seat(tmp_path, mp) -> Iterator[Run]:
    r = Run(tmp_path, mp, "records", "lane_unproven")
    r.setup()
    r.broker = build_broker(r.seat)
    freeze_broker_clock(mp, r.seat)
    try:
        with serve(r.seat, r.broker) as port:
            r.build(port)
            yield r
    finally:
        logging.getLogger("jobs").removeHandler(r.handler)
        remove(r.sock_dir)


def _waiting(r: Run) -> str:
    """A records job waiting on its unproven lane: queued, then one tick notes the hold."""
    jid = r.submit()
    r.lane.tick()
    row = r.broker.records._db.read(jid)
    assert row["state"] == "queued" and row["reason"] == f"lane_unproven: {KEY}"
    return jid


def _prove(r: Run) -> None:
    (r.seat.run_dir / lane_proof.AUTHORED_NAME).write_text(
        f"schema: 1\nlanes:\n  {KEY}: {{evidence: vfy_01KTJ0BX0000000000000000AA}}\nrevoked: []\n"
    )


def _ticks(r: Run, n: int = 3) -> None:
    for _ in range(n):
        r.advance(60)
        r.lane.tick()


def _audit(r: Run, jid: str) -> list[tuple[str, dict[str, Any]]]:
    conn = sqlite3.connect(r.seat.audit_db)
    try:
        rows = conn.execute("SELECT action_type, metadata FROM audit_log ORDER BY rowid").fetchall()
    finally:
        conn.close()
    out = [(a, json.loads(m or "{}")) for a, m in rows]
    return [(a, m) for a, m in out if m.get("job_id") == jid]


def test_a_taken_records_job_runs_in_the_workspace_and_the_seat_never_runs_it(tmp_path, monkeypatch, real_lane_gate):
    with _seat(tmp_path, monkeypatch) as r:
        jid = _waiting(r)
        before = (r.lane.queue / f"{jid}.json").read_text()
        out = wt.take(r.lane, jid, by=BY, b=B)
        _prove(r)  # a rollback re-opens the lane: the taken job is still never claimed
        _ticks(r, 4)
        row = r.broker.records._db.read(jid)
        assert out["lane_key"] == KEY
        assert row["state"] == "running" and row["reason"] == f"workrunner: taken by the firm's workspace ({KEY})"
        assert (r.lane.queue / f"{jid}.json").read_text() == before  # the envelope read still finds it
        assert r.launches.rows == [] and r.lane._in_progress() == []
        with pytest.raises(wt.Already):
            wt.take(r.lane, jid, by=BY, b=B)
        with pytest.raises(wt.Refused, match="already taken"):
            wt.take(r.lane, jid, by="another", b=B)


def test_progress_and_running_cost_land_on_the_records_row(tmp_path, monkeypatch, real_lane_gate):
    with _seat(tmp_path, monkeypatch) as r:
        jid = _waiting(r)
        wt.take(r.lane, jid, by=BY, b=B)
        wt.progress(r.lane, jid, by=BY, marker="items_2_of_3", b=B, cents=450)
        with pytest.raises(wt.Already):
            wt.progress(r.lane, jid, by=BY, marker="items_2_of_3", b=B, cents=450)
        with pytest.raises(wt.Refused, match="at most 40"):
            wt.progress(r.lane, jid, by=BY, marker="a" * 41, b=B)
        row = r.broker.records._db.read(jid)
        assert row["stage"] == "items_2_of_3" and row["cents"] == 450 and row["state"] == "running"
        assert row["reason"].startswith("workrunner")
        month = r.broker.records._db.spend_between("0000", "9999")
        assert month == 450  # the month's records spend sees the running job


def test_release_puts_the_records_job_back_queued_as_the_pickup_reads_it(tmp_path, monkeypatch, real_lane_gate):
    """FALSIFIER: drop the records release edge (``records_ledger.RELEASE_EDGE``) and the
    broker refuses running -> queued."""
    with _seat(tmp_path, monkeypatch) as r:
        jid = _waiting(r)
        wt.take(r.lane, jid, by=BY, b=B)
        wt.progress(r.lane, jid, by=BY, marker="items_1_of_3", b=B, cents=120)
        out = wt.release(r.lane, jid, by=BY, b=B)
        with pytest.raises(wt.Already):
            wt.release(r.lane, jid, by=BY, b=B)
        _ticks(r)
        row = r.broker.records._db.read(jid)
        assert row["state"] == "queued" and row["reason"] == f"lane_unproven: {KEY}" == out["waiting"]
        assert row["cents"] == 120  # its last cost stays
        newest = [m for a, m in _audit(r, jid) if a.startswith("RECORDS_JOB")][-1:]
        assert (r.lane.queue / f"{jid}.json").is_file() and r.launches.rows == []
        assert [h["job_id"] for h in lane_proof.holds(r.lane.run_dir)] == [jid]
        assert json.loads((r.lane.job_dir(jid) / "daemon.json").read_text()) == {"cents": 120}
        assert wt.take(r.lane, jid, by=BY, b=B)["lane_key"] == KEY  # waiting again, so taken again
        assert newest is not None


def test_the_records_broker_refuses_running_to_queued_off_the_old_route(tmp_path, monkeypatch, real_lane_gate):
    with _seat(tmp_path, monkeypatch) as r:
        jid = r.submit()
        db = r.broker.records._db
        db.record(jid, {"state": "running"})
        with pytest.raises(ValueError, match="illegal transition running -> queued"):
            db.record(jid, {"state": "queued", "reason": f"lane_unproven: {KEY}"})
        db.record(jid, {"state": "running", "reason": "workrunner: taken"})
        with pytest.raises(ValueError, match="lane_unproven note"):
            db.record(jid, {"state": "queued", "reason": "back"})
        assert db.record(jid, {"state": "queued", "reason": f"lane_unproven: {KEY}"})["state"] == "queued"


def test_end_records_could_not_with_its_code_and_cost(tmp_path, monkeypatch, real_lane_gate):
    with _seat(tmp_path, monkeypatch) as r:
        jid = _waiting(r)
        wt.take(r.lane, jid, by=BY, b=B)
        wt.end(r.lane, jid, by=BY, code="workrunner_no_progress", b=B, cents=900)
        with pytest.raises(wt.Already):
            wt.end(r.lane, jid, by=BY, code="workrunner_no_progress", b=B)
        _prove(r)
        _ticks(r)
        row = r.broker.records._db.read(jid)
        assert row["state"] == "failed" and row["reason"].startswith("workrunner_no_progress:")
        assert row["cents"] == 900 and r.launches.rows == [] and not (r.lane.queue / f"{jid}.json").exists()


def test_the_cli_matches_the_chronologys_frozen_shapes(tmp_path, monkeypatch, capsys, real_lane_gate):
    with _seat(tmp_path, monkeypatch) as r:
        jid = _waiting(r)
        from jobs import records_lane

        assert records_lane.QUEUE_ENV in B.env
        monkeypatch.setattr(records_lane, "build_lane", lambda _d: r.lane)
        monkeypatch.setattr(rj.daemon_mod, "build", lambda: None)
        got = []
        for argv in (
            ["take", jid],
            ["take", jid],
            ["progress", jid, "items_1_of_2", "--cents", "300"],
            ["end", jid, "could-not", "workrunner_no_progress", "--cents", "350"],
            ["end", jid, "could-not", "workrunner_no_progress"],
            ["release", jid],
        ):
            code = rj.main([*argv, "--by", BY])
            got.append((code, json.loads(capsys.readouterr().out.strip().splitlines()[-1])))
        assert [c for c, _ in got] == [0, 4, 0, 0, 4, 2]
        assert (
            got[0][1]["lane_key"] == KEY
            and got[2][1]["cents"] == 300
            and got[3][1]["ended"] == "workrunner_no_progress"
        )
