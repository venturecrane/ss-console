"""THE ONE HOME of what a thread already delivered (``thread_deliveries.py``), as the hand-over row carries it
(#4658 review, round 3). Every value is invented."""

from __future__ import annotations

import json
import sqlite3

import pytest

from workspace_broker import handover, handover_return, smd_owed
from workspace_broker.tests.test_handover_return import _lane_job, _set

SHA_A, SHA_B = "a" * 64, "b" * 64
FILED = [{"file_id": "fi-A", "name": "Brief.docx", "bytes": 10, "sha256": SHA_A}]


@pytest.fixture(autouse=True)
def on(monkeypatch):
    monkeypatch.setattr(handover, "switched_on", lambda: frozenset({"change_to_filed"}))


def _open(path: str, ref: str, conversation: str) -> str:
    env = {"request_ref": ref, "document_class": "legal_memo", "matter": {"number": "900301", "id": "M-ID-2"}}
    assert smd_owed.owe_drafting(path, lambda r: "row", env, "prior_filed_by_smd") is True
    conn = sqlite3.connect(path)
    try:
        owed = conn.execute("SELECT id FROM smd_owed WHERE request_ref = ?", (ref,)).fetchone()[0]
        with conn:
            conn.execute("UPDATE smd_owed SET conversation_id = ? WHERE id = ?", (conversation, owed))
        return owed
    finally:
        conn.close()


def test_a_hand_overs_own_delivery_is_the_next_rows_before(tmp_path) -> None:
    """pE of the round 3 review: email 1's hand-over delivered Brief.docx; email 2's row in the same thread is told
    of it, with its sha. FALSIFIER: read only the lanes' delivered jobs and email 2 sees an empty matter."""
    path = str(tmp_path / "audit.db")
    first = _open(path, "<CA1@mail.firm.example>", "CONV-1")
    handover_return.read_row(path, first)
    assert handover_return.deliver(path, None, first, "new_document", FILED, [])["delivered"] is True
    second = _open(path, "<CA2@mail.firm.example>", "CONV-1")
    elsewhere = _open(path, "<CA3@mail.firm.example>", "CONV-9")
    got = handover_return.read_row(path, second)["delivered"]
    assert got == [{"file_id": "fi-A", "name": "Brief.docx", "role": "", "sha256": SHA_A, "delivery": first}]
    assert handover_return.read_row(path, elsewhere)["delivered"] == []  # another thread's is not its own


def _delivered_drafting(path: str, job: str, ref: str, file_id: str, sha: str) -> None:
    from workspace_broker.audit_ledger import CREATE_TABLE_SQL

    files = [{"name": "Responses.docx", "role": "draft", "size": 7}]
    _lane_job(path, "drafting_jobs", job, ref, json.dumps({"files": files}))
    _set(path, "drafting_jobs", "id", job, state="delivered", matter_id="M-ID-2")
    conn = sqlite3.connect(path)
    try:
        with conn:
            conn.execute(CREATE_TABLE_SQL)
            proof = {"lane": "drafting", "job_id": job, "files": [{"file_id": file_id, "size": 7, "sha256": sha}]}
            conn.execute(
                "INSERT INTO audit_log (id, ts, action_type, actor, metadata) VALUES (?, ?, 'DELIVERY_PROVEN', 'x', ?)",
                (f"p-{job}", "2031-03-04T10:00:00.000Z", json.dumps(proof)),
            )
    finally:
        conn.close()


def test_a_lane_delivery_of_the_thread_on_the_matter_is_found_by_its_thread(tmp_path) -> None:
    """A delivered drafting job on the matter whose request email the mailbox puts in this thread is the row's
    before; one in another thread is not; a mailbox that cannot say refuses the read (never "none")."""
    path = str(tmp_path / "audit.db")
    _delivered_drafting(path, "01JDRAFTDELIVEREDAAAAAAAAA", "<CAx@mail.firm.example>", "fi-X", SHA_A)
    _delivered_drafting(path, "01JDRAFTDELIVEREDBBBBBBBBB", "<CAy@mail.firm.example>", "fi-Y", SHA_B)
    row = _open(path, "<CA2@mail.firm.example>", "CONV-1")
    threads = {"<CAx@mail.firm.example>": "CONV-1", "<CAy@mail.firm.example>": "CONV-2"}
    got = handover_return.read_row(path, row, thread_of=threads.__getitem__)["delivered"]
    assert [(f["file_id"], f["sha256"], f["delivery"]) for f in got] == [("fi-X", SHA_A, "01JDRAFTDELIVEREDAAAAAAAAA")]

    def down(_ref: str) -> str:
        raise OSError("mailbox down")

    with pytest.raises(handover_return.Refused, match="thread_unreadable"):
        handover_return.read_row(path, row, thread_of=down)
