"""Two documents of the same kind from one email (``drafting_ask.py``, 2026-12-03).

One firm email asked for two memos on one matter; the ledger allowed one live
draft per (email, class), so the second was ``already_queued`` and never
started. Code now reads the email: a second job of the class on the matter is
accepted only when the email names a different party served or a different
subject. Each test fails if the line it names is removed."""

from __future__ import annotations

import json
import sqlite3
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from workspace_broker import drafting_ask, smd_owed
from workspace_broker.drafting_ledger import CREATE_SQL, DraftingLedger, SubmitRefused
from workspace_broker.tests.test_drafting_verbs import OTHER_MATTER, call, queued, seat, submit  # noqa: F401 - seat is the pytest fixture these tests take by name

MATTER = "b041dd06-30a4-4c1f-912b-27724bd77a64"
REF = "<CA1x2y3z@mail.firm.example>"
TWO_MEMOS = (
    "Please prepare a memo on whether the release bars the claim. Also a memo on the "
    "comparative fault allocation. Both on 900201."
)
ONE_MEMO = "Please prepare a memo on whether the release bars the claim for 900201."
TWO_PARTIES = "Please prepare sets of discovery to the school district and sets of discovery to the bus company."


def _memo(broker, text: str = TWO_MEMOS, **over):
    return submit(broker, document_class="memo", request_text=text, request_ref=REF, **over)


def _rows(db: str) -> list[tuple]:
    conn = sqlite3.connect(db)
    try:
        return conn.execute("SELECT ask_no, state FROM drafting_jobs ORDER BY ask_no").fetchall()
    finally:
        conn.close()


@pytest.mark.parametrize(
    "text,label,want",
    [
        (TWO_MEMOS, "a memo", 2),
        (ONE_MEMO, "a memo", 1),
        ("Please prepare a memo on the release. In the memo on the release issue, cite the policy.", "a memo", 1),
        ("Please prepare a memo.", "a memo", 1),
        (TWO_PARTIES, "propounded discovery", 2),
        ("Please prepare sets of discovery to the school district.", "propounded discovery", 1),
        ("Cut the special interrogatories to the most important 35.", "propounded discovery", 1),
        ("Please draft a mediation brief on liability and a mediation brief on damages.", "a mediation brief", 2),
    ],
)
def test_code_counts_the_documents_the_email_names(text, label, want) -> None:
    """FALSIFIER: count every mention of the noun and "the memo on the release
    issue" becomes a second memo; drop the party read and two parties are one."""
    assert drafting_ask.asks_in(text, label) == want


def test_two_memos_on_one_matter_are_both_accepted_and_queued(seat) -> None:
    """Example 1. FALSIFIER: key the duplicate read on (email, class) alone and
    the second memo is ``already_queued``."""
    broker, db, _yaml, queue = seat
    one, two = _memo(broker), _memo(broker)
    assert one["accepted"] is True and two["accepted"] is True and one["job_id"] != two["job_id"]
    # Both wait in the queue; the lane runs one job at a time.
    assert _rows(db) == [(0, "submitted"), (1, "submitted")]
    files = {json.loads(p.read_text())["job_id"]: json.loads(p.read_text()) for p in queued(queue)}
    assert "ask_no" not in files[one["job_id"]] and files[two["job_id"]]["ask_no"] == 1


def test_the_same_email_resent_starts_nothing_more(seat) -> None:
    """Example 2: a re-woken turn submits both memos again. FALSIFIER: accept a
    submit whenever the email names two and a resend starts a third memo."""
    broker, db, _yaml, queue = seat
    first, _second = _memo(broker), _memo(broker)
    again = _memo(broker)
    assert (
        again["accepted"] is False and again["code"] == "already_queued" and again["queued_matter_number"] == "900201"
    )
    assert len(queued(queue)) == 2 and len(_rows(db)) == 2


def test_an_email_naming_one_memo_starts_one(seat) -> None:
    """Otherwise it is the same ask: today's rule, kept."""
    broker, *_ = seat
    first = _memo(broker, ONE_MEMO)
    again = _memo(broker, ONE_MEMO)
    assert first["accepted"] is True and again["code"] == "already_queued" and again["job_id"] == first["job_id"]


def test_a_memo_from_another_email_still_meets_the_running_draft(seat) -> None:
    """Example 3, today's rule kept. FALSIFIER: drop the email from the
    underway read and another email starts a second memo beside it."""
    broker, *_ = seat
    first = _memo(broker)
    other = submit(broker, document_class="memo", request_ref="<other@mail.firm.example>", request_text=TWO_MEMOS)
    assert other["accepted"] is False and other["code"] == "underway" and other["job_id"] == first["job_id"]


def test_a_second_matter_in_one_email_is_its_own_job(seat) -> None:
    """Example 5. The "one email starts one draft of each kind" refusal is
    retired. FALSIFIER: leave the matter out of the duplicate read."""
    broker, *_ = seat
    first = submit(broker, request_ref=REF)
    second = submit(broker, request_ref=REF, matter={"id": OTHER_MATTER, "number": "900202"})
    assert first["accepted"] is True and second["accepted"] is True
    again = submit(broker, request_ref=REF, matter={"id": OTHER_MATTER, "number": "900202"})
    assert again["code"] == "already_queued" and again["queued_matter_number"] == "900202"


def test_one_accepted_memo_leaves_the_others_owed_item_open(tmp_path) -> None:
    """Example 4. FALSIFIER: drop ``keep`` and the first memo's job closes the
    item SMD owes for the second."""
    db = str(tmp_path / "audit.db")
    env = {"matter": {"id": MATTER, "number": "900201"}, "request_ref": REF, "document_class": "memo"}
    for _ in range(2):
        assert smd_owed.owe_drafting(db, lambda r: 1, env, "lane_not_enabled") is True
    assert smd_owed.close_for_job(db, REF, "memo", "900201", "01JOB1", keep=1) == 1
    assert smd_owed.close_for_job(db, REF, "memo", "900201", "01JOB2") == 1
    assert smd_owed.close_for_job(db, REF, "memo", "900201", "01JOB3") == 0


def test_the_verb_keeps_one_owed_item_per_memo_still_to_start(seat) -> None:
    broker, db, *_ = seat
    env = {"matter": {"id": MATTER, "number": "900201"}, "request_ref": REF, "document_class": "memo"}
    for _ in range(2):
        smd_owed.owe_drafting(db, lambda r: 1, env, "lane_not_enabled")
    _memo(broker)
    assert len(smd_owed.open_items(db)["owed"]) == 1
    _memo(broker)
    assert smd_owed.open_items(db)["owed"] == []


def test_a_job_numbered_0_writes_the_queue_file_as_before(seat) -> None:
    """Example 6, the broker's half. FALSIFIER: always write ``ask_no`` and
    every first job's queue file moves."""
    broker, _db, _yaml, queue = seat
    _memo(broker, ONE_MEMO)
    (record,) = [json.loads(p.read_text()) for p in queued(queue)]
    assert "ask_no" not in record and record["request_text"] == ONE_MEMO


def test_the_new_key_builds_over_old_rows_and_keeps_them_number_0(tmp_path) -> None:
    """An existing seat's table, made under the (email, class) key, gains the
    column and the new key on its next open. FALSIFIER: create the new index
    before the column exists and the upgrade raises."""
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
    assert ledger.read("01OLD")["ask_no"] == 0
    conn = sqlite3.connect(db)
    names = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='index'")}
    conn.close()
    assert "uq_drafting_jobs_request_ask_live" in names and "uq_drafting_jobs_request_ref_class_live" not in names
    env = {
        "matter": {"id": MATTER, "number": "900201"},
        "file_to": None,
        "requested_by": "admin@firm.example",
        "request_ref": REF,
        "request_text": TWO_MEMOS,
        "document_class": "memo",
    }
    assert ledger.submit(env)  # the email's second memo takes number 1
    with pytest.raises(SubmitRefused):
        ledger.submit(env)


def test_a_failed_memo_resumes_beside_its_emails_other_memo(seat) -> None:
    """FALSIFIER: drop the email from the resume's underway read, or the
    number from its duplicate read, and the failed memo can never resume."""
    broker, *_ = seat
    one, two = _memo(broker), _memo(broker)
    call(broker, "drafting_job_record", uid=0, job_id=one["job_id"], state="running", fields={})
    call(broker, "drafting_job_record", uid=0, job_id=one["job_id"], state="failed", fields={"cents": 10})
    out = call(broker, "drafting_job_resume", uid=0, job_id=one["job_id"], reason="fixed the reader", by="staff")
    assert out["queued"] is True and two["accepted"] is True


def test_a_reply_carries_the_number_only_above_0(seat) -> None:
    """Every first job's reply is byte for byte what it was. FALSIFIER: return
    the raw row and every root status reply gains ``ask_no``."""
    broker, *_ = seat
    one, two = _memo(broker), _memo(broker)
    first = call(broker, "drafting_job_status", uid=0, job_id=one["job_id"])["job"]
    second = call(broker, "drafting_job_status", uid=0, job_id=two["job_id"])["job"]
    assert "ask_no" not in first and second["ask_no"] == 1
