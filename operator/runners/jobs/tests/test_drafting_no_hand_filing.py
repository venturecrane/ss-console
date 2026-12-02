"""SMD records that a stopped drafting job gets no hand filing, and the note
gate stops refusing its thread (``drafting/no_hand_filing.py``, 2026-12-02).
Every id and value is invented."""

from __future__ import annotations

import json
import sqlite3

import pytest

from jobs import hand_filing_gate
from jobs.drafting import deliver_by_smd as dbs, no_hand_filing as nhf
from jobs.drafting.filed_answers import NO_FILING_REASONS
from jobs.hand_delivery import Refused

from test_drafting_deliver_by_smd import _ended, _row, seat  # noqa: F401 - the real broker fixture, used as a test argument


def _none_rows(db: str) -> list[dict]:
    with sqlite3.connect(db) as c:
        rows = c.execute("SELECT metadata FROM audit_log WHERE action_type=?", (nhf.ACTION_TYPE,)).fetchall()
    return [json.loads(r[0]) for r in rows]


def test_the_reason_comes_from_a_closed_list(seat):
    _broker, _client, lane, _db, _queue = seat
    jid = _ended(seat, "stopped")
    with pytest.raises(Refused, match="--no-hand-filing takes one of"):
        nhf.plan(lane, jid, "forgot")
    p = nhf.plan(lane, jid, "answered_by_email")
    assert p["audit"] == {"action": nhf.VERB, "job_id": jid, "reason": "answered_by_email"}  # codes only


def test_the_seat_and_the_broker_hold_one_closed_list():
    from workspace_broker import audit_verbs

    assert audit_verbs.HAND_FILING_NONE_REASONS == NO_FILING_REASONS


def test_only_a_failed_or_stopped_job_is_marked(seat):
    _broker, _client, lane, _db, _queue = seat
    with pytest.raises(Refused, match="no drafting job"):
        nhf.plan(lane, "01JNOSUCHJOBAAAAAAAAAAAAAA", "withdrawn")
    held = _ended(seat, "held")
    with pytest.raises(Refused, match="only a failed or stopped job"):
        nhf.plan(lane, held, "withdrawn")


def test_the_act_writes_one_row_and_the_gate_then_lets_the_thread_go_on(seat, monkeypatch, capsys):
    """End to end through the real broker: dry run, confirmed run, one audit
    row, the job untouched, and the gate's settled query now finds the job."""
    broker, _client, lane, db, _queue = seat
    jid = _ended(seat, "stopped")
    monkeypatch.setattr(dbs.daemon_mod, "build", lambda: None)
    monkeypatch.setattr(dbs.drafting_lane, "build_lane", lambda _d: lane)
    assert dbs.main([jid, "--no-hand-filing", "redone_by_operator", "--dry-run"]) == 0
    out = capsys.readouterr().out
    assert _none_rows(db) == []  # the dry run writes nothing
    digest = json.loads(out[: out.rindex("}") + 1])["digest"]
    assert dbs.main([jid, "--no-hand-filing", "redone_by_operator", "--confirm", digest]) == 0
    assert _none_rows(db) == [{"lane": "drafting", "job_id": jid, "reason": "redone_by_operator"}]
    assert _row(broker, jid)["state"] == "failed"  # nothing else is written
    with sqlite3.connect(db) as c:
        assert c.execute(hand_filing_gate._SETTLED_SQL, (jid,)).fetchone() is not None


def test_no_hand_filing_takes_the_job_id_only(seat, tmp_path):
    with pytest.raises(SystemExit):
        dbs.main(["01JANYJOBAAAAAAAAAAAAAAAAA", str(tmp_path / "r.json"), "--no-hand-filing", "withdrawn"])
    with pytest.raises(SystemExit):
        dbs.main(["01JANYJOBAAAAAAAAAAAAAAAAA", "--no-hand-filing", "forgot"])
