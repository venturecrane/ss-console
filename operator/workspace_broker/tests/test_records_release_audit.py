"""A records job the firm's workspace hands back writes its own audit row (2026-12-07).

The release edge (running -> queued, ``records_ledger.RELEASE_EDGE``) is a
transition, so it wrote ``RECORDS_JOB_SUBMITTED``: a second submission with no
request on it, which the hourly miss collector (``bin/lib/miss_derive.py``) read
as the job's submission and so blanked the job's request and kind. The release
now writes ``RECORDS_JOB_RELEASED``; the chronology's twin is in
``test_medchron_allowance_overage.py``. Each test fails if the line it defends
is removed.
"""

from __future__ import annotations

import json
import sqlite3
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from test_records_verbs import root, seat, submit  # noqa: F401 - seat is the fixture these tests take

TAKEN = "workrunner: taken by the firm's workspace (matter-records)"
NOTE = "lane_unproven: matter-records"


def _rows(db: str) -> list[tuple[str, dict]]:
    conn = sqlite3.connect(db)
    try:
        rows = conn.execute(
            "SELECT action_type, metadata FROM audit_log WHERE action_type LIKE 'RECORDS_JOB_%' ORDER BY rowid"
        ).fetchall()
    finally:
        conn.close()
    return [(t, json.loads(m)) for t, m in rows]


def test_the_release_writes_released_and_never_a_second_submission(seat) -> None:
    """FALSIFIER: write the release under the waiting state's own type and a
    second RECORDS_JOB_SUBMITTED, with no request on it, lands on the ledger."""
    b = seat["broker"]
    jid = submit(b)["job_id"]
    root(b, "records_job_record", job_id=jid, state="running", reason=TAKEN)
    out = root(b, "records_job_record", job_id=jid, state="queued", reason=NOTE)
    assert out["ok"] and out["job"]["state"] == "queued"
    types = [t for t, _ in _rows(seat["db"])]
    assert types == ["RECORDS_JOB_SUBMITTED", "RECORDS_JOB_RUNNING", "RECORDS_JOB_RELEASED"]
    released = _rows(seat["db"])[-1][1]
    assert (released["job_id"], released["state"], released["prev_state"], released["reason"]) == (
        jid, "queued", "running", NOTE)  # fmt: skip


def test_a_released_job_taken_again_writes_running_again(seat) -> None:
    b = seat["broker"]
    jid = submit(b)["job_id"]
    root(b, "records_job_record", job_id=jid, state="running", reason=TAKEN)
    root(b, "records_job_record", job_id=jid, state="queued", reason=NOTE)
    root(b, "records_job_record", job_id=jid, state="running", reason=TAKEN)
    assert [t for t, _ in _rows(seat["db"])][-2:] == ["RECORDS_JOB_RELEASED", "RECORDS_JOB_RUNNING"]
