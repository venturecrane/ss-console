"""A queued records job held at its lane gate writes an audit row (2026-12-07).

The lane gate (``runners/jobs/jobs/lane_proof.py``) notes ``lane_unproven: <key>``
on the job row in the same state, and a same-state record wrote no audit row, so
the ops machine's pickup (``ops-machine/finisher/candidates.py``), which reads only
the ledger, could not tell a noted waiting job from an un-noted one. The drafting
lane's twin is ``test_drafting_lane_held_audit.py``. Each test fails if the line it
defends is removed.
"""

from __future__ import annotations

import json
import sqlite3
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from test_records_verbs import root, seat, submit  # noqa: F401 - seat is the fixture these tests take

KEY = "lane_unproven: matter-records"


def _held(db: str) -> list[tuple[dict, object]]:
    conn = sqlite3.connect(db)
    try:
        rows = conn.execute(
            "SELECT metadata, matter_ref FROM audit_log WHERE action_type='RECORDS_JOB_LANE_HELD' ORDER BY rowid"
        ).fetchall()
    finally:
        conn.close()
    return [(json.loads(m), ref) for m, ref in rows]


def test_a_lane_hold_note_writes_one_row_with_the_job_its_state_and_the_note(seat) -> None:
    """FALSIFIER: drop the same-state audit and the noted job leaves no row."""
    jid = submit(seat["broker"])["job_id"]
    out = root(seat["broker"], "records_job_record", job_id=jid, state="queued", reason=KEY)
    assert out["ok"]
    ((row, ref),) = _held(seat["db"])
    assert row == {"job_id": jid, "state": "queued", "reason": KEY}
    assert ref is None  # SMD's bookkeeping, not an act on the matter: the firm's matter record never lists it


def test_any_other_same_state_record_writes_none(seat) -> None:
    jid = submit(seat["broker"])["job_id"]
    assert root(seat["broker"], "records_job_record", job_id=jid, state="queued", reason="")["ok"]
    assert root(seat["broker"], "records_job_record", job_id=jid, state="queued", stage="parse")["ok"]
    assert _held(seat["db"]) == []
