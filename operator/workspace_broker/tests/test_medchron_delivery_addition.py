"""Files SMD added by hand to a delivered chronology are an addition to its delivery (2026-12-10).

A chronology reached the firm with no exhibits and SMD filed them by hand; the delivery record step refused the task as
already delivered, so the hand fix had no record. ``medchron_task_record`` with ``delivery_addition`` on a
delivered row keeps the original record whole and adds the files under ``additions``, with its own audit row,
never a second delivered one. Synthetic values only.
"""

from __future__ import annotations

import json
import sqlite3
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from test_medchron_identity import ROOT, call, run_envelope, verbs  # noqa: F401 - verbs is a pytest fixture, used by name

CHRON = {"file_id": "f-chron", "name": "Dana Sample - Medical Chronology.docx", "bytes": 9000, "sha256": "a" * 64}
EXHIBITS = [
    {"file_id": f"f-ex{n}", "name": f"Exhibit {n} - Clinic {n} - 03-04-2025 (Medical Records).pdf", "bytes": 500 + n,
     "sha256": str(n) * 64}
    for n in (1, 2)
]  # fmt: skip
ADDITION = {"files": EXHIBITS, "exhibits": ["f-ex1", "f-ex2"], "by": "smd:scott"}


def _delivered(v) -> str:
    task = call(v, "medchron_task_submit", envelope=run_envelope())["task_id"]
    call(v, "medchron_task_record", peer_uid=ROOT, task_id=task, state="running", fields={})
    fields = {"pages": 40, "documents": 2, "cents": 300, "folder_id": "folder-1",
              "covered": {"covered": ["d-1"], "uncovered": [], "pulled": 1}, "delivery": {"files": [CHRON]}}  # fmt: skip
    call(v, "medchron_task_record", peer_uid=ROOT, task_id=task, state="delivered", fields=fields)
    return task


def _row(db: str, task: str) -> dict:
    conn = sqlite3.connect(db)
    conn.row_factory = sqlite3.Row
    try:
        return dict(conn.execute("SELECT * FROM medchron_tasks WHERE id=?", (task,)).fetchone())
    finally:
        conn.close()


def _audit(db: str, kind: str) -> list[dict]:
    conn = sqlite3.connect(db)
    try:
        return [json.loads(r[0]) for r in conn.execute("SELECT metadata FROM audit_log WHERE action_type=?", (kind,))]
    finally:
        conn.close()


def _add(v, task: str, addition: dict = ADDITION) -> dict:
    return call(v, "medchron_task_record", peer_uid=ROOT, task_id=task, state="delivered",
                fields={"delivery_addition": addition, "run": {"v": 1, "event": "hand_delivery", "by": "smd"}})  # fmt: skip


def test_an_addition_keeps_the_delivery_whole_and_adds_the_files(verbs) -> None:
    v, db, _q = verbs
    task = _delivered(v)
    before = _row(db, task)
    assert _add(v, task)["ok"] is True
    after = _row(db, task)
    delivery = json.loads(after["delivery_json"])
    assert delivery["files"] == [CHRON]  # the original record, untouched
    assert delivery["additions"] == [ADDITION]
    for col in ("state", "pages", "cents", "documents", "folder_id", "covered_json", "created_at"):
        assert after[col] == before[col], col
    assert len(_audit(db, "MEDCHRON_TASK_DELIVERED")) == 1  # never a second delivered row
    (added,) = _audit(db, "MEDCHRON_DELIVERY_ADDED")
    assert [f["file_id"] for f in added["added_files"]] == ["f-ex1", "f-ex2"] and added["added_by"] == "smd:scott"


def test_the_same_addition_again_changes_nothing_and_an_overlapping_one_is_refused(verbs) -> None:
    v, db, _q = verbs
    task = _delivered(v)
    _add(v, task)
    _add(v, task)  # a lost answer's repeat
    assert json.loads(_row(db, task)["delivery_json"])["additions"] == [ADDITION]
    with pytest.raises(ValueError, match="already part of this delivery"):
        _add(v, task, {"files": [EXHIBITS[0], {**CHRON, "file_id": "f-new"}], "by": "smd:scott"})
    with pytest.raises(ValueError, match="already part of this delivery"):
        _add(v, task, {"files": [CHRON], "by": "smd:scott"})


def test_only_a_delivered_chronology_takes_an_addition(verbs) -> None:
    v, _db, _q = verbs
    task = call(v, "medchron_task_submit", envelope=run_envelope())["task_id"]
    call(v, "medchron_task_record", peer_uid=ROOT, task_id=task, state="running", fields={})
    with pytest.raises(ValueError, match="only on a delivered chronology"):
        _add(v, task)
