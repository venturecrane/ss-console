"""A records job is answered only when its files went (2026-12-02).

THE FAILURE (fields only). A records job ended ``scope_unresolved``; SMD closed
it as answered by hand and an SMD note went to the attorney, but no reply in
the thread carried a file, and the attorney went a day without the records.
The close read as decided work, so nothing listed the job.

Two doors, one rule. SMD's close (``records_job_close``) names the files it
sent, and passes only when Sent Items shows each one as a FILE attachment
(not inline, not a link) on a message in the request's thread, sent after the
job began (after it entered held, for a held job) and other than the job's own
release; or ``no_files`` says why none went in the thread. Every value here
is invented."""

from __future__ import annotations

import json
import sqlite3
import sys
import urllib.error
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))

from test_reply_binding import GRAPH_ID, NOW, FakeMailbox, _broker, _iso
from workspace_broker.records_verbs import NO_FILES, RecordsVerbs

CLOSE = {"reason": "answered by hand", "source_ref": "vfy_" + "B" * 26}
REVIEW_ID = "fedcba9876543210fedcba98"
DIGEST = "e" * 64
FILE = "#microsoft.graph.fileAttachment"


class Mailbox(FakeMailbox):
    """The fake, plus a Sent Items read that can fail."""

    sent_status: int | None = None

    def __call__(self, request, timeout=None):
        if self.sent_status is not None and "/mailFolders/sentitems/" in request.full_url:
            raise urllib.error.HTTPError(request.full_url, self.sent_status, "x", {}, None)  # type: ignore[arg-type]
        return super().__call__(request, timeout)


@pytest.fixture
def seat(tmp_path):
    mailbox = Mailbox()
    broker = _broker(tmp_path, mailbox)
    broker.records = RecordsVerbs.build(broker, audit_db_path=broker.audit_db_path, queue_dir=str(tmp_path / "q"))
    return broker, mailbox


def root(broker, action, **req):
    return broker.handle({"action": action, **req}, peer_pid=1, peer_uid=0)


def submit(broker, text: str = "Please send the imaging.") -> str:
    env = {"trigger": "request", "requester": "chris@firm.example", "message_ref": GRAPH_ID,
           "request_text": text, "ack": "none"}  # fmt: skip
    job = broker.records.ledger.submit(env)
    root(broker, "records_job_record", job_id=job, state="running")
    return job


def held_job(broker) -> str:
    """Held with no reply sent."""
    job = submit(broker)
    root(broker, "records_job_record", job_id=job, verdict="held", reason="scope_unresolved: no file is named")
    return job


def released_then_held(broker, mailbox, found: list[str]) -> str:
    """A held job whose one reply went with some of the files (SMD's
    ``approve --job``): the reply is marked and noted, and the job stays held."""
    job = held_job(broker)
    sent(mailbox, *found, msg_id="RELEASE")
    ledger = broker.records.ledger
    assert ledger.mark_replied(job, "reply")
    ledger.note_delivery(job, {"reply_message_id": "RELEASE"})
    assert state(broker, job) == "held"
    return job


def began_an_hour_before_it_was_held(broker, job) -> None:
    """Graph dates a send to the second, so a test cannot fit a send between a
    job's start and its hold: move the start back instead."""
    conn = sqlite3.connect(broker.audit_db_path)
    try:
        start = _iso(datetime.now(timezone.utc) - timedelta(hours=1))
        conn.execute("UPDATE records_jobs SET created_at=? WHERE job_id=?", (start, job))
        conn.commit()
    finally:
        conn.close()


def sent(mailbox, *names: str, at: str | None = None, inline: bool = False, kind: str = FILE, msg_id=None) -> None:
    attachments = [{"@odata.type": kind, "name": n, "isInline": inline} for n in names]
    mailbox.sent.append(
        {"id": msg_id or f"S{len(mailbox.sent)}", "conversationId": "CONV-1", "sentDateTime": at or later(),
         "hasAttachments": bool(names) and not inline, "attachments": attachments}
    )  # fmt: skip


def later() -> str:
    """A send dated after the job began and after it was held (Graph dates to the second)."""
    return _iso(datetime.now(timezone.utc) + timedelta(minutes=1))


def state(broker, job) -> str:
    return broker.records.ledger.read(job)["state"]


def failed_rows(broker) -> list[dict]:
    conn = sqlite3.connect(broker.audit_db_path)
    try:
        rows = conn.execute("SELECT metadata FROM audit_log WHERE action_type='RECORDS_JOB_FAILED'").fetchall()
    finally:
        conn.close()
    return [json.loads(r[0]) for r in rows]


def refused(broker, job, match: str, **req) -> str:
    with pytest.raises(ValueError, match=match) as exc:
        root(broker, "records_job_close", job_id=job, **{**CLOSE, **req})
    assert state(broker, job) in ("held", "review") and failed_rows(broker) == []
    return str(exc.value)


# ---- the proof is the named files, on a message SMD sent after the job began ------------


def test_a_close_with_only_words_in_the_thread_is_refused_and_the_job_stays_held(seat):
    """The incident: a note went, no file did. FALSIFIER: drop the proof from
    ``_close`` and the job closes as answered with the records never sent."""
    broker, mailbox = seat
    job = held_job(broker)
    sent(mailbox)
    for extra in ({}, {"dry_run": True}):
        refused(broker, job, "the records have not gone and nothing was closed", files=["MRI report.pdf"], **extra)


def test_a_close_that_names_no_files_is_refused(seat):
    broker, _mailbox = seat
    job = held_job(broker)
    refused(broker, job, "name the files sent")


def test_a_signature_logo_is_not_the_records(seat):
    """A words-only note whose signature carries a picture: Graph lists it as
    an attachment. FALSIFIER: count every attachment (or ``hasAttachments``)
    and the logo answers the request."""
    broker, mailbox = seat
    job = held_job(broker)
    sent(mailbox, "logo.png", inline=True)
    sent(mailbox, "Imaging folder", kind="#microsoft.graph.referenceAttachment")
    refused(broker, job, "carries imaging folder, logo.png", files=["logo.png", "Imaging folder"])


def test_files_sent_before_the_job_began_do_not_answer_it(seat):
    """An earlier request in the same thread had its own files."""
    broker, mailbox = seat
    sent(mailbox, "MRI report.pdf", at=_iso(NOW - timedelta(hours=1)))
    job = held_job(broker)
    refused(broker, job, "carries mri report.pdf", files=["MRI report.pdf"])


def test_a_close_after_the_named_files_went_closes_and_says_so(seat):
    broker, mailbox = seat
    job = held_job(broker)
    sent(mailbox)
    sent(mailbox, "MRI report.pdf", "X-ray.pdf")
    out = root(broker, "records_job_close", job_id=job, **CLOSE, files=["mri REPORT.pdf", "X-ray.pdf"])
    assert out["job"]["state"] == "failed" and out["audit"]["files_proof"] == "sent_items"
    (row,) = failed_rows(broker)
    assert row["files"] == ["mri report.pdf", "x-ray.pdf"] and row["reason"] == "closed" and "no_files" not in row


def test_the_partial_send_that_left_the_job_held_does_not_close_it(seat):
    """Two files of five went in the held job's own reply: neither that reply
    nor anything sent before the hold is proof the other three went.
    FALSIFIER: drop the release skip and the held bound from ``files_sent``
    and naming all five closes with three owed."""
    broker, mailbox = seat
    job = released_then_held(broker, mailbox, ["Scan 1.pdf", "Scan 2.pdf"])
    began_an_hour_before_it_was_held(broker, job)
    sent(mailbox, "Scan 3.pdf", at=_iso(datetime.now(timezone.utc) - timedelta(minutes=30)))  # before the hold
    rest = ["Scan 3.pdf", "Scan 4.pdf", "Scan 5.pdf"]
    refused(broker, job, "carries scan 1.pdf, scan 2.pdf", files=["Scan 1.pdf", "Scan 2.pdf", *rest])
    refused(broker, job, "carries scan 3.pdf, scan 4.pdf, scan 5.pdf", files=rest)
    sent(mailbox, *rest)
    assert root(broker, "records_job_close", job_id=job, **CLOSE, files=rest)["job"]["state"] == "failed"


def test_the_hold_is_dated_by_held_at_not_by_a_later_note(seat):
    """A same-state note (a cents or stage update) moves ``updated_at`` while
    the job stays held, so the hold is read from ``held_at``, written in the
    held transition. FALSIFIER: read the hold from ``updated_at`` and the files
    SMD sent between the hold and the note stop counting."""
    broker, mailbox = seat
    job = held_job(broker)
    ledger = broker.records.ledger
    held_at = json.loads(ledger.read(job)["delivery_json"])["held_at"]
    assert held_at == ledger.read(job)["updated_at"]
    sent(mailbox, "MRI report.pdf")  # a minute after the hold
    an_hour_on = _iso(datetime.now(timezone.utc) + timedelta(hours=1))
    ledger._now = lambda: an_hour_on
    root(broker, "records_job_record", job_id=job, cents=7)  # a note, an hour later
    row = ledger.read(job)
    assert row["state"] == "held" and row["updated_at"] == an_hour_on
    assert json.loads(row["delivery_json"])["held_at"] == held_at
    assert root(broker, "records_job_close", job_id=job, **CLOSE, files=["MRI report.pdf"])["job"]["state"] == "failed"


def test_a_job_held_before_held_at_existed_is_dated_by_updated_at(seat):
    """FALSIFIER: no fallback, and a job held before this shipped counts any
    send since it began, the partial send that held it included."""
    broker, mailbox = seat
    job = held_job(broker)
    began_an_hour_before_it_was_held(broker, job)
    conn = sqlite3.connect(broker.audit_db_path)
    try:
        conn.execute("UPDATE records_jobs SET delivery_json=NULL, updated_at=? WHERE job_id=?", (later(), job))
        conn.commit()
    finally:
        conn.close()
    sent(mailbox, "MRI report.pdf", at=_iso(datetime.now(timezone.utc) - timedelta(minutes=30)))  # began < it < held
    refused(broker, job, "carries mri report.pdf", files=["MRI report.pdf"])


def test_a_sent_recorded_twice_on_a_held_verdict_is_harmless(seat):
    """The runner retries a lost record. A held verdict's row, sent, recorded
    twice: the job ends as the ledger always ended it (delivered), the second
    record is a note, not a move, and writes no second audit row. (The move
    back to held, review -> held, is out of this change: a retried ``sent`` on
    a job back in held was refused, so the runner failed the job.)"""
    broker, _mailbox = seat
    job = submit(broker)
    root(broker, "records_job_record", job_id=job, verdict="held", reason="scope_unresolved: no file is named",
         delivery={"review_id": REVIEW_ID, "digest": DIGEST})  # fmt: skip
    first = root(broker, "records_job_record", job_id=job, delivery={"status": "sent"})
    again = root(broker, "records_job_record", job_id=job, delivery={"status": "sent"})
    assert first["ok"] and again["ok"] and first["job"]["state"] == again["job"]["state"] == "delivered"
    conn = sqlite3.connect(broker.audit_db_path)
    try:
        moves = conn.execute(
            "SELECT action_type FROM audit_log WHERE action_type LIKE 'RECORDS_JOB_%' AND metadata LIKE ?",
            ('%"prev_state":"review"%',),
        ).fetchall()
    finally:
        conn.close()
    assert len(moves) == 1


# ---- the request's thread, wherever the request sits now ---------------------------------


def test_a_request_moved_out_of_the_inbox_still_closes_on_its_thread(seat):
    """FALSIFIER: find the thread through the Inbox-only lookup and a request
    filed into a folder can never be closed honestly."""
    broker, mailbox = seat
    mailbox.message["parentFolderId"] = "ARCHIVE-FOLDER"
    job = held_job(broker)
    sent(mailbox, "MRI report.pdf")
    assert root(broker, "records_job_close", job_id=job, **CLOSE, files=["MRI report.pdf"])["job"]["state"] == "failed"


def test_the_thread_noted_at_submit_outlives_the_request(seat):
    broker, mailbox = seat
    assert broker.records._conversation_of(GRAPH_ID) == "CONV-1"
    job = held_job(broker)
    broker.records.ledger.note_delivery(job, {"conversation_id": "CONV-1"})
    mailbox.present = False  # the request was deleted
    sent(mailbox, "MRI report.pdf")
    assert root(broker, "records_job_close", job_id=job, **CLOSE, files=["MRI report.pdf"])["job"]["state"] == "failed"


def test_a_thread_that_cannot_be_read_closes_nothing(seat):
    broker, mailbox = seat
    job = held_job(broker)
    mailbox.present = False
    sent(mailbox, "MRI report.pdf")
    refused(broker, job, "could not read Sent Items", files=["MRI report.pdf"])


# ---- the closes that send no files in the thread, and what the refusal says ---------------


@pytest.mark.parametrize("why", NO_FILES)
def test_a_close_that_sends_no_files_says_why_and_reads_no_mailbox(seat, why):
    broker, mailbox = seat
    job = held_job(broker)
    out = root(broker, "records_job_close", job_id=job, **CLOSE, no_files=why)
    assert out["job"]["state"] == "failed" and failed_rows(broker)[-1]["no_files"] == why
    assert not any("sentitems" in url for _m, url in mailbox.calls)


def test_records_sent_outside_the_thread_close_only_with_their_evidence(seat):
    """SMD handed the records over another way: the close names it and carries
    the evidence, and no mailbox is searched for it."""
    broker, mailbox = seat
    job = held_job(broker)
    refused(broker, job, "source_ref", source_ref="", no_files="delivered_outside_thread")
    out = root(broker, "records_job_close", job_id=job, **CLOSE, no_files="delivered_outside_thread")
    (row,) = failed_rows(broker)
    assert out["job"]["state"] == "failed"
    assert row["no_files"] == "delivered_outside_thread" and row["source_ref"] == CLOSE["source_ref"]
    assert not any("sentitems" in url for _m, url in mailbox.calls)


def test_the_refusal_names_the_way_out(seat):
    """Every refusal names a delivery outside the thread and what counts as one.
    FALSIFIER: drop it from ``_how`` and SMD is told only to send in the thread."""
    broker, _mailbox = seat
    job = held_job(broker)
    for words in (refused(broker, job, "nothing was closed", files=["MRI report.pdf"]), refused(broker, job, "name")):
        assert "approve --job" in words and "--no-job" not in words
        assert "no_files delivered_outside_thread" in words
        assert "send-as, Gmail, a share link, a fresh message" in words


def test_a_released_jobs_refusal_says_to_send_with_no_job(seat):
    """The job's own reply already went, so its one reply is taken
    (``records_reply.REPLY_KEY``): the files go as SMD's own reply. FALSIFIER:
    one wording for every job and SMD is sent to ``--job``, which is refused."""
    broker, mailbox = seat
    job = released_then_held(broker, mailbox, ["Scan 1.pdf"])
    words = refused(broker, job, "nothing was closed", files=["Scan 2.pdf"])
    assert "approve --no-job" in words and "the job's one reply is taken" in words
    assert "no_files delivered_outside_thread" in words


def test_an_unknown_no_files_reason_is_refused(seat):
    broker, _mailbox = seat
    job = held_job(broker)
    refused(broker, job, "no_files is one of", no_files="answered_by_email")


def test_a_mailbox_that_cannot_be_read_closes_nothing(seat):
    """Could not look is never "the files went"."""
    broker, mailbox = seat
    job = held_job(broker)
    broker.records.ledger.note_delivery(job, {"conversation_id": "CONV-1"})
    sent(mailbox, "MRI report.pdf")
    mailbox.sent_status = 503
    refused(broker, job, "could not read Sent Items", files=["MRI report.pdf"])


def test_a_broker_with_no_mailbox_closes_nothing(seat):
    broker, _mailbox = seat
    job = held_job(broker)
    broker.msgraph = None
    refused(broker, job, "no mailbox read", files=["MRI report.pdf"])


# ---- the job's own release ------------------------------------------------------------


def test_the_jobs_own_release_is_never_the_proof(seat):
    """A job closed from review whose release went before the runner recorded
    it: that message is the job's answer, not SMD's delivery. FALSIFIER: drop
    the ``reply_message_id`` skip and the release proves itself."""
    from workspace_broker.records_verbs import files_sent

    broker, mailbox = seat
    sent(mailbox, "Scan 1.pdf", msg_id="RELEASE")
    sent(mailbox, "Scan 2.pdf")
    row = {"state": "review", "message_ref": GRAPH_ID, "created_at": _iso(NOW - timedelta(hours=1)),
           "delivery_json": json.dumps({"conversation_id": "CONV-1", "reply_message_id": "RELEASE"})}  # fmt: skip
    assert files_sent(broker.msgraph, row) == {"scan 2.pdf"}


def test_a_records_release_notes_its_sent_items_id(tmp_path, monkeypatch):
    """The close leaves the job's own release out by its Sent Items id, so the
    release records it. FALSIFIER: drop the note in ``records_reply`` and the
    job carries no id to leave out. (The fake mailbox does not locate the sent
    copy, so the send's result is given the id the real lookup returns.)"""
    from test_reply_once_records_and_medchron import _db, _records_job, _release
    from workspace_broker import records_reply
    from workspace_broker.records_store import RecordsLedger

    real = records_reply.dispatch_transmit
    monkeypatch.setattr(
        records_reply, "dispatch_transmit", lambda *a, **k: {**real(*a, **k), "graph_message_id": "SENT-COPY"}
    )
    job = _records_job(tmp_path)
    assert _release(_broker(tmp_path, FakeMailbox()), job)["ok"] is True
    row = RecordsLedger(_db(tmp_path)).read(job)
    assert json.loads(row["delivery_json"])["reply_message_id"] == "SENT-COPY"
