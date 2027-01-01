"""An operations request about a task's document (ops_concern.py, 2026-12-13).

Two shapes from one seat, rebuilt with invented values: an attorney's chronology
ask that came back as an operations request about the page allowance on a seat
whose limits proceed, and an older ask about a chronology that stayed open after
the chronology was delivered by another route. The tests run on variations: the
drafting and demand kinds, other matters, other kinds of work, a seat that does not
proceed. All values are synthetic.
"""

from __future__ import annotations

import sqlite3
import sys
import time
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from workspace_broker import task_measures, ops_concern, ops_owed
from workspace_broker.audit_ledger import LedgerWriter
from workspace_broker.demand_ledger import CREATE_SQL as DEMAND_SQL
from workspace_broker.drafting_ledger import CREATE_SQL as DRAFTING_SQL
from workspace_broker.establishment import EstablishmentStore
from workspace_broker.medchron_ledger import CREATE_SQL as MEDCHRON_SQL
from workspace_broker.note_ledger import CREATE_SQL as NOTE_SQL
from workspace_broker.server import Broker

AGENT_UID = 1000
REQUESTER = "associate@firm.example"
ASK_ID = "AAMkADQ0ZmI1ZTRhLTEyMzQtTEST-concern-ask=="
MATTER = "4410-TEST"
OTHER_MATTER = "5520-TEST"


@pytest.fixture(autouse=True)
def _fresh_cache():
    ops_owed._CACHE.clear()
    ops_owed._MISSES.clear()
    yield
    ops_owed._CACHE.clear()
    ops_owed._MISSES.clear()


@pytest.fixture
def proceeds(monkeypatch):
    monkeypatch.setattr(task_measures, "lifted", lambda path=None: True)


@pytest.fixture
def binds(monkeypatch):
    monkeypatch.setattr(task_measures, "lifted", lambda path=None: False)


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
        for sql in (NOTE_SQL, MEDCHRON_SQL, DEMAND_SQL, DRAFTING_SQL):
            conn.execute(sql)
        conn.commit()
    finally:
        conn.close()
    return broker


def _ask(broker: Broker, text: str = "Please look at the document on this matter.", **concern) -> dict:
    return broker.handle(
        {
            "action": "ops_propose",
            "text": text,
            "instructed_by": REQUESTER,
            "source_ref": ASK_ID,
            "origin": {"kind": "graph_message", "graph_message_id": ASK_ID},
            **concern,
        },
        peer_pid=9999,
        peer_uid=AGENT_UID,
    )


_INSERT = {
    "medchron": (
        "INSERT INTO medchron_tasks (id, created_at, updated_at, state, matter_id, matter_number, request_ref, envelope_digest) "
        "VALUES (?,?,?,?,?,?,?,?)"
    ),
    "demand": (
        "INSERT INTO demand_tasks (id, created_at, updated_at, state, matter_id, matter_number, request_ref, envelope_digest, "
        "file_to_matter_id, requester) VALUES (?,?,?,?,?,?,?,?,'x','x')"
    ),
    "drafting": (
        "INSERT INTO drafting_tasks (id, created_at, updated_at, state, matter_id, matter_number, request_ref, envelope_digest, "
        "file_to_matter_id, document_class, requester) VALUES (?,?,?,?,?,?,?,?,'x','x','x')"
    ),
}


def _deliver(
    broker: Broker, work_kind: str, matter: str, at: float, task_id: str = "01JOB0000000000000000000A1"
) -> None:
    vals = (task_id, ops_owed._iso(at - 3600), ops_owed._iso(at), "delivered", "m-1", matter, "r-other", "e")
    conn = sqlite3.connect(broker.db_path)  # type: ignore[attr-defined]
    try:
        conn.execute(_INSERT[work_kind], vals)
        conn.commit()
    finally:
        conn.close()


def _owed_open(broker: Broker) -> list:
    conn = sqlite3.connect(broker.db_path)  # type: ignore[attr-defined]
    try:
        return conn.execute("SELECT id FROM smd_owed WHERE kind=? AND closed_at IS NULL", (ops_owed.KIND,)).fetchall()
    finally:
        conn.close()


def _ops_rows(broker: Broker) -> int:
    conn = sqlite3.connect(broker.db_path)  # type: ignore[attr-defined]
    try:
        return conn.execute("SELECT COUNT(*) FROM pending_rules WHERE kind='ops_request'").fetchone()[0]
    finally:
        conn.close()


# --- 1. a limit ask on a seat that proceeds is never SMD's to decide ------------------------------


def test_a_chronology_allowance_ask_on_a_seat_that_proceeds_records_nothing(tmp_path, proceeds):
    broker = _broker(tmp_path)
    got = _ask(broker, "Approve going past the chronology page allowance.", work_kind="medchron", limit=True)
    assert got["refused"] == "limit_proceeds" and got["recorded"] is False
    assert "Submit the task" in got["message"]
    assert _ops_rows(broker) == 0 and _owed_open(broker) == []


@pytest.mark.parametrize("work_kind", ["drafting", "demand"])
def test_unseen_a_drafting_or_demand_limit_ask_on_a_proceed_seat_records_nothing(tmp_path, proceeds, work_kind):
    broker = _broker(tmp_path)
    got = _ask(broker, "Our count for this cycle is spent; can SMD allow one more?", work_kind=work_kind, limit=True)
    assert got["refused"] == "limit_proceeds"
    assert _ops_rows(broker) == 0


def test_a_limit_ask_on_a_seat_that_binds_still_reaches_smd(tmp_path, binds):
    broker = _broker(tmp_path)
    got = _ask(broker, "Approve going past the chronology page allowance.", work_kind="medchron", limit=True)
    assert got.get("refused") is None and got["proposal_id"]
    assert _ops_rows(broker) == 1


def test_an_ask_that_names_no_concern_behaves_as_before(tmp_path, proceeds):
    broker = _broker(tmp_path)
    got = _ask(broker, "Send me a digest every Monday.")
    assert got.get("refused") is None and got["proposal_id"]


# --- 2. a document already delivered is answered from, never re-asked -----------------------------


@pytest.mark.parametrize("work_kind", ["drafting", "demand", "medchron"])
def test_an_ask_about_a_document_already_delivered_on_the_matter_records_nothing(tmp_path, binds, work_kind):
    broker = _broker(tmp_path)
    _deliver(broker, work_kind, MATTER, time.time() - 5 * 86400)
    got = _ask(broker, work_kind=work_kind, matter_number=MATTER)
    assert got["refused"] == "already_delivered"
    assert got["delivered"][0]["task_id"] == "01JOB0000000000000000000A1"
    assert "never say the document was not started" in got["message"]
    assert _ops_rows(broker) == 0


def test_a_delivered_task_on_another_matter_or_work_kind_does_not_answer_the_ask(tmp_path, binds):
    broker = _broker(tmp_path)
    _deliver(broker, "drafting", OTHER_MATTER, time.time() - 86400)
    _deliver(broker, "demand", MATTER, time.time() - 86400, task_id="01JOB0000000000000000000B2")
    got = _ask(broker, work_kind="drafting", matter_number=MATTER)
    assert got.get("refused") is None and got["proposal_id"]


# --- 3. an open ask whose document is delivered later closes quietly ------------------------------


@pytest.mark.parametrize("work_kind", ["drafting", "demand"])
def test_unseen_an_open_ask_closes_quietly_when_its_document_is_delivered(tmp_path, binds, work_kind):
    broker = _broker(tmp_path)
    pid = _ask(broker, work_kind=work_kind, matter_number=MATTER)["proposal_id"]
    broker.establishment.sweep()
    assert len(_owed_open(broker)) == 1

    _deliver(broker, work_kind, MATTER, time.time() + 60)
    broker.establishment.sweep()

    row = broker.establishment.pending.get(pid)
    assert row is not None and row["smd_closed_at"] is not None
    assert "delivered" in (row["outcome_reason"] or "")
    # No letter to the firm, and SMD's list no longer carries it.
    assert broker.establishment.pending.unreported_outcomes_for(None) == []
    assert _owed_open(broker) == []


def test_an_open_ask_stays_open_when_another_matters_document_is_delivered(tmp_path, binds):
    broker = _broker(tmp_path)
    pid = _ask(broker, work_kind="drafting", matter_number=MATTER)["proposal_id"]
    _deliver(broker, "drafting", OTHER_MATTER, time.time() + 60)
    _deliver(broker, "demand", MATTER, time.time() + 60, task_id="01JOB0000000000000000000B2")
    broker.establishment.sweep()
    row = broker.establishment.pending.get(pid)
    assert row is not None and row["smd_closed_at"] is None
    assert len(_owed_open(broker)) == 1


# --- the ledger read takes only a kind of work the ledger itself holds ------------------------------------


class _Recording:
    """A connection that records every statement it is given."""

    def __init__(self, conn: sqlite3.Connection) -> None:
        self.conn, self.sql = conn, []

    def execute(self, sql, params=()):
        self.sql.append(sql)
        return self.conn.execute(sql, params)


def test_an_unknown_work_kind_is_refused_before_any_query_names_it(tmp_path):
    broker = _broker(tmp_path)
    assert ops_concern.parse({"work_kind": "x_jobs; DROP TABLE pending_rules; --", "matter_number": MATTER}) == {
        "matter_number": MATTER
    }
    rec = _Recording(sqlite3.connect(broker.db_path))  # type: ignore[attr-defined]
    assert ops_concern.delivered_tasks(rec, "nosuchlane", MATTER) == []  # type: ignore[arg-type]
    assert not any("nosuchlane" in s for s in rec.sql)
    assert set(ops_concern.document_work_kinds(sqlite3.connect(broker.db_path))) == {  # type: ignore[attr-defined]
        "medchron",
        "demand",
        "drafting",
    }
