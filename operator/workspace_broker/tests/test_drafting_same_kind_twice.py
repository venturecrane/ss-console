"""Two documents of the same kind from one email (``drafting_ask.py``, 2026-12-03).

One firm email asked for two memos on one matter; the ledger allowed one live
draft per (email, class), so the second was ``already_queued`` and never
started. A submit now names which document it is (``subject``, in the email's
own words); code checks the words and keys the job on them. Identical
arguments are always a retry, and a submit with no subject is one job per
email and class, as before. Each test fails if the line it names is removed."""

from __future__ import annotations

import json
import sqlite3
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from workspace_broker import drafting_ask
from workspace_broker.drafting_ledger import CREATE_SQL, DraftingLedger, SubmitRefused
from workspace_broker.tests.test_drafting_verbs import OTHER_MATTER, call, queued, seat, submit  # noqa: F401 - seat is the pytest fixture these tests take by name

MATTER = "b041dd06-30a4-4c1f-912b-27724bd77a64"
REF = "<CA1x2y3z@mail.firm.example>"
TWO_MEMOS = (
    "Please prepare a memo on whether the release bars the claim. Also a memo on the "
    "comparative fault allocation. Both on 900201."
)
#: r140's probe: the noun twice, one memo.
ONE_MEMO = "Please draft a memo on the statute of limitations. Base the memo on the attached notes."
RELEASE, FAULT = "whether the release bars the claim", "the comparative fault allocation"


def _memo(broker, text: str = TWO_MEMOS, subject: str | None = None, **over):
    if subject is not None:
        over["subject"] = subject
    return submit(broker, document_class="memo", request_text=text, request_ref=REF, **over)


def _rows(db: str) -> list[tuple]:
    conn = sqlite3.connect(db)
    try:
        return conn.execute("SELECT ask_no, subject, state FROM drafting_jobs ORDER BY ask_no").fetchall()
    finally:
        conn.close()


def test_a_retried_one_memo_email_starts_one_job(seat) -> None:
    """r140's probe: the email names "memo" twice. FALSIFIER: count the noun's
    mentions and the retry starts a second billed job."""
    broker, db, _yaml, queue = seat
    first, again = _memo(broker, ONE_MEMO), _memo(broker, ONE_MEMO)
    assert first["accepted"] is True
    assert again["accepted"] is False and again["code"] == "already_queued" and again["job_id"] == first["job_id"]
    assert len(queued(queue)) == 1 and len(_rows(db)) == 1


def test_two_memos_with_their_subjects_are_both_accepted_and_queued(seat) -> None:
    """FALSIFIER: key the duplicate read on (email, class) alone and the second
    memo is ``already_queued``."""
    broker, db, _yaml, queue = seat
    one, two = _memo(broker, subject=RELEASE), _memo(broker, subject=FAULT)
    assert one["accepted"] is True and two["accepted"] is True and one["job_id"] != two["job_id"]
    assert _rows(db) == [
        (0, "bars claim release whether", "submitted"),
        (1, "allocation comparative fault", "submitted"),
    ]
    files = {json.loads(p.read_text())["job_id"]: json.loads(p.read_text()) for p in queued(queue)}
    assert files[one["job_id"]]["subject"] == RELEASE and "ask_no" not in files[one["job_id"]]
    assert files[two["job_id"]]["subject"] == FAULT and files[two["job_id"]]["ask_no"] == 1


def test_identical_arguments_are_always_a_retry(seat) -> None:
    """FALSIFIER: start a job for any subject and a retried call with the same
    subject starts a third memo."""
    broker, db, _yaml, queue = seat
    one, _two = _memo(broker, subject=RELEASE), _memo(broker, subject=FAULT)
    again = _memo(broker, subject="  Whether the RELEASE bars the claim ")
    assert again["code"] == "already_queued" and again["job_id"] == one["job_id"]
    assert len(queued(queue)) == 2 and len(_rows(db)) == 2


def test_with_no_subject_one_job_per_email_and_kind(seat) -> None:
    """As main: a second submit with no subject is the first again, even when
    the first named one."""
    broker, *_ = seat
    first = _memo(broker, subject=RELEASE)
    again = _memo(broker)
    assert again["code"] == "already_queued" and again["job_id"] == first["job_id"]


@pytest.mark.parametrize(
    "subject,why",
    [("the statute of repose", "does not say"), ("the defendant", "issue or the party"), ("x" * 201, "at most")],
)
def test_a_subject_the_email_does_not_name_is_the_models_to_correct(seat, subject, why) -> None:
    """FALSIFIER: take the subject on the model's word and a made-up issue
    starts a billed job."""
    broker, _db, _yaml, queue = seat
    out = _memo(broker, ONE_MEMO, subject=subject)
    assert out["accepted"] is False and out["code"] == "envelope_invalid" and why in out["reason"]
    assert queued(queue) == []


def test_a_memo_from_another_email_still_meets_the_running_draft(seat) -> None:
    """Today's rule kept. FALSIFIER: drop the email from the underway read and
    another email starts a second memo beside it."""
    broker, *_ = seat
    first = _memo(broker, subject=RELEASE)
    other = submit(broker, document_class="memo", request_ref="<other@mail.firm.example>", request_text=TWO_MEMOS)
    assert other["accepted"] is False and other["code"] == "underway" and other["job_id"] == first["job_id"]


def test_a_second_matter_in_one_email_is_its_own_job(seat) -> None:
    """The "one email starts one draft of each kind" refusal is retired.
    FALSIFIER: leave the matter out of the duplicate read."""
    broker, *_ = seat
    first = submit(broker, request_ref=REF)
    second = submit(broker, request_ref=REF, matter={"id": OTHER_MATTER, "number": "900202"})
    assert first["accepted"] is True and second["accepted"] is True
    again = submit(broker, request_ref=REF, matter={"id": OTHER_MATTER, "number": "900202"})
    assert again["code"] == "already_queued" and again["queued_matter_number"] == "900202"


def test_a_job_with_no_subject_writes_the_queue_file_as_before(seat) -> None:
    """FALSIFIER: always write ``subject`` or ``ask_no`` and every job's queue
    file moves."""
    broker, _db, _yaml, queue = seat
    _memo(broker, ONE_MEMO)
    (record,) = [json.loads(p.read_text()) for p in queued(queue)]
    assert "ask_no" not in record and "subject" not in record and record["request_text"] == ONE_MEMO


def test_the_new_key_builds_over_old_rows(tmp_path) -> None:
    """An existing seat's table, made under the (email, class) key, gains the
    columns and the new key on its next open. FALSIFIER: create the new index
    before the columns exist and the upgrade raises."""
    db = str(tmp_path / "old.db")
    conn = sqlite3.connect(db)
    conn.execute(CREATE_SQL)
    conn.execute(
        "CREATE UNIQUE INDEX uq_drafting_jobs_request_ref_class_live "
        "ON drafting_jobs(request_ref, document_class) WHERE state != 'failed'"
    )
    conn.execute(
        "INSERT INTO drafting_jobs (id, created_at, updated_at, state, matter_id, matter_number, "
        "file_to_matter_id, document_class, requester, request_ref, envelope_digest) "
        "VALUES ('01OLD','t','t','running',?, '900201', ?, 'memo', 'a@b.example', ?, 'd')",
        (MATTER, MATTER, REF),
    )
    conn.commit()
    conn.close()
    ledger = DraftingLedger(db, tmp_path / "q")
    assert (ledger.read("01OLD")["ask_no"], ledger.read("01OLD")["subject"]) == (0, "")
    conn = sqlite3.connect(db)
    names = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='index'")}
    conn.close()
    assert "uq_drafting_jobs_request_subject_live" in names and "uq_drafting_jobs_request_ref_class_live" not in names
    env = {
        "matter": {"id": MATTER, "number": "900201"},
        "file_to": None,
        "requested_by": "admin@firm.example",
        "request_ref": REF,
        "request_text": TWO_MEMOS,
        "document_class": "memo",
    }
    with pytest.raises(SubmitRefused):
        ledger.submit(env)  # no subject: the old job is this email's memo
    assert ledger.submit(env | {"subject": FAULT})  # the email's second memo takes number 1


def test_a_failed_memo_resumes_beside_its_emails_other_memo(seat) -> None:
    """FALSIFIER: drop the email from the resume's underway read, or the
    subject from its duplicate read, and the failed memo can never resume."""
    broker, *_ = seat
    one, two = _memo(broker, subject=RELEASE), _memo(broker, subject=FAULT)
    call(broker, "drafting_job_record", uid=0, job_id=one["job_id"], state="running", fields={})
    call(broker, "drafting_job_record", uid=0, job_id=one["job_id"], state="failed", fields={"cents": 10})
    out = call(broker, "drafting_job_resume", uid=0, job_id=one["job_id"], reason="fixed the reader", by="staff")
    assert out["queued"] is True and two["accepted"] is True


def test_a_reply_carries_the_number_and_subject_only_when_set(seat) -> None:
    """Every job with no subject replies byte for byte as it did. FALSIFIER:
    return the raw row and every root status reply gains both."""
    broker, *_ = seat
    plain = submit(broker, request_ref="<plain@mail.firm.example>", matter={"id": OTHER_MATTER, "number": "900202"})
    one, two = _memo(broker, subject=RELEASE), _memo(broker, subject=FAULT)
    status = [call(broker, "drafting_job_status", uid=0, job_id=j["job_id"])["job"] for j in (plain, one, two)]
    assert "ask_no" not in status[0] and "subject" not in status[0]
    assert "ask_no" not in status[1] and status[1]["subject"] == "bars claim release whether"
    assert status[2]["ask_no"] == 1


def test_key_is_the_subjects_words() -> None:
    assert drafting_ask.key(" The Release ") == drafting_ask.key("release") == "release"
