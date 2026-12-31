"""A chronology delivered through a handed request debits the firm's page allowance and records its covered set, as the
chronology recipe's delivery does (handover_return ``_chron_debit``; the debit rule ``medchron_debits``). Every
value is invented.
"""

from __future__ import annotations

import sqlite3

import pytest

from workspace_broker import handover, handover_return, smd_owed
from workspace_broker.cycle_window import Window
from workspace_broker.medchron_ledger import MedchronLedger
from workspace_broker.tests.test_reply_binding import ledger_at

SHA = "c" * 64
MATTER = "0c0c0c0c-2222-4333-8444-555555555555"
FILED = [{"file_id": "F-9", "name": "Medical Chronology.docx", "bytes": 900, "sha256": SHA}]
CHRON = {
    "covered": {"covered": ["D-1", "D-2"], "uncovered": ["D-3"], "pulled": 3},
    "read": [{"file_id": "D-1", "pages": [1, 2, 3]}, {"file_id": "D-2", "pages": [4, 5]}],
}
ALL_TIME = Window(start="0000", end="9999", label="all", anchored=False)


@pytest.fixture
def db(tmp_path, monkeypatch):
    monkeypatch.setattr(handover, "switched_on", lambda: frozenset({handover.REQUEST}))
    return ledger_at(tmp_path)


def _request(db: str, lane: str, ref: str = "<R1@firm.example>") -> str:
    env = {"lane": lane, "matter": {"id": MATTER, "number": "2026-0417"}}
    assert smd_owed.record(
        db, None, handover.KIND_JOB_REQUEST, ref, "a request", page=False, matter_number="2026-0417", envelope=env
    )
    conn = sqlite3.connect(db)
    try:
        owed = conn.execute("SELECT id FROM smd_owed WHERE request_ref = ?", (ref,)).fetchone()[0]
    finally:
        conn.close()
    handover_return.read_row(db, owed)  # the workspace's claim
    return owed


def _debit_rows(db: str) -> list[dict]:
    conn = sqlite3.connect(db)
    conn.row_factory = sqlite3.Row
    try:
        return [dict(r) for r in conn.execute("SELECT * FROM medchron_tasks")]
    finally:
        conn.close()


def test_a_chronology_delivery_debits_its_pages_and_records_its_covered_set(db) -> None:
    """FALSIFIER: drop the _chron_debit call from deliver and the cycle reads 0 pages and the next update has no
    covered set to read its delta from."""
    owed = _request(db, "medchron")
    got = handover_return.deliver(db, None, owed, "new_document", FILED, [], CHRON)
    assert got == {"ok": True, "delivered": True}
    assert MedchronLedger(db).debits(ALL_TIME)["pages"] == 5
    cov = MedchronLedger(db).delivered_coverage(MATTER)
    assert cov["covered_document_ids"] == ["D-1", "D-2"] and cov["uncovered_document_ids"] == ["D-3"]
    # The same delivery again records nothing twice.
    again = handover_return.deliver(db, None, owed, "new_document", FILED, [], CHRON)
    assert again["code"] == "already_delivered" and len(_debit_rows(db)) == 1


def test_what_an_earlier_delivery_covered_is_never_debited_again(db) -> None:
    first = _request(db, "medchron", "<R1@firm.example>")
    handover_return.deliver(db, None, first, "new_document", FILED, [], CHRON)
    second = _request(db, "medchron", "<R2@firm.example>")
    later = {
        "covered": {"covered": ["D-1", "D-4"], "uncovered": [], "pulled": 2},
        "read": [{"file_id": "D-1", "pages": [1, 2, 3]}, {"file_id": "D-4", "pages": [7]}],
    }
    handover_return.deliver(db, None, second, "new_document", FILED, [], later)
    assert MedchronLedger(db).debits(ALL_TIME)["pages"] == 6  # 5, then D-4's one page; D-1 is not paid twice
    cov = MedchronLedger(db).delivered_coverage(MATTER)
    assert cov["covered_document_ids"] == ["D-1", "D-2", "D-4"]


def test_a_chronology_with_no_record_is_refused_and_nothing_is_written(db) -> None:
    owed = _request(db, "medchron")
    MedchronLedger(db)  # the table exists, so an empty read means nothing was written
    for bad in (None, {"covered": CHRON["covered"], "read": [{"file_id": "D-1", "pages": [1]}]}):
        with pytest.raises(handover_return.Refused):
            handover_return.deliver(db, None, owed, "new_document", FILED, [], bad)
    row = handover_return.read_open(db, owed)
    assert row["closed_at"] is None and _debit_rows(db) == []


def test_other_work_kinds_debit_nothing(db) -> None:
    owed = _request(db, "drafting")
    assert handover_return.deliver(db, None, owed, "new_document", FILED, [])["delivered"] is True
    assert MedchronLedger(db).debits(ALL_TIME)["pages"] == 0
