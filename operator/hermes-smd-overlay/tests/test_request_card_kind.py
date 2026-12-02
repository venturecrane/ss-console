"""The ``job_done`` card names the kind of job that ended (``job.kind``).

The kind is the job's lane-proof key, the same name the lane-proof gate gives
the job (``operator/runners/jobs/jobs/lane_proof.py`` ``lane_key``), read from
the lane's own ledger row. These tests run the real decider over job tables
created by each lane's REAL ledger class (``operator/workspace_broker``), and
check each kind against ``lane_key`` itself. Nothing else on the card changes:
same keys, same count, same reasons.

The wire fixture ``tests/fixtures/request-card-job-kind.json`` (repo root) is
the card bodies this decider emits for a fixed set of rows; the console's
vitest parses the same file with the console's real parser, which is the one
check that seat and console agree. Regenerate it with
``UPDATE_REQUEST_CARD_KIND_FIXTURE=1``.
"""

from __future__ import annotations

import hashlib
import json
import os
import sqlite3
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

from shared import heartbeat as hb
from shared import request_card_kind as rk
from shared import request_cards as rc
from shared.audit_contract import CREATE_TABLE_SQL

_OPERATOR = Path(__file__).resolve().parents[2]
# Appended, never prepended: operator/ holds a ``tests`` package of its own.
for _path in (_OPERATOR, _OPERATOR / "runners" / "jobs"):
    if str(_path) not in sys.path:
        sys.path.append(str(_path))

from jobs import lane_proof  # noqa: E402 - needs the sys.path lines above
from workspace_broker import drafting_ledger  # noqa: E402
from workspace_broker.casefile_store import CasefileLedger  # noqa: E402
from workspace_broker.demand_ledger import DemandLedger  # noqa: E402
from workspace_broker.drafting_ledger import DraftingLedger  # noqa: E402
from workspace_broker.litigation_ledger import LitigationLedger  # noqa: E402
from workspace_broker.medchron_ledger import MedchronLedger  # noqa: E402
from workspace_broker.records_store import RecordsLedger  # noqa: E402

FIXTURE = _OPERATOR.parent / "tests" / "fixtures" / "request-card-job-kind.json"
#: A fixed clock: the decider is pure, and the fixture must not move.
NOW = datetime(2026, 11, 30, 12, 0, tzinfo=timezone.utc)
_LEDGERS = (
    DraftingLedger,
    LitigationLedger,
    CasefileLedger,
    MedchronLedger,
    DemandLedger,
    RecordsLedger,
)


def _ts(minutes_ago: float) -> str:
    return (NOW - timedelta(minutes=minutes_ago)).isoformat().replace("+00:00", "Z")


def _ulid(n: int) -> str:
    return f"01JQ{n:022d}"


def _seat(tmp_path: Path, *, ledgers=_LEDGERS) -> Path:
    """An audit db with the real audit_log DDL and each lane's REAL tables."""
    db = tmp_path / "audit.db"
    conn = sqlite3.connect(db)
    conn.execute(CREATE_TABLE_SQL)
    conn.commit()
    conn.close()
    for ledger in ledgers:
        ledger(str(db))
    return db


#: One fixed INSERT per table shape (no table or column name is composed into
#: SQL). Each names every NOT NULL column of the real DDL, plus the class.
_COMMON = "id, created_at, updated_at, state, request_ref, envelope_digest"
_COMMON_V = ":id, :created_at, :updated_at, :state, :request_ref, :x"
_INSERT = {
    "drafting": (
        "INSERT INTO drafting_jobs (" + _COMMON + ", matter_id, matter_number, file_to_matter_id,"
        " document_class, requester, revise_of) VALUES (" + _COMMON_V + ", :x, :matter, :x,"
        " :document_class, :x, :revise_of)"
    ),
    # The drafting table before the revise_of column (drafting_ledger.CREATE_SQL alone).
    "drafting_old": (
        "INSERT INTO drafting_jobs (" + _COMMON + ", matter_id, matter_number, file_to_matter_id,"
        " document_class, requester) VALUES ("
        + _COMMON_V
        + ", :x, :matter, :x, :document_class, :x)"
    ),
    "litigation": (
        "INSERT INTO litigation_jobs (" + _COMMON + ", trigger, requester, scope_key, scope_json,"
        " file_to_matter_id, report) VALUES (" + _COMMON_V + ", :x, :x, :x, :x, :x, :report)"
    ),
    "casefile": (
        "INSERT INTO casefile_jobs ("
        + _COMMON
        + ", trigger, mode, requester, scope_key, scope_json)"
        " VALUES (" + _COMMON_V + ", :x, :mode, :x, :x, :x)"
    ),
    # A casefile table older than both the attempt and the mode columns.
    "casefile_old": (
        "INSERT INTO casefile_jobs (id, created_at, updated_at, state, request_ref)"
        " VALUES (:id, :created_at, :updated_at, :state, :request_ref)"
    ),
    "medchron": (
        "INSERT INTO medchron_jobs (" + _COMMON + ", matter_id, matter_number)"
        " VALUES (" + _COMMON_V + ", :x, :matter)"
    ),
    "demand": (
        "INSERT INTO demand_jobs ("
        + _COMMON
        + ", matter_id, matter_number, file_to_matter_id, requester)"
        " VALUES (" + _COMMON_V + ", :x, :matter, :x, :x)"
    ),
    "records": (
        "INSERT INTO records_jobs (job_id, created_at, updated_at, state, request_ref, envelope_digest,"
        " message_ref, requester, trigger, ack) VALUES (" + _COMMON_V + ", :x, :x, :x, :x)"
    ),
}


def _insert(db: Path, shape: str, n: int, state: str = "delivered", **values) -> str:
    """One job row; columns the case does not name get a filler."""
    row = {
        "id": _ulid(n),
        "created_at": _ts(30),
        "updated_at": _ts(10),
        "state": state,
        "request_ref": f"<req-{n}@firm.example>",
        "x": "x",
        "matter": "2024-0042",
        "document_class": None,
        "revise_of": None,
        "report": None,
        "mode": None,
        **values,
    }
    conn = sqlite3.connect(db)
    try:
        conn.execute(_INSERT[shape], row)
        conn.commit()
    finally:
        conn.close()
    return _ulid(n)


def _request(n: int) -> dict:
    return {
        "vendor_message_id": f"graph-msg-{n}",
        "internet_message_id": f"<req-{n}@firm.example>",
        "received_at": (NOW - timedelta(minutes=120)).timestamp(),
        "sender": "paralegal@firm.example",
        "subject": "Invented subject",
        "request_text": "Invented request words.",
        "reply_opening": None,
        "opening_at": None,
    }


def _decide(db: Path, requests: list[dict], done=()) -> list[dict]:
    conn = sqlite3.connect(f"file:{db}?mode=ro", uri=True)
    try:
        return rc.decide(requests, conn, set(done), NOW)
    finally:
        conn.close()


def _job_done(cards: list[dict]) -> list[dict]:
    return [c for c in cards if c["kind"] == "job_done"]


#: The fixed set of rows the wire fixture is made from: (n, lane, row values,
#: the envelope lane_proof.lane_key reads for the same job, expected kind).
CASES = [
    (1, "drafting", {"document_class": "discovery_response"}, {"document_class": "discovery_response"},
     "document-drafter.discovery_response"),
    (2, "drafting", {"document_class": "mediation_brief", "revise_of": _ulid(90)},
     {"document_class": "mediation_brief", "revise": {"prior_job_id": _ulid(90)}},
     "document-drafter.revise_mediation_brief"),
    (3, "medchron", {}, None, None),
    (4, "litigation", {"report": "deadlines"}, {"report": "deadlines"}, "litigation-status.deadlines"),
    (5, "litigation", {"report": "discovery12"}, {"report": "discovery12"}, "litigation-status.discovery12"),
    (6, "litigation", {"report": "status"}, {"report": "status"}, "litigation-status"),
    (7, "casefile", {"mode": "recheck"}, {"mode": "recheck"}, "case-file-manager.recheck"),
    (8, "demand", {}, None, None),
    (9, "records", {}, None, None),
]  # fmt: skip


def _all_cases(tmp_path: Path) -> tuple[Path, list[dict]]:
    db = _seat(tmp_path)
    for n, lane, values, _env, _kind in CASES:
        _insert(db, lane, n, **values)
    return db, [_request(n) for n, *_ in CASES]


def test_each_job_done_card_names_its_lane_proof_key(tmp_path):
    """FALSIFIER: on the code before this change the card's job has no
    ``kind`` key at all, and this fails at the first case (confirmed by
    restoring request_cards.py from origin/main and running it)."""
    db, requests = _all_cases(tmp_path)
    cards = {c["card_key"]: c for c in _job_done(_decide(db, requests))}
    for n, lane, _values, envelope, kind in CASES:
        card = cards[rc.job_done_key(f"graph-msg-{n}", "delivered", 1)]
        assert card["job"]["lane"] == lane
        assert card["job"]["kind"] == kind, (n, lane)
        if envelope is not None:
            # The kind IS the key the lane-proof gate gives the same job.
            assert kind == lane_proof.lane_key(lane, envelope)


def test_nothing_else_on_the_card_changes(tmp_path):
    """Same number of cards, same keys, same states and reasons: the kind is
    the only new field, and only on job_done cards."""
    db, requests = _all_cases(tmp_path)
    cards = _decide(db, requests)
    assert len(cards) == len(CASES)
    assert sorted(c["card_key"] for c in cards) == sorted(
        rc.job_done_key(f"graph-msg-{n}", "delivered", 1) for n, *_ in CASES
    )
    for card in cards:
        assert set(card["job"]) == {"lane", "state", "reason", "kind"}
        assert card["job"]["state"] == "delivered"
        assert card["job"]["reason"] is None


def test_a_null_or_malformed_class_is_no_kind_never_the_bare_skill():
    assert rk.kind_of("drafting", None) is None
    assert rk.kind_of("drafting", "Discovery Response") is None
    assert rk.kind_of("drafting", "") is None
    assert rk.kind_of("casefile", "../apply") is None
    assert rk.kind_of("litigation", None) is None
    assert rk.kind_of("litigation", "something_new") is None
    assert rk.kind_of("medchron", "update_delivered") is None
    assert rk.kind_of("unknown-lane", "memo") is None


def test_an_old_drafting_table_without_revise_of_still_cards_once(tmp_path):
    """A seat whose drafting table predates ``revise_of``: the class read fails
    as "no such column" and the lane reads through today's statement, so the
    card goes out with no kind, and once it has landed it is not sent again."""
    db = tmp_path / "audit.db"
    conn = sqlite3.connect(db)
    conn.execute(CREATE_TABLE_SQL)
    conn.execute(drafting_ledger.CREATE_SQL)  # the table before the ALTER
    conn.commit()
    conn.close()
    _insert(db, "drafting_old", 1, document_class="discovery_response")
    store = rc.CardStore(str(tmp_path / "cards.db"))

    cards = _decide(db, [_request(1)], done=store.load())
    assert len(cards) == 1
    assert cards[0]["card_key"] == rc.job_done_key("graph-msg-1", "delivered", 1)
    assert cards[0]["job"]["kind"] is None

    store.mark_done(cards[0]["card_key"], NOW.timestamp())
    assert _decide(db, [_request(1)], done=set(store.load())) == []


def test_a_ledger_older_than_attempt_still_reads(tmp_path):
    """The existing attempt fallback still works under the class read."""
    db = tmp_path / "audit.db"
    conn = sqlite3.connect(db)
    conn.execute(CREATE_TABLE_SQL)
    conn.execute(
        "CREATE TABLE casefile_jobs (id TEXT PRIMARY KEY, created_at TEXT, updated_at TEXT,"
        " state TEXT, request_ref TEXT, reason TEXT)"
    )
    conn.commit()
    conn.close()
    _insert(db, "casefile_old", 1)
    [card] = _decide(db, [_request(1)])
    assert card["job"] == {"lane": "casefile", "state": "delivered", "reason": None, "kind": None}


def test_a_text_withholding_seat_keeps_the_kind(tmp_path):
    db, requests = _all_cases(tmp_path)
    card = next(
        c
        for c in _decide(db, requests)
        if c["job"]["kind"] == "document-drafter.discovery_response"
    )
    withheld = rc.withhold_text(card)
    assert withheld["text_withheld"] is True
    assert withheld["request_text"] is None
    assert withheld["job"]["kind"] == "document-drafter.discovery_response"
    assert "kind" not in rc.TEXT_FIELDS


def test_the_heartbeat_still_finds_each_jobs_request(tmp_path):
    """``heartbeat._request_by_job`` reads ``row[0]`` and ``row[-1]`` of
    ``_lane_rows``: the id stays the last column under the class read."""
    db, _requests = _all_cases(tmp_path)
    conn = sqlite3.connect(f"file:{db}?mode=ro", uri=True)
    try:
        found = hb._request_by_job(conn, {_ulid(n) for n, *_ in CASES})
    finally:
        conn.close()
    assert found == {_ulid(n): f"<req-{n}@firm.example>" for n, *_ in CASES}


def test_a_seat_without_a_lane_table_reads_the_rest(tmp_path):
    db = _seat(tmp_path, ledgers=(DraftingLedger,))
    _insert(db, "drafting", 1, document_class="memo")
    [card] = _decide(db, [_request(1)])
    assert card["job"]["kind"] == "document-drafter.memo"


def test_the_wire_fixture_is_what_the_seat_posts(tmp_path):
    """The card bodies exactly as ``send_due_cards`` POSTs them
    (``json.dumps(card)``), for the fixed rows above."""
    db, requests = _all_cases(tmp_path)
    cards = json.loads(json.dumps(_decide(db, requests)))
    if os.environ.get("UPDATE_REQUEST_CARD_KIND_FIXTURE") == "1":
        FIXTURE.write_text(json.dumps(cards, indent=2) + "\n", encoding="utf-8")
    assert json.loads(FIXTURE.read_text(encoding="utf-8")) == cards
    # The fixture's card keys are the real key shape: a sha256 of the
    # request's vendor id, then the ending.
    keys = {c["card_key"] for c in cards}
    assert hashlib.sha256(b"graph-msg-1").hexdigest() + ":job_done:delivered-1" in keys


@pytest.mark.parametrize("lane", sorted(rk.KIND_SQL))
def test_each_class_read_names_a_column_the_real_ledger_has(tmp_path, lane):
    """A class read the REAL ledger cannot prepare would silently fall back to
    no kind on every seat: each one must run against the real DDL."""
    db = _seat(tmp_path)
    conn = sqlite3.connect(db)
    try:
        conn.execute(rk.KIND_SQL[lane], ("0000",)).fetchall()
    finally:
        conn.close()
