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
    assert [(f["file_id"], f["name"], f["sha256"], f["delivery"]) for f in got] == [
        ("fi-A", "Brief.docx", SHA_A, first)
    ]
    assert handover_return.read_row(path, elsewhere)["delivered"] == []  # another thread's is not its own


def _delivered_drafting(
    path: str, job: str, ref: str, file_id: str, sha: str, at: str = "2031-03-04T10:00:00.000Z"
) -> None:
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
                (f"p-{job}", at, json.dumps(proof)),
            )
    finally:
        conn.close()


def test_a_lane_delivery_of_the_thread_on_the_matter_is_found_by_its_thread(tmp_path) -> None:
    """A delivered drafting job on the matter whose request email the mailbox puts in this thread is the row's
    before; one in another thread is not; a mailbox that cannot say marks the history incomplete and the row is
    read all the same (advisory, never a stop)."""
    path = str(tmp_path / "audit.db")
    _delivered_drafting(path, "01JDRAFTDELIVEREDAAAAAAAAA", "<CAx@mail.firm.example>", "fi-X", SHA_A)
    _delivered_drafting(path, "01JDRAFTDELIVEREDBBBBBBBBB", "<CAy@mail.firm.example>", "fi-Y", SHA_B)
    row = _open(path, "<CA2@mail.firm.example>", "CONV-1")
    threads = {"<CAx@mail.firm.example>": "CONV-1", "<CAy@mail.firm.example>": "CONV-2"}
    got = handover_return.read_row(path, row, thread_of=threads.__getitem__)["delivered"]
    assert [(f["file_id"], f["sha256"], f["delivery"]) for f in got] == [("fi-X", SHA_A, "01JDRAFTDELIVEREDAAAAAAAAA")]

    def down(_ref: str) -> str:
        raise OSError("mailbox down")

    read = handover_return.read_row(path, row, thread_of=down)
    assert read["delivered"] == [] and read["thread_history_complete"] is False
    assert handover_return.read_row(path, row, thread_of=threads.__getitem__)["thread_history_complete"] is True


def test_the_newest_delivery_of_a_file_wins_whatever_record_it_is_in(tmp_path) -> None:
    """S4 of round 4: a hand-over delivered fi-A at 10:00 and a drafting revision delivered it again at 11:00 (a
    revision is a new version of the same file id): the row is told the 11:00 sha. FALSIFIER: list the lanes' first
    and the hand-overs' after and the older sha wins."""
    path = str(tmp_path / "audit.db")
    first = _open(path, "<CA1@mail.firm.example>", "CONV-1")
    handover_return.read_row(path, first)
    assert handover_return.deliver(path, None, first, "new_document", FILED, [])["delivered"] is True
    _stamp_delivery(path, first, "2031-03-04T10:00:00.000Z")
    _delivered_drafting(path, "01JDRAFTDELIVEREDCCCCCCCCC", "<CA2@mail.firm.example>", "fi-A", SHA_B,
                        at="2031-03-04T11:00:00.000Z")  # fmt: skip
    row = _open(path, "<CA3@mail.firm.example>", "CONV-1")
    threads = {"<CA2@mail.firm.example>": "CONV-1"}
    got = handover_return.read_row(path, row, thread_of=threads.__getitem__)["delivered"]
    assert [(f["file_id"], f["sha256"]) for f in got] == [("fi-A", SHA_B)]


def test_a_delivered_job_with_no_request_email_is_in_no_thread_and_never_asks_the_mailbox(tmp_path) -> None:
    """S2 of round 4: a chronology delivered with no request email (a run SMD started) is skipped, and the mailbox
    is never asked about an empty id."""
    path = str(tmp_path / "audit.db")
    _delivered_drafting(path, "01JDRAFTDELIVEREDDDDDDDDDD", "", "fi-Z", SHA_A)
    row = _open(path, "<CA4@mail.firm.example>", "CONV-1")

    def never(ref: str) -> str:
        raise AssertionError(f"the mailbox was asked about {ref!r}")

    read = handover_return.read_row(path, row, thread_of=never)
    assert read["delivered"] == [] and read["thread_history_complete"] is True


def _stamp_delivery(path: str, owed: str, at: str) -> None:
    conn = sqlite3.connect(path)
    try:
        with conn:
            conn.execute("UPDATE handover_deliveries SET delivered_at = ? WHERE owed_id = ?", (at, owed))
    finally:
        conn.close()
