"""``filed_record`` (filed_record.py): whether each job asked for in a thread is
filed, read from what the filing wrote, never from a job row's state alone.

The replays, with invented names and ids: a litigation status list that stopped
and SMD filed by hand (2026-12-03, the follow-up answered with "whose cases");
a joint demand whose job stopped and SMD filed by hand, recorded with a
delivery proof (the reply that said nothing was filed); and the true reply
the old check held, a revision still running beside the filed first version.
"""

from __future__ import annotations

import json
import sqlite3
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from workspace_broker import filed_record, thread_recent
from workspace_broker.audit_ledger import CREATE_TABLE_SQL
from workspace_broker.drafting_ledger import DraftingLedger
from workspace_broker.litigation_ledger import LitigationLedger
from workspace_broker.records_ledger import CREATE_SQL as RECORDS_SQL

REF = "<thread-1@mail.firm.example>"
OTHER = "<thread-2@mail.firm.example>"
MATTER = "a1b2c3d4-0000-4000-8000-000000000001"
LIBRARY = "a1b2c3d4-0000-4000-8000-0000000000ff"
SINCE = "2026-01-01T00:00:00.000Z"


def _db(tmp_path: Path) -> str:
    db = str(tmp_path / "audit.db")
    DraftingLedger(db, tmp_path / "q1").ensure_schema()
    LitigationLedger(db, db + ".q").ensure_schema()
    conn = sqlite3.connect(db)
    conn.execute(RECORDS_SQL)
    conn.execute(CREATE_TABLE_SQL)
    conn.commit()
    conn.close()
    return db


def _exec(db: str, sql: str, args: tuple) -> None:
    conn = sqlite3.connect(db)
    try:
        conn.execute(sql, args)
        conn.commit()
    finally:
        conn.close()


def _drafting(db: str, jid: str, state: str, *, ref: str = REF, at: str = "2026-12-03T16:00:00.000Z") -> None:
    _exec(
        db,
        "INSERT INTO drafting_jobs (id, created_at, updated_at, state, matter_id, matter_number, file_to_matter_id, "
        "document_class, requester, request_ref, envelope_digest, delivery_json) VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
        (
            jid,
            at,
            at,
            state,
            MATTER,
            "900417",
            MATTER,
            "demand_letter",
            "a@firm.example",
            ref,
            "d",
            json.dumps({"files": [{"name": f"{jid}.docx"}]}) if state == "delivered" else None,
        ),
    )


def _litigation(db: str, jid: str, state: str, at: str = "2026-12-03T16:00:00.000Z") -> None:
    _exec(
        db,
        "INSERT INTO litigation_jobs (id, created_at, updated_at, state, trigger, requester, request_ref, scope_key, "
        "scope_json, file_to_matter_id, envelope_digest) VALUES (?,?,?,?,?,?,?,?,?,?,?)",
        (
            jid,
            at,
            at,
            state,
            "request",
            "p@firm.example",
            REF,
            "k",
            json.dumps({"people": {"names": ["Dana Example"]}}),
            LIBRARY,
            "d",
        ),
    )


def _records(db: str, jid: str, state: str, at: str = "2026-12-03T16:00:00.000Z") -> None:
    _exec(
        db,
        "INSERT INTO records_jobs (job_id, request_ref, message_ref, matter_id, requester, state, created_at, "
        "updated_at, trigger, ack, envelope_digest) VALUES (?,?,?,?,?,?,?,?,?,?,?)",
        (jid, REF, "m-" + jid, MATTER, "a@firm.example", state, at, at, "request", "a", "d"),
    )


def _audit(db: str, n: int, ts: str, action: str, actor: str, matter: str | None, meta: dict) -> None:
    _exec(
        db,
        "INSERT INTO audit_log (id, ts, action_type, actor, matter_ref, metadata) VALUES (?,?,?,?,?,?)",
        (f"r{n}", ts, action, actor, matter, json.dumps(meta)),
    )


def _upload(db: str, n: int, ts: str, matter: str, *, actor: str = "scott", status: int = 200, error: str = "") -> None:
    meta = {
        "phase": "result",
        "method": "PUT",
        "path": f"/matters/{matter}/documents/files/f{n}/content",
        "status": status,
        "write_id": f"w{n}",
    }
    if error:
        meta["error"] = error
    _audit(db, n, ts, "SMOKEBALL_WRITE", actor, matter, meta)


def _filed(db: str, refs: tuple[str, ...] = (REF,)) -> dict[str, str]:
    return {j["job_id"]: j["filed"] for j in filed_record.thread_jobs(db, list(refs), SINCE)}


def test_a_list_smd_filed_by_hand_after_its_job_stopped_is_filed(tmp_path: Path) -> None:
    """FALSIFIER (12-03): the stopped list's row said failed, so the thread
    showed nothing filed and the follow-up was asked whose cases."""
    db = _db(tmp_path)
    _litigation(db, "L1", "failed")
    assert _filed(db) == {"L1": ""}
    _upload(db, 1, "2026-12-03T20:30:00.000Z", LIBRARY)
    assert _filed(db) == {"L1": "by_hand"}
    filed, unfiled = thread_recent.jobs_for_refs(db, [REF], SINCE)
    assert [f["document"] for f in filed] == ["litigation status list"] and unfiled == []
    assert filed[0]["scope"] == "cases of Dana Example"


def test_a_stopped_job_with_a_delivery_proof_is_filed(tmp_path: Path) -> None:
    """FALSIFIER (12-03): the demand SMD filed by hand was denied because its
    job row said failed; its delivery proof is the record."""
    db = _db(tmp_path)
    _drafting(db, "D1", "failed")
    _audit(
        db,
        1,
        "2026-12-03T18:00:00.000Z",
        "DELIVERY_PROVEN",
        "workspace-broker",
        None,
        {"lane": "drafting", "job_id": "D1", "files": []},
    )
    assert _filed(db) == {"D1": "proven"}


def test_a_delivered_row_is_filed_and_a_running_one_is_not(tmp_path: Path) -> None:
    db = _db(tmp_path)
    _drafting(db, "D1", "delivered")
    # The revision: a later email in the same thread.
    _drafting(db, "D2", "running", ref=OTHER, at="2026-12-04T16:00:00.000Z")
    assert _filed(db, (REF, OTHER)) == {"D1": "delivered", "D2": ""}
    filed, unfiled = thread_recent.jobs_for_refs(db, [REF, OTHER], SINCE)
    assert filed[0]["files"] == ["D1.docx"] and [u["matter"] for u in unfiled] == ["900417"]


@pytest.mark.parametrize(
    "case",
    ["operator", "reconciler", "before_asked", "refused", "errored", "other_matter", "not_content"],
)
def test_writes_that_are_not_this_jobs_work_filed_by_hand_do_not_count(tmp_path: Path, case: str) -> None:
    """The true reply the old check held: a revision still running while the
    Operator's own turn filed an email on the same matter is not filed."""
    db = _db(tmp_path)
    _drafting(db, "D2", "running", at="2026-12-04T16:00:00.000Z")
    after = "2026-12-04T17:00:00.000Z"
    if case == "operator":
        _upload(db, 1, after, MATTER, actor="operator")
    elif case == "reconciler":
        _upload(db, 1, after, MATTER, actor="webhook-reconciler:boot")
    elif case == "before_asked":
        _upload(db, 1, "2026-12-04T15:00:00.000Z", MATTER)
    elif case == "refused":
        _upload(db, 1, after, MATTER, status=403)
    elif case == "errored":
        _upload(db, 1, after, MATTER, error="ConnectError")
    elif case == "other_matter":
        _upload(db, 1, after, LIBRARY)
    else:
        _audit(
            db,
            1,
            after,
            "SMOKEBALL_WRITE",
            "scott",
            MATTER,
            {"phase": "result", "method": "PUT", "path": f"/matters/{MATTER}/documents/files/f1", "status": 200},
        )
    assert _filed(db) == {"D2": ""}


def test_a_records_job_is_filed_only_by_its_row(tmp_path: Path) -> None:
    """A records job sends documents; a hand write on its matter is not it."""
    db = _db(tmp_path)
    _records(db, "R1", "running")
    _upload(db, 1, "2026-12-03T17:00:00.000Z", MATTER)
    assert _filed(db) == {"R1": ""}


def test_only_this_threads_jobs_are_read(tmp_path: Path) -> None:
    db = _db(tmp_path)
    _drafting(db, "D1", "delivered", ref=OTHER)
    assert _filed(db) == {}
    assert _filed(db, (REF, OTHER)) == {"D1": "delivered"}


def test_a_store_that_cannot_be_opened_raises(tmp_path: Path) -> None:
    """ "Could not look" is never "not filed"."""
    with pytest.raises(sqlite3.Error):
        filed_record.thread_jobs(str(tmp_path / "missing" / "audit.db"), [REF], SINCE)
