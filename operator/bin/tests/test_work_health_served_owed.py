"""The hourly triage lists a delivered response task while SMD still owes a served set.

The drafting kind of work raises one ``served_owed`` proof alert when a response task
delivers its Operator-drafted sets and lists others as "being prepared by us"
(``runners/tasks/tasks/task_notes.tell_owed``). The broker writes it to the seat's
audit ledger as a DELIVERY_PROOF_FAILED row, which work-health reads. It stays
listed, however old, until SMD records the set (``tasks.drafting.deliver_by_smd
--set``), which writes a fresh DELIVERY_PROVEN row. Rows here are written by
the REAL broker and read back the way the seam serves them. Values invented.
"""

from __future__ import annotations

import json
import sqlite3
from datetime import datetime, timedelta, timezone
from pathlib import Path

from bin.lib import work_health as wh
from bin.lib import work_health_proof as proof
from workspace_broker import delivery_proof
from core.recorder import ledger as audit_ledger
from core.recorder.ledger import LedgerWriter
from workspace_broker.server import Broker

CFG = wh.load_config()
SEAT = "example-seat"
TASK = "01M73RVKPTYZP2A1CF3R5P0ERW"
OWED = "1 set owed by SMD: Responses to Form Interrogatories, Set One"


def _seat(tmp_path: Path) -> Broker:
    broker = Broker.__new__(Broker)
    broker.ledger = LedgerWriter(str(tmp_path / "audit.db"))
    return broker


def _rows(tmp_path: Path) -> list[dict]:
    conn = sqlite3.connect(str(tmp_path / "audit.db"))
    conn.row_factory = sqlite3.Row
    try:
        return [dict(r) for r in conn.execute("SELECT id, ts, action_type, skill_name, metadata FROM audit_log")]
    finally:
        conn.close()


def _proven(broker: Broker) -> None:
    files = [{"file_id": "f1", "size": 10, "sha256": "a" * 64}]
    request = {"work_kind": "drafting", "task_id": TASK, "attempt": 1, "review": "released", "files": files}
    delivery_proof.record_verb(broker, "delivery_proof_record", request, 1, 0)


#: The ledger's clock, held still: the broker stamps ``ts`` to the millisecond
#: (``audit_ledger._iso_utc``), so two rows written back to back on the real
#: clock shared a stamp about one run in four and the test's outcome was chance.
T0 = datetime(2026, 11, 1, 10, 0, tzinfo=timezone.utc)


def _at(monkeypatch, when: datetime) -> None:
    stamp = when.strftime("%Y-%m-%dT%H:%M:%S.") + f"{when.microsecond // 1000:03d}Z"
    monkeypatch.setattr(audit_ledger, "_iso_utc", lambda: stamp)


def test_an_owed_set_is_listed_until_smd_records_it_however_old(tmp_path, monkeypatch):
    """MUTATION: drop the served_owed branch and the line says NOT proven delivered,
    or falls off after the ended-task window while the set is still owed."""
    broker = _seat(tmp_path)
    _at(monkeypatch, T0)
    delivery_proof.append_alert(broker, work_kind="drafting", task_id=TASK, code="served_owed", attempt=1, detail=OWED)
    later = T0 + timedelta(hours=CFG.ended_task_hours + 48)
    (it,) = proof.delivery_proof_items(SEAT, _rows(tmp_path), CFG, later)
    assert it.kind == "job_hand_step" and it.key.endswith(f"proof:{TASK}:served_owed")
    assert "Responses to Form Interrogatories, Set One" in it.what and "NOT proven delivered" not in it.what
    assert f"deliver_by_smd {TASK}" in it.todo
    _at(monkeypatch, later)
    _proven(broker)  # SMD recorded it: deliver_by_smd --set writes the task's proof again
    assert proof.delivery_proof_items(SEAT, _rows(tmp_path), CFG, later + timedelta(minutes=1)) == []


def test_an_owed_page_written_in_the_same_millisecond_as_its_proof_stays_listed(tmp_path, monkeypatch):
    """The kind of work writes a delivered task's proof, THEN pages the sets still owed
    (``drafting_work_kind`` settle/record then ``tell_owed``; ``served_deliver.apply_set``
    the same). Both can land in one millisecond, and the page is the newer row.
    A proof stamped the same instant is not a later record of the set.
    MUTATION: close the owed line on a proof at ``>=`` its page and this fails."""
    broker = _seat(tmp_path)
    _at(monkeypatch, T0)
    _proven(broker)
    delivery_proof.append_alert(broker, work_kind="drafting", task_id=TASK, code="served_owed", attempt=1, detail=OWED)
    (it,) = proof.delivery_proof_items(SEAT, _rows(tmp_path), CFG, T0 + timedelta(minutes=1))
    assert it.key.endswith(f"proof:{TASK}:served_owed")


def test_a_later_failure_of_the_same_task_never_replaces_the_owed_line(tmp_path):
    """FALSIFIER (final review, 11-19): the ledger kept only the last failure per
    task, so a later code on the same task made the owed set vanish."""
    broker = _seat(tmp_path)
    delivery_proof.append_alert(broker, work_kind="drafting", task_id=TASK, code="served_owed", attempt=1, detail=OWED)
    delivery_proof.append_alert(broker, work_kind="drafting", task_id=TASK, code="wake_lost", attempt=1, detail="x")
    now = datetime.now(timezone.utc) + timedelta(minutes=1)
    keys = [i.key for i in proof.delivery_proof_items(SEAT, _rows(tmp_path), CFG, now)]
    assert any(k.endswith(f"proof:{TASK}:served_owed") for k in keys), keys


FORM = "Responses to Form Interrogatories, Set One"
REF = "<request@mail.firm.example>"


def _task(*sets: dict) -> dict:
    return {
        "id": TASK,
        "state": "delivered",
        "matter_number": "900301",
        "message_ref": REF,
        "updated_at": "2026-11-01T10:00:00Z",
        "delivery_json": json.dumps({"files": [], "served_sets": list(sets)}),
    }


OPERATOR_SET = {"set": "Responses to Special Interrogatories, Set One", "drafted_by": "operator", "status": "filed"}
PREPARING = {"set": FORM, "drafted_by": "smd", "status": "being prepared by us", "document": None}
FILED = {**PREPARING, "status": "filed", "document": "F.docx", "told": False, "recorded_at": "2026-11-02T10:00:00Z"}


def test_an_owed_set_is_read_from_the_ledger_row_with_no_time_cutoff():
    """No audit row at all, a month later: the delivered row still says it is owed."""
    later = datetime(2026, 12, 15, tzinfo=timezone.utc)
    (it,) = proof.delivery_proof_items(SEAT, [], CFG, later, owed_tasks=[_task(OPERATOR_SET, PREPARING)])
    assert it.key.endswith(f"proof:{TASK}:served_owed:{FORM}") and "being prepared by us" in it.what


def test_a_filed_set_stays_listed_until_the_attorney_is_told():
    now = datetime.now(timezone.utc)
    (it,) = proof.delivery_proof_items(SEAT, [], CFG, now, owed_tasks=[_task(OPERATOR_SET, FILED)])
    assert it.key.endswith(":told") and f'Tell the attorney: {FORM}: filed as "F.docx"' in it.todo
    told = {**FILED, "told": True}
    assert proof.delivery_proof_items(SEAT, [], CFG, now, owed_tasks=[_task(told)]) == []


def _sent(ts: str, ref: str) -> dict:
    return {"id": ts, "ts": ts, "action_type": "REPLY_SENT", "metadata": json.dumps({"in_reply_to": ref})}


def test_a_reply_in_the_request_thread_after_the_record_tells_the_attorney():
    now = datetime.now(timezone.utc)
    before = [_sent("2026-11-02T09:00:00Z", REF)]  # before the set was recorded: not about it
    other = [_sent("2026-11-03T09:00:00Z", "<another@mail.firm.example>")]  # another thread
    after = [_sent("2026-11-03T09:00:00Z", REF)]
    for rows, listed in ((before, 1), (other, 1), (after, 0)):
        got = proof.delivery_proof_items(SEAT, rows, CFG, now, owed_tasks=[_task(FILED)])
        assert len(got) == listed, rows


def test_the_code_is_one_every_vocabulary_accepts():
    assert "served_owed" in delivery_proof.CODES and proof.OWED == "served_owed"
