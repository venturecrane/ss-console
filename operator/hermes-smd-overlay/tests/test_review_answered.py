"""A held files reply whose review runs out after its request was answered
closes quietly (2026-12-10, ``shared.review_answered``).

THE FAILURE (fields only). A staff records request's reply was held for SMD's
review. SMD answered the request by hand within the hour (a note job delivered
in the same thread, the records job stopped ``stopped_by_smd``); a day later
the review ran out and SMD was paged "a reply did not go out". Every value
here is invented."""

from __future__ import annotations

import json
import sqlite3
import time
from datetime import datetime, timezone

import pytest

from shared import heartbeat, request_index, review_answered
from shared import matter_file_review as rev
from tests.test_matter_file_reply import STAFF, lane  # noqa: F401 - the lane fixture

JOB = "01JZ0000000000000000000REC"
NOTE = "01JZ0000000000000000000NTE"
GRAPH = "AAMkREQUESTEMAIL0001="
RFC = "<req-1@firm.example>"
LATER_GRAPH = "AAMkLATERINTHREAD002="
LATER_RFC = "<req-2@firm.example>"
THREAD = "AAQkTHREAD-invented"
#: Stops whose words do not say the request was answered.
STOPS = {
    "stopped_no_answer": "stopped_by_smd: by captain: wrong matter",
    "stopped_to_finish_by_hand": "stopped_by_smd: by captain: we will finish it by hand",
}


@pytest.fixture(autouse=True)
def _seat(tmp_path, monkeypatch):
    monkeypatch.setenv(rev.REVIEW_DIR_ENV, str(tmp_path / "review"))
    monkeypatch.setenv(rev.DECISIONS_DIR_ENV, str(tmp_path / "decisions"))
    monkeypatch.setenv("SMD_AUDIT_DB_PATH", str(tmp_path / "audit.db"))
    monkeypatch.setenv("SMD_REQUEST_INDEX_DB_PATH", str(tmp_path / "requests.db"))
    conn = sqlite3.connect(tmp_path / "audit.db")
    conn.execute(
        "CREATE TABLE audit_log (id INTEGER PRIMARY KEY, ts TEXT, action_type TEXT, skill_name TEXT, "
        "metadata TEXT)"
    )
    conn.execute(
        "CREATE TABLE records_jobs (job_id TEXT PRIMARY KEY, request_ref TEXT NOT NULL, "
        "message_ref TEXT NOT NULL, state TEXT NOT NULL, reason TEXT, reply_sent_at TEXT)"
    )
    conn.execute(
        "CREATE TABLE note_jobs (id TEXT PRIMARY KEY, request_ref TEXT NOT NULL, state TEXT, "
        "reply_sent_at TEXT)"
    )
    conn.commit()
    conn.close()
    then = time.time() - rev.TTL_SECONDS - 3600
    request_index.record_inbound(
        vendor_message_id=GRAPH, internet_message_id=RFC, thread_ref=THREAD, received_at=then
    )
    request_index.record_inbound(
        vendor_message_id=LATER_GRAPH,
        internet_message_id=LATER_RFC,
        thread_ref=THREAD,
        received_at=then + 60,
    )


def _sql(tmp_path, sql: str, args: tuple) -> None:
    conn = sqlite3.connect(tmp_path / "audit.db")
    conn.execute(sql, args)
    conn.commit()
    conn.close()


def _iso(epoch: float) -> str:
    return datetime.fromtimestamp(epoch, tz=timezone.utc).isoformat().replace("+00:00", "Z")


def _records_job(tmp_path, state: str = "review", reason: str | None = None) -> None:
    _sql(
        tmp_path,
        "INSERT INTO records_jobs (job_id, request_ref, message_ref, state, reason) VALUES (?,?,?,?,?)",
        (JOB, RFC, GRAPH, state, reason),
    )


def _expired_row() -> dict:
    """The records lane's held reply, held a day and more ago."""
    return rev.hold(
        message_id=GRAPH,
        to=STAFF,
        text="Words for the attorney.",
        html="",
        batches=[],
        matter_id="",
        session_id=f"records:{JOB}",
        now=time.time() - rev.TTL_SECONDS - 60,
    )


def _held(d1) -> list[dict]:
    return [m for a, m in d1.events() if a == "REPLY_HELD"]


def _pages(tmp_path) -> list[str]:
    """The shortfall codes the heartbeat would page on, from the rows the
    sweeper wrote (the same ledger the seat's alert reads)."""
    return [e["code"] for e in heartbeat_events(tmp_path) if e["code"].startswith("reply_held:")]


def heartbeat_events(tmp_path) -> list[dict]:
    conn = sqlite3.connect(tmp_path / "audit.db")
    try:
        cutoff = _iso(time.time() + 600)[:19]
        horizon = _iso(time.time() - 3 * 86400)[:19]
        return heartbeat._reply_events(conn, horizon, cutoff, {})
    finally:
        conn.close()


def _ledger(tmp_path, d1) -> None:
    """Copy the sweeper's REPLY_HELD rows into the test ledger, aged past the grace."""
    at = _iso(time.time() - heartbeat.REPLY_HOLD_GRACE_SECONDS - 60)
    for md in _held(d1):
        _sql(
            tmp_path,
            "INSERT INTO audit_log (ts, action_type, metadata) VALUES (?,?,?)",
            (at, "REPLY_HELD", json.dumps(md)),
        )


@pytest.mark.parametrize("by", ["reply_sent", "note_job"])
def test_an_answer_later_in_the_thread_closes_the_expiry_quietly(lane, tmp_path, by) -> None:  # noqa: F811
    """FALSIFIER: on origin/main the expiry writes matter_files_review_expired
    and the heartbeat pages "a reply did not go out", though a later reply in
    the same thread answered the person."""
    mod, d1, sent, _spool, _b = lane
    _records_job(tmp_path)
    row = _expired_row()
    answered_at = _iso(float(row["created_at"]) + 3480)
    if by == "reply_sent":
        md = {"in_reply_to": LATER_GRAPH, "recipient": STAFF}
        _sql(
            tmp_path,
            "INSERT INTO audit_log (ts, action_type, metadata) VALUES (?,?,?)",
            (answered_at, "REPLY_SENT", json.dumps(md)),
        )
    else:
        _sql(
            tmp_path,
            "INSERT INTO note_jobs (id, request_ref, state, reply_sent_at) VALUES (?,?,?,?)",
            (NOTE, LATER_RFC, "delivered", answered_at),
        )
    mod._review_one(rev.rows()[0])
    held = _held(d1)
    assert [(h["reason"], h.get("answered_by")) for h in held] == [
        ("matter_files_review_answered", "answered_in_thread")
    ]
    (done,) = rev.rows()
    assert sent == [] and (done["status"], done["note"]) == (
        rev.STATUS_EXPIRED,
        "answered_in_thread",
    )
    _ledger(tmp_path, d1)
    assert _pages(tmp_path) == []


def test_a_job_smd_stopped_with_a_hand_answer_closes_the_expiry_quietly(lane, tmp_path) -> None:  # noqa: F811
    """FALSIFIER: on origin/main SMD's own stop, with its words saying it was
    answered by hand, still paged as a person left waiting."""
    mod, d1, sent, _spool, _b = lane
    _records_job(tmp_path, "failed", "stopped_by_smd: by captain: answered by hand with a note")
    _expired_row()
    mod._review_one(rev.rows()[0])
    assert [(h["reason"], h.get("answered_by")) for h in _held(d1)] == [
        ("matter_files_review_answered", "stopped_by_smd_hand_answer")
    ]
    assert sent == [] and rev.rows()[0]["note"] == "stopped_by_smd_hand_answer"
    _ledger(tmp_path, d1)
    assert _pages(tmp_path) == []


def test_a_stop_with_the_answer_in_the_thread_is_the_stop_code(lane, tmp_path) -> None:  # noqa: F811
    """The A&P shape itself: stopped with words that say nothing of an answer,
    and SMD's note delivered in the same thread."""
    mod, d1, _sent, _spool, _b = lane
    _records_job(tmp_path, "failed", "stopped_by_smd: by captain: taking this one")
    row = _expired_row()
    _sql(
        tmp_path,
        "INSERT INTO note_jobs (id, request_ref, state, reply_sent_at) VALUES (?,?,?,?)",
        (NOTE, RFC, "delivered", _iso(float(row["created_at"]) + 3480)),
    )
    mod._review_one(rev.rows()[0])
    assert [h.get("answered_by") for h in _held(d1)] == ["stopped_by_smd_hand_answer"]


@pytest.mark.parametrize(
    "shape",
    [
        "nothing",
        "stopped_no_answer",
        "stopped_to_finish_by_hand",
        "reply_before_hold",
        "could_not_reply",
        "other_thread",
    ],
)
def test_a_request_nobody_answered_still_pages(lane, tmp_path, shape) -> None:  # noqa: F811
    """The person is still waiting: the expiry pages exactly as before."""
    mod, d1, sent, _spool, _b = lane
    _records_job(tmp_path, *(("failed", STOPS[shape]) if shape in STOPS else ()))
    row = _expired_row()
    created = float(row["created_at"])
    reply = {
        "reply_before_hold": ({"in_reply_to": GRAPH}, created - 120),
        "could_not_reply": ({"in_reply_to": GRAPH, "could_not": "not_found"}, created + 60),
        "other_thread": ({"in_reply_to": "AAMkSOMEONEELSE="}, created + 60),
    }.get(shape)
    if reply:
        _sql(
            tmp_path,
            "INSERT INTO audit_log (ts, action_type, metadata) VALUES (?,?,?)",
            (_iso(reply[1]), "REPLY_SENT", json.dumps(reply[0])),
        )
    mod._review_one(rev.rows()[0])
    assert [h["reason"] for h in _held(d1)] == ["matter_files_review_expired"] and sent == []
    assert rev.rows()[0]["note"] == ""
    _ledger(tmp_path, d1)
    assert _pages(tmp_path) == ["reply_held:matter_files_review_expired"]


def test_a_ledger_that_cannot_be_read_pages(tmp_path, monkeypatch) -> None:
    """Could not look is never answered."""
    (tmp_path / "audit.db").write_bytes(b"not a database")
    row = {"created_at": time.time(), "message_id": GRAPH, "session_id": f"records:{JOB}"}
    assert review_answered.answered(row) == ""
    monkeypatch.setenv("SMD_AUDIT_DB_PATH", str(tmp_path / "absent.db"))
    assert review_answered.answered(row) == ""
