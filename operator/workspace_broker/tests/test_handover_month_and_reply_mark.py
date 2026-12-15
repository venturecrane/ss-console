"""What the hand-over reads of the lanes, held to the lanes' own ledgers (review of #4649, findings 4 and 5).

4. Every lane's monthly budget counts what the hand-overs of its jobs spent: ONE reader,
   ``job_measures.month_spend`` (``SpendMeter.spend_between``), and the chronology lane's debits.
5. The reply mark the hand-over reads of a stopped job is its ledger's real ``reply_sent_at``, in every lane.

Every value is invented.
"""

from __future__ import annotations

import sqlite3

import pytest

from workspace_broker import handover_facts, job_measures, medchron_ledger, records_ledger
from workspace_broker.cycle_window import Window
from workspace_broker.demand_ledger import DemandLedger
from workspace_broker.drafting_ledger import DraftingLedger
from workspace_broker.lane_ledger import SpendMeter
from workspace_broker.litigation_ledger import LitigationLedger
from workspace_broker.medchron_ledger import MedchronLedger
from workspace_broker.negotiation_ledger import NegotiationLedger
from workspace_broker.note_ledger import NoteLedger
from workspace_broker.records_store import RecordsLedger
from workspace_broker.tests.test_handover_return import _lane_job, _set

START, END = "2031-03-01T08:00:00.000Z", "2031-04-01T07:00:00.000Z"
METERED = (DraftingLedger, DemandLedger, LitigationLedger, NegotiationLedger, RecordsLedger)
#: Each metered lane's spend row, one literal statement per spend table (invented values).
SPEND_ROW = {
    "drafting_spend": "INSERT INTO drafting_spend (job_id, at, cents) VALUES (?, ?, ?)",
    "demand_spend": "INSERT INTO demand_spend (job_id, at, cents) VALUES (?, ?, ?)",
    "litigation_spend": "INSERT INTO litigation_spend (job_id, at, cents) VALUES (?, ?, ?)",
    "negotiation_spend": "INSERT INTO negotiation_spend (job_id, at, cents) VALUES (?, ?, ?)",
    "records_spend": "INSERT INTO records_spend (job_id, at, cents) VALUES (?, ?, ?)",
}


def _handover_spend(path: str, rows: list[tuple[str, str, int, str]]) -> None:
    conn = sqlite3.connect(path)
    try:
        with conn:
            conn.execute(handover_facts.SPEND_SQL)
            conn.executemany("INSERT INTO handover_spend (owed_id, lane, cents, at) VALUES (?, ?, ?, ?)", rows)
    finally:
        conn.close()


def _lane_spend(path: str, table: str, cents: int, at: str) -> None:
    conn = sqlite3.connect(path)
    try:
        with conn:
            conn.execute(SPEND_ROW[table], ("01JLANEJOB0000000000000000", at, cents))
    finally:
        conn.close()


@pytest.mark.parametrize("ledger_class", METERED, ids=lambda c: c.__name__)
def test_every_lanes_monthly_budget_counts_its_hand_overs_spend(tmp_path, ledger_class) -> None:
    """FALSIFIER: read the lane's own spend table alone (as before) and a lane whose hand-overs spent its month
    still has budget left, so its next job spends past the firm's budget."""
    path = str(tmp_path / "audit.db")
    ledger = ledger_class(path)
    lane = ledger_class.JOBS.removesuffix("_jobs")
    _lane_spend(path, ledger_class.SPEND, 300, "2031-03-10T10:00:00.000Z")
    assert ledger.spend_between(START, END) == 300
    _handover_spend(
        path,
        [
            ("01JHO0000000000000000000A1", lane, 1200, "2031-03-12T10:00:00.000Z"),  # this lane, this month
            ("01JHO0000000000000000000A2", "other", 900, "2031-03-12T10:00:00.000Z"),  # another lane's
            ("01JHO0000000000000000000A3", lane, 700, "2031-04-02T10:00:00.000Z"),  # next month
        ],
    )
    assert ledger.spend_between(START, END) == 300 + 1200


def test_the_one_readers_spend_tables_are_the_ledgers_own() -> None:
    assert {c.SPEND for c in METERED} == set(job_measures.LANE_SPEND_SQL)
    for c in METERED:
        # The reader finds a lane's statement by its jobs table's lane: ``<lane>_spend``.
        assert c.SPEND == f"{c.JOBS.removesuffix('_jobs')}_spend"
        assert f" FROM {c.SPEND} " in job_measures.LANE_SPEND_SQL[c.SPEND]
        assert c.SPEND in SPEND_ROW
    assert all(issubclass(c, SpendMeter) for c in METERED)


def test_the_chronology_lanes_month_counts_its_hand_overs_spend(tmp_path) -> None:
    path = str(tmp_path / "audit.db")
    ledger = MedchronLedger(path)
    window = Window(start="2031-03-01T00:00:00.000Z", end="2031-04-01T00:00:00.000Z", label="2031-03", anchored=False)
    assert ledger.debits(window)["cents"] == 0
    _handover_spend(path, [("01JHO0000000000000000000B1", "medchron", 450, "2031-03-05T10:00:00.000Z")])
    assert ledger.debits(window)["cents"] == 450


def test_the_hand_overs_own_budget_reads_the_same_month(tmp_path) -> None:
    path = str(tmp_path / "audit.db")
    DraftingLedger(path)
    _lane_spend(path, "drafting_spend", 300, "2031-03-10T10:00:00.000Z")
    _handover_spend(path, [("01JHO0000000000000000000C1", "drafting", 1200, "2031-03-12T10:00:00.000Z")])
    conn = sqlite3.connect(path)
    conn.row_factory = sqlite3.Row
    try:
        assert handover_facts.month_spent(conn, "drafting", "2031-03") == 1500
        assert job_measures.pacific_month("2031-03") == (START, END)
    finally:
        conn.close()


LEDGERS = {
    "drafting_jobs": DraftingLedger,
    "medchron_jobs": MedchronLedger,
    "demand_jobs": DemandLedger,
    "litigation_jobs": LitigationLedger,
    "negotiation_jobs": NegotiationLedger,
    "note_jobs": NoteLedger,
    "records_jobs": RecordsLedger,
}
JOB = "01JREPYMARK000000000000000"
_COLUMNS = "SELECT name FROM pragma_table_info(?)"


@pytest.mark.parametrize("table", sorted(handover_facts.ORIGINAL_SQL))
def test_every_lanes_reply_mark_is_read_from_its_ledgers_own_column(tmp_path, table) -> None:
    """FALSIFIER: read NULL for a lane whose ledger keeps ``reply_sent_at`` (records and medchron before this fix)
    and a job of that lane that filed and replied is handed over and answered a second time."""
    path = str(tmp_path / "audit.db")
    LEDGERS[table](path)  # the ledger's own schema, its added columns included
    conn = sqlite3.connect(path)
    try:
        columns = {r[0] for r in conn.execute(_COLUMNS, (table,))}
    finally:
        conn.close()
    assert "reply_sent_at" in columns
    assert handover_facts.ORIGINAL_SQL[table].split(" FROM ")[0].endswith("reply_sent_at")
    _lane_job(path, table, JOB, "<CAmark@mail.firm.example>")
    assert handover_facts.original(path, {"job_id": JOB})["replied"] is False
    _set(path, table, "job_id" if table == "records_jobs" else "id", JOB, reply_sent_at="2031-03-04T10:00:00Z")
    assert handover_facts.original(path, {"job_id": JOB})["replied"] is True


@pytest.mark.parametrize(
    ("table", "create"), [("medchron_jobs", medchron_ledger.CREATE_SQL), ("records_jobs", records_ledger.CREATE_SQL)]
)
def test_a_ledger_file_from_before_its_reply_mark_reads_as_not_replied_never_unreadable(
    tmp_path, table, create
) -> None:
    assert set(handover_facts.BEFORE_REPLY_MARK_SQL) == {"medchron_jobs", "records_jobs"}
    path = str(tmp_path / "audit.db")
    conn = sqlite3.connect(path)
    try:
        with conn:
            conn.execute(create)  # the table as it first shipped, before the ledger added its reply mark
    finally:
        conn.close()
    _lane_job(path, table, JOB, "<CAold@mail.firm.example>")
    found = handover_facts.original(path, {"job_id": JOB})
    assert "unreadable" not in found and found["replied"] is False
