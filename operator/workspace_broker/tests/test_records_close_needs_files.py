"""A records job is answered only when its files went (2026-12-02).

THE FAILURE (fields only). A records job ended ``scope_unresolved``; SMD closed
it as answered by hand and an SMD note went to the attorney, but no reply in
the thread carried a file, and the attorney went a day without the records.
The close read as decided work, so nothing listed the job.

Two doors, one rule: SMD's close (``records_job_close``) needs a message this
mailbox sent in the request's thread, after the request arrived, that carries
files, read back from Sent Items; or ``no_files`` saying why none go. And a
held job's review row, once sent, leaves the job held rather than delivered:
its words went, the records did not. Every value here is invented."""

from __future__ import annotations

import json
import sqlite3
import sys
from datetime import timedelta
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))

from test_reply_binding import GRAPH_ID, NOW, RECEIVED, FakeMailbox, _broker, _iso
from workspace_broker.records_verbs import NO_FILES, RecordsVerbs

CLOSE = {"reason": "answered by hand", "source_ref": "vfy_" + "B" * 26}
REVIEW_ID = "fedcba9876543210fedcba98"
DIGEST = "e" * 64


@pytest.fixture
def seat(tmp_path):
    mailbox = FakeMailbox()
    broker = _broker(tmp_path, mailbox)
    broker.records = RecordsVerbs.build(broker, audit_db_path=broker.audit_db_path, queue_dir=str(tmp_path / "q"))
    return broker, mailbox


def root(broker, action, **req):
    return broker.handle({"action": action, **req}, peer_pid=1, peer_uid=0)


def held_job(broker) -> str:
    env = {"trigger": "request", "requester": "chris@firm.example", "message_ref": GRAPH_ID,
           "request_text": "Please send the imaging.", "ack": "none"}  # fmt: skip
    job = broker.records.ledger.submit(env)
    root(broker, "records_job_record", job_id=job, state="running")
    root(broker, "records_job_record", job_id=job, verdict="held", reason="scope_unresolved: no file is named")
    return job


def sent(mailbox, *, files: bool, at: str | None = None) -> None:
    mailbox.sent.append(
        {"id": f"S{len(mailbox.sent)}", "conversationId": "CONV-1", "sentDateTime": at or _iso(NOW),
         "hasAttachments": files}
    )  # fmt: skip


def state(broker, job) -> str:
    return broker.records.ledger.read(job)["state"]


def failed_rows(broker) -> list[dict]:
    conn = sqlite3.connect(broker.audit_db_path)
    try:
        rows = conn.execute("SELECT metadata FROM audit_log WHERE action_type='RECORDS_JOB_FAILED'").fetchall()
    finally:
        conn.close()
    return [json.loads(r[0]) for r in rows]


def test_a_close_with_only_words_in_the_thread_is_refused_and_the_job_stays_held(seat):
    """The incident: a note went, no file did. FALSIFIER: drop the proof from
    ``_close`` and the job closes as answered with the records never sent."""
    broker, mailbox = seat
    job = held_job(broker)
    sent(mailbox, files=False)
    for extra in ({}, {"dry_run": True}):
        with pytest.raises(ValueError, match="the records have not gone and nothing was closed"):
            root(broker, "records_job_close", job_id=job, **CLOSE, **extra)
    assert state(broker, job) == "held" and failed_rows(broker) == []


def test_a_close_with_nothing_sent_at_all_is_refused(seat):
    broker, _mailbox = seat
    job = held_job(broker)
    with pytest.raises(ValueError, match="carries files"):
        root(broker, "records_job_close", job_id=job, **CLOSE)
    assert state(broker, job) == "held"


def test_files_sent_before_the_request_arrived_do_not_answer_it(seat):
    broker, mailbox = seat
    job = held_job(broker)
    sent(mailbox, files=True, at=_iso(NOW - timedelta(hours=5)))  # before RECEIVED
    with pytest.raises(ValueError, match="the records have not gone"):
        root(broker, "records_job_close", job_id=job, **CLOSE)
    assert RECEIVED > mailbox.sent[0]["sentDateTime"]


def test_a_close_after_the_files_went_closes_and_says_so(seat):
    broker, mailbox = seat
    job = held_job(broker)
    sent(mailbox, files=False)
    sent(mailbox, files=True)
    out = root(broker, "records_job_close", job_id=job, **CLOSE)
    assert out["job"]["state"] == "failed" and out["audit"]["files"] == "sent_items"
    (row,) = failed_rows(broker)
    assert row["files"] == "sent_items" and row["reason"] == "closed" and "no_files" not in row


@pytest.mark.parametrize("why", NO_FILES)
def test_a_close_that_sends_no_files_says_why_and_reads_no_mailbox(seat, why):
    broker, mailbox = seat
    job = held_job(broker)
    out = root(broker, "records_job_close", job_id=job, **CLOSE, no_files=why)
    assert out["job"]["state"] == "failed" and failed_rows(broker)[-1]["no_files"] == why
    assert not any("sentitems" in url for _m, url in mailbox.calls)


def test_an_unknown_no_files_reason_is_refused(seat):
    broker, _mailbox = seat
    job = held_job(broker)
    with pytest.raises(ValueError, match="no_files is one of"):
        root(broker, "records_job_close", job_id=job, **CLOSE, no_files="answered_by_email")
    assert state(broker, job) == "held"


def test_a_mailbox_that_cannot_be_read_closes_nothing(seat):
    """Could not look is never "the files went"."""
    broker, mailbox = seat
    job = held_job(broker)
    sent(mailbox, files=True)
    mailbox.inbox_status = 503
    with pytest.raises(ValueError, match="could not read Sent Items"):
        root(broker, "records_job_close", job_id=job, **CLOSE)
    assert state(broker, job) == "held"


def test_a_broker_with_no_mailbox_closes_nothing(seat):
    broker, _mailbox = seat
    job = held_job(broker)
    broker.msgraph = None
    with pytest.raises(ValueError, match="no mailbox read"):
        root(broker, "records_job_close", job_id=job, **CLOSE)
    assert state(broker, job) == "held"


# ---- the review row's own door -----------------------------------------------------------


def in_review(broker, verdict: str) -> str:
    env = {"trigger": "request", "requester": "chris@firm.example", "message_ref": GRAPH_ID,
           "request_text": "Please send the imaging.", "ack": "none"}  # fmt: skip
    job = broker.records.ledger.submit(env)
    root(broker, "records_job_record", job_id=job, state="running")
    extra = {} if verdict == "delivered" else {"reason": "scope_unresolved: no file is named"}
    root(broker, "records_job_record", job_id=job, verdict=verdict,
         delivery={"review_id": REVIEW_ID, "digest": DIGEST}, **extra)  # fmt: skip
    return job


def test_a_held_jobs_row_sent_leaves_the_job_held_not_delivered(seat):
    """FALSIFIER: map ``sent`` to delivered whatever the verdict, and a words
    only reply SMD released records the records as delivered."""
    broker, _mailbox = seat
    job = in_review(broker, "held")
    out = root(broker, "records_job_record", job_id=job, delivery={"status": "sent"})
    assert out["job"]["state"] == "held"
    row = broker.records.ledger.read(job)
    assert row["reason"].startswith("scope_unresolved") and json.loads(row["delivery_json"])["status"] == "sent"


def test_a_delivered_verdicts_row_sent_delivers(seat):
    broker, _mailbox = seat
    job = in_review(broker, "delivered")
    assert root(broker, "records_job_record", job_id=job, delivery={"status": "sent"})["job"]["state"] == "delivered"
