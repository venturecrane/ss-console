"""SMD records that a stopped drafting task gets no hand filing, and the note
gate stops refusing its thread (``drafting/no_hand_filing.py``, 2026-12-02).
Every id and value is invented."""

from __future__ import annotations

import json
import sqlite3

import pytest

from tasks.drafting import deliver_by_smd as dbs, no_hand_filing as nhf
from tasks.drafting.filed_answers import NO_FILING_REASONS
from tasks.hand_delivery import Refused

from test_drafting_deliver_by_smd import _ended, _row, seat  # noqa: F401 - the real broker fixture, used as a test argument


def _none_rows(db: str) -> list[dict]:
    with sqlite3.connect(db) as c:
        rows = c.execute("SELECT metadata FROM audit_log WHERE action_type=?", (nhf.ACTION_TYPE,)).fetchall()
    return [json.loads(r[0]) for r in rows]


def test_the_reason_comes_from_a_closed_list(seat):
    _broker, _client, work_kind, _db, _queue = seat
    jid = _ended(seat, "stopped")
    with pytest.raises(Refused, match="--no-hand-filing takes one of"):
        nhf.plan(work_kind, jid, "forgot")
    p = nhf.plan(work_kind, jid, "answered_by_email")
    assert p["audit"] == {"action": nhf.VERB, "task_id": jid, "reason": "answered_by_email"}  # codes only


def test_the_seat_and_the_broker_hold_one_closed_list():
    from workspace_broker import audit_verbs

    assert audit_verbs.HAND_FILING_NONE_REASONS == NO_FILING_REASONS


def test_only_a_failed_or_stopped_task_is_marked(seat):
    _broker, _client, work_kind, _db, _queue = seat
    with pytest.raises(Refused, match="no drafting task"):
        nhf.plan(work_kind, "01JNOSUCHJOBAAAAAAAAAAAAAA", "withdrawn")
    held = _ended(seat, "held")
    with pytest.raises(Refused, match="only a failed or stopped task"):
        nhf.plan(work_kind, held, "withdrawn")


def test_the_act_writes_one_row_and_the_gate_then_lets_the_thread_go_on(seat, monkeypatch, capsys):
    """End to end through the real broker: dry run, confirmed run, one audit
    row, the task untouched (the broker's note gate, note_hand_filing, reads that row)."""
    broker, _client, work_kind, db, _queue = seat
    jid = _ended(seat, "stopped")
    monkeypatch.setattr(dbs.daemon_mod, "build", lambda: None)
    monkeypatch.setattr(dbs.drafting_work_kind, "build_work_kind", lambda _d: work_kind)
    assert dbs.main([jid, "--no-hand-filing", "redone_by_operator", "--dry-run"]) == 0
    out = capsys.readouterr().out
    assert _none_rows(db) == []  # the dry run writes nothing
    digest = json.loads(out[: out.rindex("}") + 1])["digest"]
    assert dbs.main([jid, "--no-hand-filing", "redone_by_operator", "--confirm", digest]) == 0
    assert _none_rows(db) == [{"work_kind": "drafting", "task_id": jid, "reason": "redone_by_operator"}]
    assert _row(broker, jid)["state"] == "failed"  # nothing else is written


def test_no_hand_filing_takes_the_task_id_only(seat, tmp_path):
    with pytest.raises(SystemExit):
        dbs.main(["01JANYJOBAAAAAAAAAAAAAAAAA", str(tmp_path / "r.json"), "--no-hand-filing", "withdrawn"])
    with pytest.raises(SystemExit):
        dbs.main(["01JANYJOBAAAAAAAAAAAAAAAAA", "--no-hand-filing", "forgot"])
