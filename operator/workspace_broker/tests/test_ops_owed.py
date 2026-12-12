"""An operations request stays SMD's decision until decided (ops_owed.py, 2026-12-12).

The shapes come from two real asks on one seat, rebuilt with invented values:
an ask answered nine minutes later by a note SMD sent in reply to the very email
that asked, and an ask that was a follow-up email in the thread of a chronology
job delivered two days later (the job recorded the earlier email by its RFC
Message-ID, the ask the later email by its Graph id). Both went on to a "nobody
at SMD answered" letter. The tests here are on variations of those shapes, not
on their values. All values are synthetic.
"""

from __future__ import annotations

import json
import sqlite3
import sys
import time
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from workspace_broker import ops_owed, smd_owed
from workspace_broker.audit_ledger import LedgerWriter
from workspace_broker.establishment import RULE_TTL_SECONDS, EstablishmentStore
from workspace_broker.medchron_ledger import CREATE_SQL as MEDCHRON_SQL
from workspace_broker.note_ledger import CREATE_SQL as NOTE_SQL
from workspace_broker.server import Broker

AGENT_UID = 1000
REQUESTER = "associate@firm.example"
SMD = "desk@smd.example"
ASK_GRAPH_ID = "AAMkADQ0ZmI1ZTRhLTEyMzQtTEST-follow-up-ask=="
OTHER_GRAPH_ID = "AAMkADQ0ZmI1ZTRhLTEyMzQtTEST-unrelated-mail=="
EARLIER_RFC = "CA+earlier.request.7781@mail.firm.example"
THREAD = "AAQkADQ0-thread-of-the-job"
OTHER_THREAD = "AAQkADQ0-some-other-thread"


@pytest.fixture(autouse=True)
def _fresh_thread_cache():
    """Conversation ids are kept for the broker's life; each test is its own mailbox."""
    ops_owed._CACHE.clear()
    yield
    ops_owed._CACHE.clear()


def _broker(tmp_path: Path) -> Broker:
    spool = tmp_path / "establish-spool"
    for child in ("staging", "runs", "results"):
        (spool / child).mkdir(parents=True)
    broker = Broker.__new__(Broker)
    broker.customer_slug = "smd"
    broker.gateway_pid = 42
    broker.agent_uid = AGENT_UID
    db_path = str(tmp_path / "audit.db")
    broker.ledger = LedgerWriter(db_path)
    broker.establishment = EstablishmentStore(spool, broker.ledger, pending_db_path=db_path)
    broker.db_path = db_path  # type: ignore[attr-defined]
    conn = sqlite3.connect(db_path)
    try:
        conn.execute(NOTE_SQL)
        conn.execute(MEDCHRON_SQL)
        conn.commit()
    finally:
        conn.close()
    return broker


def _ask(broker: Broker, graph_id: str = ASK_GRAPH_ID, text: str = "Approve going past the page allowance.") -> str:
    got = broker.handle(
        {
            "action": "ops_propose",
            "text": text,
            "instructed_by": REQUESTER,
            "source_ref": graph_id,
            "origin": {"kind": "graph_message", "graph_message_id": graph_id},
        },
        peer_pid=9999,
        peer_uid=AGENT_UID,
    )
    assert got["ok"] is True, got
    return got["proposal_id"]


def _iso(epoch: float) -> str:
    return ops_owed._iso(epoch)


def _note(broker: Broker, request_ref: str, at: float) -> None:
    conn = sqlite3.connect(broker.db_path)  # type: ignore[attr-defined]
    try:
        conn.execute(
            "INSERT INTO note_jobs (id, created_at, requester, request_ref, text, text_digest, approved_by, "
            "recorded_by, state, reply_sent_at) VALUES (?,?,?,?,?,?,?,?, 'delivered', ?)",
            ("01NOTEJOB0000000000000001", _iso(at), REQUESTER, request_ref, "t", "d1", SMD, SMD, _iso(at)),
        )
        conn.commit()
    finally:
        conn.close()


def _job(
    broker: Broker, request_ref: str, at: float, state: str = "delivered", job_id: str = "01JOB00000000000000000001"
):
    conn = sqlite3.connect(broker.db_path)  # type: ignore[attr-defined]
    try:
        conn.execute(
            "INSERT INTO medchron_jobs (id, created_at, updated_at, state, matter_id, matter_number, request_ref, "
            "envelope_digest) VALUES (?, ?, ?, ?, 'm-1', '0000-TEST', ?, 'e')",
            (job_id, _iso(at - 86400), _iso(at), state, request_ref),
        )
        conn.commit()
    finally:
        conn.close()


def _row(broker: Broker, proposal_id: str) -> dict:
    row = broker.establishment.pending.get(proposal_id)
    assert row is not None
    return row


def _owed(broker: Broker, open_only: bool = True) -> list[dict]:
    conn = sqlite3.connect(broker.db_path)  # type: ignore[attr-defined]
    conn.row_factory = sqlite3.Row
    try:
        rows = [dict(r) for r in conn.execute("SELECT * FROM smd_owed WHERE kind=?", (ops_owed.KIND,))]
        return [r for r in rows if r["closed_at"] is None or not open_only]
    finally:
        conn.close()


def _threads(table: dict[str, frozenset[str]]):
    calls: list[str] = []

    def look(ref: str) -> frozenset[str]:
        calls.append(ref)
        return table.get(ref, frozenset())

    look.calls = calls  # type: ignore[attr-defined]
    return look


def _thread_pass(broker: Broker, threads) -> dict[str, int]:
    pending = broker.establishment.pending
    return ops_owed.reconcile(pending._db_path, broker.ledger.append, pending.close_ops_by_smd, threads)


# --- 1. answered is closed ------------------------------------------------------------------------


def test_a_note_in_reply_to_the_asking_email_closes_it_with_no_letter(tmp_path, monkeypatch):
    broker = _broker(tmp_path)
    pid = _ask(broker)
    _note(broker, ASK_GRAPH_ID, time.time() + 5)

    broker.establishment.sweep()

    row = _row(broker, pid)
    assert row["smd_closed_at"] is not None and row["lapse_notified_at"] is not None
    assert "note_jobs" in (row["outcome_reason"] or "")
    assert broker.establishment.pending.unreported_outcomes_for(None) == []
    assert _owed(broker) == []


def test_an_already_open_request_is_closed_at_its_next_check(tmp_path):
    """The request was open before the answer existed; the next sweep, with no
    new ask, closes it (a request open when this ships is covered)."""
    broker = _broker(tmp_path)
    pid = _ask(broker)
    broker.establishment.sweep()
    assert _row(broker, pid)["smd_closed_at"] is None
    assert len(_owed(broker)) == 1

    _note(broker, ASK_GRAPH_ID, time.time() + 5)
    broker.establishment.sweep()

    assert _row(broker, pid)["smd_closed_at"] is not None
    assert _owed(broker) == []
    assert len(_owed(broker, open_only=False)) == 1


def test_a_follow_up_in_the_thread_of_a_delivered_job_closes_across_id_kinds(tmp_path):
    """The ask is a later email, by Graph id; the job was started from the
    earlier email, by RFC Message-ID; one conversation holds both. The job is
    delivered after the ask."""
    broker = _broker(tmp_path)
    pid = _ask(broker)
    _job(broker, EARLIER_RFC, time.time() + 60)
    look = _threads({ASK_GRAPH_ID: frozenset({THREAD}), f"<{EARLIER_RFC}>": frozenset({THREAD})})

    counts = _thread_pass(broker, look)

    assert counts["answered"] == 1
    assert _row(broker, pid)["smd_closed_at"] is not None
    assert f"<{EARLIER_RFC}>" in look.calls  # the RFC id was bracketed for the lookup


def test_without_the_mailbox_a_thread_link_is_not_guessed(tmp_path):
    broker = _broker(tmp_path)
    pid = _ask(broker)
    _job(broker, EARLIER_RFC, time.time() + 60)

    broker.establishment.sweep()  # the frequent sweep: no mailbox in hand

    assert _row(broker, pid)["smd_closed_at"] is None
    assert len(_owed(broker)) == 1


def test_a_delivered_job_in_another_thread_does_not_close_it(tmp_path):
    broker = _broker(tmp_path)
    pid = _ask(broker)
    _job(broker, EARLIER_RFC, time.time() + 60)
    look = _threads({ASK_GRAPH_ID: frozenset({THREAD}), f"<{EARLIER_RFC}>": frozenset({OTHER_THREAD})})

    assert _thread_pass(broker, look)["answered"] == 0
    assert _row(broker, pid)["smd_closed_at"] is None


def test_a_job_delivered_before_the_ask_does_not_close_it(tmp_path):
    """The ask came after that delivery, so the delivery cannot be its answer."""
    broker = _broker(tmp_path)
    pid = _ask(broker)
    _job(broker, EARLIER_RFC, time.time() - 3600)
    look = _threads({ASK_GRAPH_ID: frozenset({THREAD}), f"<{EARLIER_RFC}>": frozenset({THREAD})})

    assert _thread_pass(broker, look)["answered"] == 0
    assert _row(broker, pid)["smd_closed_at"] is None


def test_a_job_in_the_thread_that_is_not_delivered_does_not_close_it(tmp_path):
    broker = _broker(tmp_path)
    pid = _ask(broker)
    _job(broker, EARLIER_RFC, time.time() + 60, state="running")
    look = _threads({ASK_GRAPH_ID: frozenset({THREAD}), f"<{EARLIER_RFC}>": frozenset({THREAD})})

    assert _thread_pass(broker, look)["answered"] == 0
    assert _row(broker, pid)["smd_closed_at"] is None


def test_a_note_to_a_different_email_does_not_close_it(tmp_path):
    broker = _broker(tmp_path)
    pid = _ask(broker)
    _note(broker, OTHER_GRAPH_ID, time.time() + 5)

    broker.establishment.sweep()

    assert _row(broker, pid)["smd_closed_at"] is None


def test_a_mailbox_that_cannot_be_read_leaves_it_open_and_retries(tmp_path):
    broker = _broker(tmp_path)
    pid = _ask(broker)
    _job(broker, EARLIER_RFC, time.time() + 60)

    def broken(_ref: str) -> frozenset[str]:
        raise OSError("mailbox unreachable")

    assert _thread_pass(broker, broken)["answered"] == 0
    assert _row(broker, pid)["smd_closed_at"] is None
    look = _threads({ASK_GRAPH_ID: frozenset({THREAD}), f"<{EARLIER_RFC}>": frozenset({THREAD})})
    assert _thread_pass(broker, look)["answered"] == 1


# --- 2. undecided is owed, and never lapses into a letter ------------------------------------------


def test_an_undecided_request_is_owed_once_and_pages_smd(tmp_path):
    broker = _broker(tmp_path)
    pid = _ask(broker)
    broker.establishment.sweep()
    broker.establishment.sweep()

    owed = _owed(broker)
    assert len(owed) == 1
    assert owed[0]["request_ref"] == ASK_GRAPH_ID
    assert json.loads(owed[0]["envelope_json"]) == {"proposal_id": pid}
    assert pid in owed[0]["detail"]
    conn = sqlite3.connect(broker.db_path)  # type: ignore[attr-defined]
    try:
        pages = [
            json.loads(r[0])
            for r in conn.execute("SELECT metadata FROM audit_log WHERE action_type=?", (smd_owed.AUDIT_TYPE,))
        ]
    finally:
        conn.close()
    assert [p["kind"] for p in pages if p.get("code") == smd_owed.CODE] == [ops_owed.KIND]


def test_past_a_week_it_is_still_open_still_owed_and_no_letter_is_offered(tmp_path):
    broker = _broker(tmp_path)
    pid = _ask(broker)
    now = time.time()
    conn = sqlite3.connect(broker.db_path)  # type: ignore[attr-defined]
    try:
        conn.execute(
            "UPDATE pending_rules SET created_at=?, expires_at=? WHERE proposal_id=?",
            (now - RULE_TTL_SECONDS - 3600, now - 3600, pid),
        )
        conn.commit()
    finally:
        conn.close()

    broker.establishment.sweep()

    row = _row(broker, pid)
    assert row["lapsed_at"] is None
    assert broker.establishment.pending.unreported_outcomes_for(None) == []
    assert len(_owed(broker)) == 1


def test_smds_answer_closes_the_owed_row(tmp_path):
    broker = _broker(tmp_path)
    pid = _ask(broker)
    broker.establishment.sweep()
    assert len(_owed(broker)) == 1

    broker.handle(
        {"action": "ops_resolve", "proposal_id": pid, "outcome": "declined", "resolved_by": SMD, "source_ref": "r-1"},
        peer_pid=9999,
        peer_uid=AGENT_UID,
    )
    broker.establishment.sweep()

    assert _owed(broker) == []


def test_two_asks_are_owed_separately_and_close_separately(tmp_path):
    broker = _broker(tmp_path)
    first = _ask(broker)
    second = _ask(broker, graph_id=OTHER_GRAPH_ID, text="Add a weekly summary on Fridays.")
    broker.establishment.sweep()
    assert len(_owed(broker)) == 2

    _note(broker, OTHER_GRAPH_ID, time.time() + 5)
    broker.establishment.sweep()

    assert _row(broker, first)["smd_closed_at"] is None
    assert _row(broker, second)["smd_closed_at"] is not None
    assert [json.loads(r["envelope_json"])["proposal_id"] for r in _owed(broker)] == [first]


def test_the_lane_tick_reads_the_thread_through_the_mailbox(tmp_path, monkeypatch):
    """``handover_sweep`` (each lane daemon's minute tick) runs the thread half
    with the seat's mailbox: the lookup it is given is the mailbox's own."""
    from workspace_broker import handover, msgraph_lookup

    broker = _broker(tmp_path)
    pid = _ask(broker)
    _job(broker, EARLIER_RFC, time.time() + 60)
    seen: list[tuple[object, str]] = []

    def conversation_ids(ops, ref):
        seen.append((ops, ref))
        return frozenset({THREAD}) if ref in (ASK_GRAPH_ID, f"<{EARLIER_RFC}>") else frozenset()

    monkeypatch.setattr(msgraph_lookup, "conversation_ids", conversation_ids)
    mailbox = object()
    broker.msgraph = mailbox  # type: ignore[attr-defined]

    handover._ops_reconcile(broker)  # type: ignore[arg-type]

    assert _row(broker, pid)["smd_closed_at"] is not None
    assert seen and all(ops is mailbox for ops, _ref in seen)
