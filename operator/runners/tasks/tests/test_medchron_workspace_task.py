"""`tasks.medchron.workspace_task`: the firm's workspace takes a waiting
chronology, shows its progress, waits on SMD's approval of pages past the
allowance, gives it back or ends it, and the seat's own route never runs it
meanwhile (2026-12-07, plan gate G9b).

Every test runs on the lifecycle matrix's real seat: the real chronology kind of work,
the real broker on its socket, the real ledger and audit log, through the real
kind-proof gate (``real_work_kind_gate``). ``_waiting`` revokes the chronology's
proof, as the switch does; ``_rollback`` proves it again.
"""

from __future__ import annotations

import json
import sqlite3
from typing import Any

import pytest
from lifecycle_matrix import Life, build, teardown

from tasks import workspace_take
from tasks import work_kind_proof
from tasks.medchron import allowance, deliver_by_smd as dbs, workspace_task as wj

BY = "workrunner"
KEY = "medical-chronology-maintainer"


def _scene(tmp_path, mp, body) -> Any:
    life, server = build(tmp_path, mp)
    try:
        with server as port:
            life.run.build(port)
            return body(life)
    finally:
        teardown(life)


def _rows(life: Life, jid: str) -> list[tuple[str, dict[str, Any]]]:
    conn = sqlite3.connect(life.seat.audit_db)
    try:
        got = conn.execute("SELECT action_type, metadata FROM audit_log ORDER BY rowid").fetchall()
    finally:
        conn.close()
    out = [(a, json.loads(m or "{}")) for a, m in got]
    return [(a, m) for a, m in out if m.get("task_id") == jid]


def _newest(life: Life, jid: str) -> tuple[str, dict[str, Any]]:
    return [r for r in _rows(life, jid) if r[0].startswith("MEDCHRON_TASK_")][-1]


def _authored(life: Life, work_kinds: str) -> None:
    (life.work_kind.run_dir / work_kind_proof.AUTHORED_NAME).write_text(f"schema: 1\nlanes:{work_kinds}\nrevoked: []\n")


def _waiting(life: Life, **kw: Any) -> str:
    """A task waiting on its revoked kind of work: submitted, then one tick notes the hold."""
    _authored(life, " {}")
    jid = life.submit(**kw)
    life.tick()
    atype, meta = _newest(life, jid)
    assert atype == "MEDCHRON_TASK_KIND_HELD" and meta["reason"] == f"task_for_workspace: {KEY}"
    return jid


def _rollback(life: Life) -> None:
    _authored(life, f"\n  {KEY}: {{evidence: vfy_01KTJ0BX0000000000000000AA}}")


def _ticks(life: Life, n: int = 3) -> None:
    for _ in range(n):
        life.seat.now["t"] += 60
        life.tick()


def _cli(capsys, *argv: str) -> tuple[int, Any]:
    code = wj.main([*argv, "--by", BY])
    out = capsys.readouterr().out.strip().splitlines()[-1]
    return code, json.loads(out)


def test_a_taken_task_runs_in_the_workspace_and_its_envelope_stays_readable(tmp_path, monkeypatch, real_work_kind_gate):
    def body(life: Life) -> dict[str, Any]:
        jid = _waiting(life)
        before = (life.work_kind.queue / f"{jid}.json").read_text()
        workspace_take.take(life.work_kind, jid, by=BY, b=wj.BINDING)
        _ticks(life)
        return {
            "newest": _newest(life, jid),
            "row": life.client().status(jid),
            "queued": (life.work_kind.queue / f"{jid}.json").read_text()
            if (life.work_kind.queue / f"{jid}.json").exists()
            else None,
            "before": before,
            "launches": list(life.run.launches.rows),
            "in_progress": life.work_kind._in_progress(),
            "holds": [h["task_id"] for h in work_kind_proof.holds(life.work_kind.run_dir)],
        }

    got = _scene(tmp_path, monkeypatch, body)
    atype, meta = got["newest"]
    assert atype == "MEDCHRON_TASK_RUNNING" and meta["reason"] == f"workrunner: taken by the firm's workspace ({KEY})"
    assert meta["run"]["event"] == "start" and meta["run"]["by"] == "code"
    assert got["row"]["state"] == "running" and got["queued"] == got["before"]
    assert got["launches"] == [] and got["in_progress"] == [] and got["holds"] == []


def test_an_update_take_names_its_kind(tmp_path, monkeypatch, real_work_kind_gate):
    def body(life: Life) -> str:
        _authored(life, " {}")
        env = {
            **json.loads(json.dumps(_envelope())),
            "update": {"into": "delivered_chronology", "chronology_file_id": "f-old"},
        }
        jid = life.run.broker.medchron._db.submit(env, remaining=40)
        life.tick()
        return workspace_take.take(life.work_kind, jid, by=BY, b=wj.BINDING)["work_kind_key"]

    assert _scene(tmp_path, monkeypatch, body) == f"{KEY}.update_delivered"


def _envelope() -> dict[str, Any]:
    from lifecycle_matrix import _envelope as env

    return env("2026-PI-102", "m-1")


def test_a_rollback_that_proves_the_work_kind_again_never_runs_a_taken_task(tmp_path, monkeypatch, real_work_kind_gate):
    """FALSIFIER for ``work_kind_proof.admits``' guard: the envelope is still in the queue
    (the workspace reads it there), the kind of work is proven again, and the seat never
    claims it, nor any other chronology: the seat has no chronology run since
    2026-12-12 (``MedchronWorkKind.RUNS_ON_SEAT``)."""

    def body(life: Life) -> tuple[list, str, list]:
        jid = _waiting(life)
        workspace_take.take(life.work_kind, jid, by=BY, b=wj.BINDING)
        _rollback(life)
        _ticks(life, 4)
        taken = list(life.run.launches.rows)
        other = life.submit(number="2026-PI-200", matter="m-2")
        _ticks(life, 2)
        return taken, life.client().status(jid)["state"], [r for r in life.run.launches.rows if r["task_id"] == other]

    taken, state, other = _scene(tmp_path, monkeypatch, body)
    assert taken == [] and state == "running" and other == []


def test_a_second_take_is_already_so_for_the_workspace_and_refused_for_another(
    tmp_path, monkeypatch, real_work_kind_gate
):
    def body(life: Life) -> int:
        jid = _waiting(life)
        workspace_take.take(life.work_kind, jid, by=BY, b=wj.BINDING)
        with pytest.raises(wj.Already):
            workspace_take.take(life.work_kind, jid, by=BY, b=wj.BINDING)
        with pytest.raises(wj.Refused, match="already taken"):
            workspace_take.take(life.work_kind, jid, by="another", b=wj.BINDING)
        return len([r for r in _rows(life, jid) if r[0] == "MEDCHRON_TASK_RUNNING"])

    assert _scene(tmp_path, monkeypatch, body) == 1


def test_a_task_the_seat_already_claimed_is_not_taken(tmp_path, monkeypatch):
    def body(life: Life) -> None:
        jid = life.submit()
        assert life.work_kind.claim_next() == jid
        with pytest.raises(wj.Refused, match="not waiting"):
            workspace_take.take(life.work_kind, jid, by=BY, b=wj.BINDING)

    _scene(tmp_path, monkeypatch, body)


def test_progress_is_the_stage_a_status_read_shows_and_writes_no_audit_row(tmp_path, monkeypatch, real_work_kind_gate):
    def body(life: Life) -> tuple[dict, tuple]:
        jid = _waiting(life)
        workspace_take.take(life.work_kind, jid, by=BY, b=wj.BINDING)
        before = len(_rows(life, jid))
        workspace_take.progress(life.work_kind, jid, by=BY, marker="batches_12_of_35", b=wj.BINDING)
        with pytest.raises(wj.Already):
            workspace_take.progress(life.work_kind, jid, by=BY, marker="batches_12_of_35", b=wj.BINDING)
        with pytest.raises(wj.Refused, match="marker"):
            workspace_take.progress(life.work_kind, jid, by=BY, marker="batches-12.of.35", b=wj.BINDING)
        assert len(_rows(life, jid)) == before
        return life.client().status(jid), _newest(life, jid)

    row, newest = _scene(tmp_path, monkeypatch, body)
    assert row["stage"] == "batches_12_of_35" and newest[1]["reason"].startswith("workrunner")


def test_an_allowance_wait_stays_running_pages_nobody_and_approve_keeps_it_in_the_workspace(
    tmp_path, monkeypatch, real_work_kind_gate
):
    def body(life: Life) -> dict[str, Any]:
        jid = _waiting(life)
        workspace_take.take(life.work_kind, jid, by=BY, b=wj.BINDING)
        alerts_before = [m for a, m in _rows(life, jid) if a == "DELIVERY_PROOF_FAILED"]
        wj.hold_allowance(life.work_kind, jid, by=BY, pages=2000, left=300, over=1700)
        with pytest.raises(wj.Already):
            wj.hold_allowance(life.work_kind, jid, by=BY, pages=2000, left=300, over=1700)
        waiting = _newest(life, jid)
        alerts = [m for a, m in _rows(life, jid) if a == "DELIVERY_PROOF_FAILED"]
        allowance.apply_approve(life.work_kind, allowance.plan_approve(life.work_kind, jid, by="Scott", pages=None))
        with pytest.raises(allowance.Refused):
            allowance.plan_approve(life.work_kind, jid, by="Scott", pages=None)  # decided: not waiting any more
        _ticks(life)
        return {
            "waiting": waiting,
            "new_alerts": len(alerts) - len(alerts_before),
            "newest": _newest(life, jid),
            "row": life.client().status(jid),
            "approved": wj.approved(life.work_kind, jid),
            "marker": list(life.work_kind.queue.glob(".resume-*")),
            "launches": list(life.run.launches.rows),
        }

    got = _scene(tmp_path, monkeypatch, body)
    # Notes on the running task, not new starts: kept off the firm's feed (medchron_take.PROGRESS_AUDIT_TYPE).
    assert got["waiting"][0] == "MEDCHRON_TASK_PROGRESS"
    assert got["waiting"][1]["reason"].startswith("workrunner: waiting on page allowance approval")
    assert "over by 1,700" in got["waiting"][1]["reason"] and got["new_alerts"] == 0
    atype, meta = got["newest"]
    assert atype == "MEDCHRON_TASK_PROGRESS" and meta["reason"].startswith("workrunner: allowance overage approved")
    assert meta["allowance_overage_approved"] == {"pages": 1700, "by": "Scott"}
    assert meta["run"]["by"] == "smd"  # SMD's step, said so
    assert got["row"]["state"] == "running" and got["approved"] == 1700
    assert got["marker"] == [] and got["launches"] == []


def test_decline_ends_a_waiting_workspace_task(tmp_path, monkeypatch, real_work_kind_gate):
    def body(life: Life) -> tuple[str, bool]:
        jid = _waiting(life)
        workspace_take.take(life.work_kind, jid, by=BY, b=wj.BINDING)
        wj.hold_allowance(life.work_kind, jid, by=BY, pages=2000, left=300, over=1700)
        allowance.apply_decline(life.work_kind, allowance.plan_decline(life.work_kind, jid, by="Scott"))
        _ticks(life, 2)
        return life.client().status(jid)["state"], (life.work_kind.queue / f"{jid}.json").exists()

    state, queued = _scene(tmp_path, monkeypatch, body)
    assert state == "failed" and not queued


def test_release_puts_the_task_back_waiting_as_the_pickup_reads_it(tmp_path, monkeypatch, real_work_kind_gate):
    def body(life: Life) -> dict[str, Any]:
        jid = _waiting(life)
        workspace_take.take(life.work_kind, jid, by=BY, b=wj.BINDING)
        out = workspace_take.release(life.work_kind, jid, by=BY, b=wj.BINDING)
        with pytest.raises(wj.Already):
            workspace_take.release(life.work_kind, jid, by=BY, b=wj.BINDING)
        _ticks(life)
        return {
            "out": out,
            "newest": _newest(life, jid),
            "queued": (life.work_kind.queue / f"{jid}.json").exists(),
            "dir": life.work_kind.task_dir(jid).exists(),
            "holds": [h["task_id"] for h in work_kind_proof.holds(life.work_kind.run_dir)],
            "launches": list(life.run.launches.rows),
            "jid": jid,
            "again": workspace_take.take(life.work_kind, jid, by=BY, b=wj.BINDING)["work_kind_key"],
        }

    got = _scene(tmp_path, monkeypatch, body)
    # Its own row (never a second SUBMITTED, which the miss collector read as a new submission).
    assert got["newest"][0] == "MEDCHRON_TASK_RELEASED"
    assert (got["newest"][1]["state"], got["newest"][1]["prev_state"]) == ("submitted", "running")
    assert got["newest"][1]["reason"] == f"task_for_workspace: {KEY}" == got["out"]["waiting"]
    assert got["queued"] and got["holds"] == [got["jid"]] and got["launches"] == []
    assert got["again"] == KEY


def test_the_broker_refuses_running_to_submitted_off_the_old_route(tmp_path, monkeypatch):
    def body(life: Life) -> None:
        jid = life.submit()
        life.client().record(jid, "running", {})
        with pytest.raises(Exception, match="illegal transition running -> submitted"):
            life.client().record(jid, "submitted", {"reason": f"task_for_workspace: {KEY}"})

    _scene(tmp_path, monkeypatch, body)


def test_end_records_could_not_with_its_code_and_nothing_runs_it(tmp_path, monkeypatch, real_work_kind_gate):
    def body(life: Life) -> tuple[dict, list, bool]:
        jid = _waiting(life)
        workspace_take.take(life.work_kind, jid, by=BY, b=wj.BINDING)
        workspace_take.end(life.work_kind, jid, by=BY, code="no_progress", b=wj.BINDING)
        with pytest.raises(wj.Already):
            workspace_take.end(life.work_kind, jid, by=BY, code="no_progress", b=wj.BINDING)
        _rollback(life)
        _ticks(life)
        return life.client().status(jid), list(life.run.launches.rows), (life.work_kind.queue / f"{jid}.json").exists()

    row, launches, queued = _scene(tmp_path, monkeypatch, body)
    assert row["state"] == "failed" and row["reason"].startswith("no_progress:")
    assert launches == [] and not queued


def test_the_delivery_record_requires_the_take_closes_it_and_grades_unaided(tmp_path, monkeypatch, real_work_kind_gate):
    from bin.lib import work_health_runs as runs_wh

    rec = {
        "cents": 900,
        "folder_id": "folder-9",
        "files": [{"file_id": "f1", "name": "Chronology.docx", "bytes": 10, "sha256": "a" * 64}],
        "covered": {"covered": ["d1"], "uncovered": [], "pulled": 1},
        "read": [{"file_id": "d1", "pages": [1, 2, 3, 4, 5]}],
    }

    def body(life: Life) -> dict[str, Any]:
        jid = _waiting(life)
        with pytest.raises(dbs.Refused):
            dbs.plan(life.work_kind, jid, dict(rec), update=False, by=dbs.DOCUMENT_DELIVERABLES)  # not taken
        workspace_take.take(life.work_kind, jid, by=BY, b=wj.BINDING)
        workspace_take.progress(life.work_kind, jid, by=BY, marker="batches_3_of_3", b=wj.BINDING)
        dbs.apply(life.work_kind, dbs.plan(life.work_kind, jid, dict(rec), update=False, by=dbs.DOCUMENT_DELIVERABLES))
        with pytest.raises(wj.Refused):
            workspace_take.release(life.work_kind, jid, by=BY, b=wj.BINDING)
        conn = sqlite3.connect(life.seat.audit_db)
        try:
            rows = conn.execute("SELECT id, ts, action_type, metadata FROM audit_log ORDER BY rowid").fetchall()
        finally:
            conn.close()
        audit = [{"id": i, "ts": t, "action_type": a, "metadata": m} for i, t, a, m in rows]
        runs = runs_wh.runs_from_rows(audit)
        return {
            "row": life.client().status(jid),
            "st": life.work_kind._daemon_state(jid),
            "queued": (life.work_kind.queue / f"{jid}.json").exists(),
            "grade": runs_wh.grade(next(r for r in runs if r.task_id == jid), runs),
        }

    got = _scene(tmp_path, monkeypatch, body)
    assert got["row"]["state"] == "delivered" and got["row"]["pages"] == 5 and not got["row"]["reason"]
    assert got["row"]["reply_in_code"] is True  # the seat sends the broker's words (task_reply.redo_row)
    assert got["st"]["state"] == "delivered" and got["st"]["delivered_by"] == dbs.DOCUMENT_DELIVERABLES
    assert not got["queued"]
    assert got["grade"]["unaided"] is True and got["grade"]["aided"] == []


def test_the_cli_matches_the_shapes_the_adapters_call(tmp_path, monkeypatch, capsys, real_work_kind_gate):
    from tasks.medchron import work_kind as kind_mod

    def body(life: Life) -> list[tuple[int, Any]]:
        jid = _waiting(life)
        monkeypatch.setattr(kind_mod, "build", lambda: life.work_kind)
        return [
            _cli(capsys, "take", jid),
            _cli(capsys, "take", jid),
            _cli(capsys, "progress", jid, "batches_1_of_4", "--cents", "700"),
            _cli(capsys, "hold-allowance", jid, "9", "2", "7"),
            _cli(capsys, "approved", jid),
            _cli(capsys, "end", jid, "could-not", "no_progress", "--cents", "900"),
            _cli(capsys, "end", jid, "could-not", "no_progress"),
            _cli(capsys, "release", jid),
        ]

    got = _scene(tmp_path, monkeypatch, body)
    assert [c for c, _ in got] == [0, 4, 0, 0, 0, 0, 4, 2]
    assert got[2][1]["marker"] == "batches_1_of_4" and got[2][1]["cents"] == 700 and got[4][1] == 0
    assert got[5][1]["ended"] == "no_progress"


# -- review fixes: spend, the freed wait, the approval kept, the cycle of the debit ---------

REC = {
    "cents": 31_000,
    "folder_id": "folder-9",
    "files": [{"file_id": "f1", "name": "Doe Medical Chronology.docx", "bytes": 10, "sha256": "a" * 64}],
    "covered": {"covered": ["d1"], "uncovered": [], "pulled": 1},
    "read": [{"file_id": "d1", "pages": [1, 2, 3, 4, 5]}],
}


def _billed(life: Life, jid: str) -> list[dict[str, Any]]:
    return [m["allowance_overage_approved"] for _a, m in _rows(life, jid) if "allowance_overage_approved" in m]


def test_running_spend_is_seen_by_the_month_and_the_final_cost_lands_exactly_once(
    tmp_path, monkeypatch, real_work_kind_gate
):
    """take, progress with cents three times, deliver: another task's budget check sees the
    running cost, and the month ends at the final cost exactly once (a set, never an add)."""

    def body(life: Life) -> dict[str, Any]:
        client = life.client()
        jid = _waiting(life)
        other = life.submit(number="2026-PI-300", matter="m-3")
        start = client.allowance(exclude_task_id=other)["cents_used"]
        workspace_take.take(life.work_kind, jid, by=BY, b=wj.BINDING)
        seen = []
        for marker, cents in (("batches_1_of_3", 10_000), ("batches_2_of_3", 20_000), ("batches_3_of_3", 30_000)):
            workspace_take.progress(life.work_kind, jid, by=BY, marker=marker, cents=cents, b=wj.BINDING)
            seen.append(client.allowance(exclude_task_id=other)["cents_used"] - start)  # the other task's check
        with pytest.raises(wj.Already):
            workspace_take.progress(life.work_kind, jid, by=BY, marker="batches_3_of_3", cents=30_000, b=wj.BINDING)
        dbs.apply(life.work_kind, dbs.plan(life.work_kind, jid, dict(REC), update=False, by=dbs.DOCUMENT_DELIVERABLES))
        again = dbs.plan(life.work_kind, jid, dict(REC), update=False, by=dbs.DOCUMENT_DELIVERABLES)
        dbs.apply(life.work_kind, again)
        return {
            "seen": seen,
            "month": client.allowance(exclude_task_id=other)["cents_used"] - start,
            "again": again.get("already_recorded"),
            "pages": client.allowance(exclude_task_id=other)["pages_used"],
        }

    got = _scene(tmp_path, monkeypatch, body)
    assert got["seen"] == [10_000, 20_000, 30_000]
    assert got["month"] == 31_000 and got["again"] is True and got["pages"] == 5


def test_a_could_not_keeps_its_cost_on_the_ledger(tmp_path, monkeypatch, real_work_kind_gate):
    def body(life: Life) -> tuple[int, int, int]:
        client = life.client()
        before = client.allowance()["cents_used"]
        jid = _waiting(life)
        workspace_take.take(life.work_kind, jid, by=BY, b=wj.BINDING)
        workspace_take.progress(life.work_kind, jid, by=BY, marker="batches_1_of_9", cents=4_000, b=wj.BINDING)
        workspace_take.end(life.work_kind, jid, by=BY, code="no_progress", cents=9_500, b=wj.BINDING)
        row = client.status(jid)
        return client.allowance()["cents_used"] - before, row["cents"], row["pages"]

    month, cents, pages = _scene(tmp_path, monkeypatch, body)
    assert month == 9_500 and cents == 9_500 and pages == 0  # its cost stays; no page is debited


def test_a_released_task_keeps_its_last_cost(tmp_path, monkeypatch, real_work_kind_gate):
    def body(life: Life) -> int:
        jid = _waiting(life)
        workspace_take.take(life.work_kind, jid, by=BY, b=wj.BINDING)
        workspace_take.progress(life.work_kind, jid, by=BY, marker="batches_1_of_9", cents=2_500, b=wj.BINDING)
        workspace_take.release(life.work_kind, jid, by=BY, b=wj.BINDING)
        return life.client().status(jid)["cents"]

    assert _scene(tmp_path, monkeypatch, body) == 2_500


def _fill(life: Life, pages: int) -> None:
    """Another delivered task that leaves ``pages`` of the cycle's allowance."""
    from lifecycle_matrix import ALLOWANCE

    db = life.run.broker.medchron._db
    other = life.submit(number="2026-PI-400", matter="m-4")
    db.record(other, "running", {})
    db.record(other, "delivered", {"pages": ALLOWANCE - pages, "cents": 1})


def test_a_wait_a_new_cycle_frees_goes_back_running_at_the_next_take_and_delivers(
    tmp_path, monkeypatch, real_work_kind_gate
):
    def body(life: Life) -> dict[str, Any]:
        jid = _waiting(life)
        _fill(life, 2)
        workspace_take.take(life.work_kind, jid, by=BY, b=wj.BINDING)
        wj.hold_allowance(life.work_kind, jid, by=BY, pages=5, left=2, over=3)
        with pytest.raises(dbs.Refused, match="waits on SMD"):
            dbs.plan(life.work_kind, jid, dict(REC), update=False, by=dbs.DOCUMENT_DELIVERABLES)
        retake = workspace_take.take(life.work_kind, jid, by=BY, b=wj.BINDING)  # the next sitting, still the same cycle
        with pytest.raises(dbs.Refused, match="^over_allowance_unapproved: "):
            dbs.plan(life.work_kind, jid, dict(REC), update=False, by=dbs.DOCUMENT_DELIVERABLES)
        life.seat.now["t"] += 40 * 86_400  # a new cycle
        dbs.apply(life.work_kind, dbs.plan(life.work_kind, jid, dict(REC), update=False, by=dbs.DOCUMENT_DELIVERABLES))
        return {"retake": retake, "row": life.client().status(jid)}

    got = _scene(tmp_path, monkeypatch, body)
    assert got["retake"]["ok"] is True and got["row"]["state"] == "delivered"


def test_a_release_keeps_smds_approval_and_never_bills_the_same_pages_twice(tmp_path, monkeypatch, real_work_kind_gate):
    """approve 3, release (a re-pull error), take, the same wait again: already so, no
    second billing row. A larger wait bills only the difference (approvals add, as the
    old route's do)."""

    def body(life: Life) -> dict[str, Any]:
        jid = _waiting(life)
        _fill(life, 2)
        workspace_take.take(life.work_kind, jid, by=BY, b=wj.BINDING)
        wj.hold_allowance(life.work_kind, jid, by=BY, pages=5, left=2, over=3)
        allowance.apply_approve(life.work_kind, allowance.plan_approve(life.work_kind, jid, by="Scott", pages=None))
        workspace_take.release(life.work_kind, jid, by=BY, b=wj.BINDING)
        kept = wj.approved(life.work_kind, jid)
        workspace_take.take(life.work_kind, jid, by=BY, b=wj.BINDING)
        wj.hold_allowance(life.work_kind, jid, by=BY, pages=5, left=2, over=3)
        same = allowance.plan_approve(life.work_kind, jid, by="Scott", pages=None)
        allowance.apply_approve(life.work_kind, same)
        after_same = list(_billed(life, jid))
        wj.hold_allowance(life.work_kind, jid, by=BY, pages=7, left=2, over=5)
        allowance.apply_approve(life.work_kind, allowance.plan_approve(life.work_kind, jid, by="Scott", pages=None))
        seven = {**REC, "read": [{"file_id": "d1", "pages": [1, 2, 3, 4, 5, 6, 7]}]}
        dbs.apply(life.work_kind, dbs.plan(life.work_kind, jid, seven, update=False, by=dbs.DOCUMENT_DELIVERABLES))
        return {
            "kept": kept,
            "same": same.get("already"),
            "after_same": after_same,
            "billed": _billed(life, jid),
            "approved": wj.approved(life.work_kind, jid),
            "state": life.client().status(jid)["state"],
        }

    got = _scene(tmp_path, monkeypatch, body)
    assert got["kept"] == 3 and got["same"] is True
    assert got["after_same"] == [{"pages": 3, "by": "Scott"}]
    assert got["billed"] == [{"pages": 3, "by": "Scott"}, {"pages": 2, "by": "Scott"}] and got["approved"] == 5
    assert got["state"] == "delivered"


def test_a_task_crossing_a_cycle_debits_the_cycle_it_is_delivered_in(tmp_path, monkeypatch, real_work_kind_gate):
    """Submitted, taken and spent in one cycle, delivered in the next: its pages and final
    cost are the delivery cycle's, the first cycle keeps none, and the reply's "remain"
    figure is the delivery cycle's. An old-route row stays on its own created cycle."""
    from workspace_broker import fixed_wording, reply_text

    def body(life: Life) -> dict[str, Any]:
        db = life.run.broker.medchron._db
        jid = _waiting(life)
        first = life.client().allowance()["cycle_start"]
        workspace_take.take(life.work_kind, jid, by=BY, b=wj.BINDING)
        workspace_take.progress(life.work_kind, jid, by=BY, marker="batches_1_of_2", cents=10_000, b=wj.BINDING)
        spent_first = life.client().allowance()["cents_used"]
        life.seat.now["t"] += 40 * 86_400
        old_route = life.submit(number="2026-PI-500", matter="m-5")
        db.record(old_route, "running", {})
        db.record(old_route, "delivered", {"pages": 7, "cents": 3})
        dbs.apply(life.work_kind, dbs.plan(life.work_kind, jid, dict(REC), update=False, by=dbs.DOCUMENT_DELIVERABLES))
        row = db.read(jid)
        reads = reply_text.wording_reads(life.run.broker, "medchron_task", row)
        return {
            "spent_first": spent_first,
            "first_after": db.allowance(100_000, now=first),
            "now": life.client().allowance(),
            "text": fixed_wording.render("medchron_task", row, reads)[0],
            "first": first,
        }

    got = _scene(tmp_path, monkeypatch, body)
    assert got["spent_first"] == 10_000  # while it ran, the cost was the first cycle's
    assert got["first_after"]["cents_used"] == 0 and got["first_after"]["pages_used"] == 0
    assert got["now"]["cycle_start"] != got["first"]
    assert got["now"]["pages_used"] == 12 and got["now"]["cents_used"] == 31_003  # with the old-route row
    sentence = f"This delivery used 5 pages; {got['now']['remaining']} pages remain for {got['now']['month']}."
    assert sentence in got["text"]
