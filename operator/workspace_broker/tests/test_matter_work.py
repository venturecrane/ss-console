"""``matter_work`` and ``thread_recent``'s hand filings and ``on_matters``
(2026-12-03): what SMD filed by hand, and the notes sent for it, count as
delivered work.

The replay, with invented values: a joint demand was filed by hand into
matters 900417 and 900418 after its job stopped. The job row says failed. The
turn answering the attorney's follow-up read the row and said nothing was
filed. Every record of the filing now reaches the turn.
"""

from __future__ import annotations

import json
import sqlite3
import sys
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import test_reply_binding as rb
import test_thread_recent as tr
from workspace_broker import matter_work, thread_recent
from workspace_broker.demand_ledger import DemandLedger
from workspace_broker.note_ledger import NoteLedger

NOTE_TEXT = "The joint demand for matters 900417 and 900418 is filed in each matter's dated demand folder."


def _now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.000Z")


def _demand(broker, job_id: str, state: str, matter: str, ref: str = rb.IMID, files: list[str] | None = None) -> None:
    ledger = DemandLedger(broker.audit_db_path, str(Path(broker.audit_db_path).parent / "dq"))
    ledger.ensure_schema()
    conn = sqlite3.connect(broker.audit_db_path)
    try:
        conn.execute(
            "INSERT INTO demand_jobs (id, created_at, updated_at, state, matter_id, matter_number, "
            "file_to_matter_id, requester, request_ref, envelope_digest, reason, delivery_json) "
            "VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
            (
                job_id,
                _now(),
                _now(),
                state,
                rb.MATTER,
                matter,
                rb.MATTER,
                rb.ADMIN,
                ref,
                "d",
                "stopped_by_smd" if state == "failed" else None,
                json.dumps({"files": [{"name": n} for n in files or []]}),
            ),
        )
        conn.commit()
    finally:
        conn.close()


def _proof(broker, lane: str, job_id: str) -> None:
    broker.ledger.append(
        {
            "action_type": "DELIVERY_PROVEN",
            "actor": "workspace-broker",
            "actor_role": "broker",
            "metadata": json.dumps({"lane": lane, "job_id": job_id, "files": [{"file_id": "F1", "size": 9}]}),
        }
    )


def _note(broker, text: str, ref: str = "<note-req@x>") -> None:
    ledger = NoteLedger(broker.audit_db_path)
    ledger.ensure_schema()
    conn = sqlite3.connect(broker.audit_db_path)
    try:
        conn.execute(
            "INSERT INTO note_jobs (id, created_at, requester, request_ref, text, text_digest, approved_by, "
            "recorded_by) VALUES (?,?,?,?,?,?,?,?)",
            ("N1", _now(), rb.ADMIN, ref, text, "dg", "smd", "root"),
        )
        conn.commit()
    finally:
        conn.close()


def test_a_hand_filed_demand_counts_as_delivered_in_its_thread(tmp_path: Path) -> None:
    """FALSIFIER: ``filed`` read only rows marked delivered, so a stopped job
    SMD filed by hand read as nothing filed."""
    broker, _box = tr._seat(tmp_path)
    _demand(broker, "D1", "failed", "900417")
    _proof(broker, "demand", "D1")
    [row] = tr._ask(broker)["filed"]
    assert row["document"] == "demand" and row["matter"] == "900417" and row["by_hand"] is True


def test_a_failed_job_with_no_filing_is_not_delivered(tmp_path: Path) -> None:
    broker, _box = tr._seat(tmp_path)
    _demand(broker, "D1", "failed", "900417")
    assert tr._ask(broker)["filed"] == []


def test_on_matters_reads_hand_filings_and_notes_naming_each_matter(tmp_path: Path) -> None:
    """The joint demand, filed into two matters: each matter shows it, whether
    by its proven filing or by SMD's note naming it."""
    broker, _box = tr._seat(tmp_path)
    _demand(broker, "D1", "failed", "900417", ref="<another-thread@x>")
    _proof(broker, "demand", "D1")
    _note(broker, NOTE_TEXT)
    out = tr._ask(broker, matters=["900417", "900418", "not a number"])
    got = {(f["matter"], f["document"]) for f in out["on_matters"]}
    assert got == {("900417", "demand"), ("900417", "note from SMD"), ("900418", "note from SMD")}
    assert all(f["by_hand"] for f in out["on_matters"])


def test_on_matters_lists_delivered_jobs_and_is_absent_without_matters(tmp_path: Path) -> None:
    broker, _box = tr._seat(tmp_path)
    _demand(broker, "D2", "delivered", "900419", ref="<x@x>", files=["Demand.docx"])
    assert "on_matters" not in tr._ask(broker)
    [row] = tr._ask(broker, matters=["900419"])["on_matters"]
    assert row["files"] == ["Demand.docx"] and "by_hand" not in row


def test_a_matter_with_no_record_reads_empty_and_an_unreadable_store_reads_as_an_error(tmp_path: Path) -> None:
    broker, _box = tr._seat(tmp_path)
    assert tr._ask(broker, matters=["900420"])["on_matters"] == []
    broker.audit_db_path = str(tmp_path / "missing" / "audit.db")
    out = tr._ask(broker, matters=["900420"])
    assert out["on_matters"] is None and out["on_matters_error"]


def test_matter_numbers_are_digits_and_at_most_five() -> None:
    assert matter_work.matter_numbers(["900417", 900418, "x", "12", "900417"]) == ["900417", "900418"]
    assert len(matter_work.matter_numbers([str(900400 + n) for n in range(9)])) == matter_work.MAX_MATTERS
    assert matter_work.matter_numbers("900417") == []


def test_a_delivered_job_with_a_proof_is_listed_once(tmp_path: Path) -> None:
    broker, _box = tr._seat(tmp_path)
    _demand(broker, "D3", "delivered", "900417", files=["Demand.docx"])
    _proof(broker, "demand", "D3")
    assert [f["document"] for f in tr._ask(broker)["filed"]] == ["demand"]
    assert thread_recent.MATTER_WINDOW_DAYS >= thread_recent.WINDOW_DAYS
