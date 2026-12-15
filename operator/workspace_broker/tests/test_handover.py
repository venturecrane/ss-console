"""The hand-over row, seat side (docs/plans/job-runner/workspace-handoff.md, piece 1;
``workspace_broker/handover.py``).

Every value is invented.
"""

from __future__ import annotations

import json
import sqlite3
from datetime import datetime, timedelta, timezone

import pytest

from workspace_broker import handover, smd_owed
from workspace_broker.tests.test_drafting_verbs import (  # noqa: F401 - pytest finds the imported fixture by name
    call,
    seat,
    submit,
)

REQUEST = "<CAhandover1@mail.firm.example>"
OTHER = "<CAhandover2@mail.firm.example>"


@pytest.fixture
def proofs(tmp_path, monkeypatch):
    """The seat's lane-proof directory, with the switch written by each test."""
    base = tmp_path / "proofs"
    base.mkdir()
    monkeypatch.setenv("SMD_LANE_PROOFS_DIR", str(base))

    def switch(*reasons: str) -> None:
        body = "schema: 1\nlanes: {}\nrevoked: []\n"
        if reasons:
            body += "handover_reasons:\n" + "".join(f"  - {r}\n" for r in reasons)
        (base / "lane-proofs.yaml").write_text(body, encoding="utf-8")

    return switch


@pytest.fixture
def ledger(tmp_path):
    db = str(tmp_path / "audit.db")
    pages: list[dict] = []

    def append(row: dict) -> str:
        pages.append(json.loads(row["metadata"]))
        return f"row{len(pages)}"

    return db, append, pages


def _rows(db: str) -> list[dict]:
    conn = sqlite3.connect(db)
    conn.row_factory = sqlite3.Row
    try:
        return [dict(r) for r in conn.execute("SELECT * FROM smd_owed ORDER BY created_at, id")]
    finally:
        conn.close()


def _refuse(db, append, code="prior_filed_by_smd", ref=REQUEST) -> bool:
    env = {"request_ref": ref, "document_class": "mediation_brief", "matter": {"number": "900201"}}
    return smd_owed.owe_drafting(db, append, env, code)


# -- the allow-list ---------------------------------------------------------------


def test_every_admitted_reason_is_a_known_reason_and_no_internal_task_is_admitted() -> None:
    assert {reason for reason, _why in handover.ADMITS.values()} <= handover.REASONS
    assert all(why.strip() for _reason, why in handover.ADMITS.values())
    assert not {source for source, _code in handover.ADMITS} & smd_owed.INTERNAL_KINDS


# -- the switch -----------------------------------------------------------------


def test_the_switch_is_off_with_no_lane_proofs_file(ledger, proofs) -> None:
    db, append, pages = ledger
    assert handover.switched_on() == frozenset()
    assert _refuse(db, append) is True
    (row,) = _rows(db)
    assert (row["taker"], row["reason"], row["deadline_at"]) == ("", "", "")
    assert len(pages) == 1


def test_an_unknown_reason_in_the_switch_turns_nothing_on(ledger, proofs) -> None:
    db, append, _pages = ledger
    proofs("change_everything")
    assert handover.switched_on() == frozenset()
    _refuse(db, append)
    assert _rows(db)[0]["taker"] == ""


def test_an_admitted_stop_with_its_reason_on_opens_a_hand_over_row(ledger, proofs) -> None:
    """FALSIFIER: drop the hook in ``smd_owed.record`` and the row stays SMD's by hand."""
    db, append, pages = ledger
    proofs("change_to_filed")
    assert _refuse(db, append) is True
    (row,) = _rows(db)
    assert (row["taker"], row["reason"], row["refusal_code"]) == ("workspace", "change_to_filed", "prior_filed_by_smd")
    opened = datetime.strptime(row["created_at"], "%Y-%m-%dT%H:%M:%S.%fZ")
    due = datetime.strptime(row["deadline_at"], "%Y-%m-%dT%H:%M:%S.%fZ")
    assert due - opened == handover.DEADLINE
    assert len(pages) == 1 and pages[0]["kind"] == smd_owed.KIND_DRAFTING  # paged at opening, as today


def test_a_stop_not_on_the_list_takes_todays_path_with_every_reason_on(ledger, proofs) -> None:
    db, append, _pages = ledger
    proofs(*sorted(handover.REASONS))
    _refuse(db, append, code="allowance_unauthored")
    _refuse(db, append, code="prior_which_delivery", ref=OTHER)
    assert [r["taker"] for r in _rows(db)] == ["", ""]


def test_a_reason_not_switched_on_takes_todays_path(ledger, proofs) -> None:
    db, append, _pages = ledger
    proofs("could_not_reply")
    _refuse(db, append)
    assert _rows(db)[0]["taker"] == ""


def test_each_kind_reaches_its_reason(ledger, proofs) -> None:
    db, append, _pages = ledger
    proofs(*sorted(handover.REASONS))
    smd_owed.owe_not_fulfilled(db, append, "<a@mail.firm.example>", "looking_into")
    smd_owed.record(db, append, smd_owed.KIND_HELP, "<b@mail.firm.example>", "a question")
    smd_owed.owe_addition(
        db,
        append,
        job_id="J1",
        request_ref="<c@mail.firm.example>",
        document_class="memo",
        matter_number="1",
        state="failed",
    )
    smd_owed.owe_not_fulfilled(db, append, "<d@mail.firm.example>", "not_permitted")
    got = {r["request_ref"]: r["reason"] for r in _rows(db)}
    assert got == {
        "<a@mail.firm.example>": "could_not_reply",
        "<b@mail.firm.example>": "unfamiliar_request",
        "<c@mail.firm.example>": "change_to_filed",
        "<d@mail.firm.example>": "",
    }


# -- one row per email, and a could-not is final ---------------------------------------


def test_one_hand_over_row_per_request_email(ledger, proofs) -> None:
    db, append, pages = ledger
    proofs("change_to_filed")
    _refuse(db, append)
    assert _refuse(db, append, code="prior_several_drafts") is True
    assert len(_rows(db)) == 1 and len(pages) == 1


def test_the_database_refuses_a_second_hand_over_row_for_an_email(ledger, proofs) -> None:
    """The rule holds below the code too: a partial unique index on the request email."""
    db, append, _pages = ledger
    proofs("change_to_filed")
    _refuse(db, append)
    conn = sqlite3.connect(db)
    try:
        with pytest.raises(sqlite3.IntegrityError):
            conn.execute(
                "INSERT INTO smd_owed (id, created_at, kind, request_ref, taker, reason) VALUES (?,?,?,?,?,?)",
                ("X", "t", "drafting_refused", REQUEST, "workspace", "change_to_filed"),
            )
    finally:
        conn.close()


def test_an_email_smd_already_owes_by_hand_is_not_handed_over(ledger, proofs) -> None:
    db, append, _pages = ledger
    _refuse(db, append, code="filing_target")
    proofs("change_to_filed")
    _refuse(db, append)
    assert [r["taker"] for r in _rows(db)] == ["", ""]


def test_a_could_not_is_final_for_that_email(ledger, proofs) -> None:
    """FALSIFIER: let a second call open a row and an ended hand-over hands itself over again."""
    db, append, pages = ledger
    proofs("change_to_filed")
    _refuse(db, append)
    (row,) = _rows(db)
    assert handover.end_could_not(db, append, row["id"], "needs_firm_input") is True
    assert handover.end_could_not(db, append, row["id"], "needs_firm_input") is False  # paged once
    assert _refuse(db, append) is True
    (ended,) = _rows(db)
    assert ended["taker"] == "smd" and ended["closed_at"] is None  # still SMD's to finish, listed
    assert [p["kind"] for p in pages] == [smd_owed.KIND_DRAFTING, smd_owed.KIND_DRAFTING]
    assert "could_not:needs_firm_input" in pages[1]["detail"]


def test_a_could_not_code_off_the_closed_list_is_refused(ledger, proofs) -> None:
    db, append, _pages = ledger
    proofs("change_to_filed")
    _refuse(db, append)
    with pytest.raises(ValueError):
        handover.end_could_not(db, append, _rows(db)[0]["id"], "I could not")


# -- the seat's deadline ---------------------------------------------------------------


def test_the_sweep_ends_a_row_past_its_deadline_and_pages_once(ledger, proofs) -> None:
    """FALSIFIER: the seat keeps the clock; with the sweep gone a row nobody delivers waits forever."""
    db, append, pages = ledger
    proofs("change_to_filed")
    _refuse(db, append)
    _refuse(db, append, ref=OTHER)
    early = datetime.now(timezone.utc) + timedelta(hours=1)
    assert handover.sweep(db, append, now=early) == []
    late = datetime.now(timezone.utc) + handover.DEADLINE + timedelta(minutes=1)
    ended = handover.sweep(db, append, now=late)
    assert len(ended) == 2 and handover.sweep(db, append, now=late) == []
    assert [r["taker"] for r in _rows(db)] == ["smd", "smd"]
    assert len(pages) == 4 and all("could_not:deadline" in p["detail"] for p in pages[2:])


def test_a_page_that_did_not_land_leaves_the_row_for_the_next_sweep(ledger, proofs) -> None:
    db, append, _pages = ledger
    proofs("change_to_filed")
    _refuse(db, append)
    late = datetime.now(timezone.utc) + handover.DEADLINE + timedelta(minutes=1)
    assert handover.sweep(db, lambda _row: None, now=late) == []
    assert _rows(db)[0]["taker"] == "workspace"
    assert len(handover.sweep(db, append, now=late)) == 1


def test_the_sweep_verb_is_the_runners(seat, tmp_path, proofs) -> None:
    broker, db, *_ = seat
    broker.audit_db_path = db
    with pytest.raises(PermissionError):
        call(broker, "handover_sweep")
    assert call(broker, "handover_sweep", uid=0) == {"ok": True, "ended": []}


# -- a drafting job that ended held or failed -------------------------------------------


def _job_ends(broker, state: str, reason: str) -> str:
    job = submit(broker)["job_id"]
    call(broker, "drafting_job_record", uid=0, job_id=job, state=state, fields={"reason": reason})
    return job


def test_an_admitted_job_stop_opens_a_hand_over_row(seat, proofs) -> None:
    broker, db, *_ = seat
    proofs("job_stopped")
    job = _job_ends(broker, "held", "revise_no_such_number: the change names an item the document does not have")
    (row,) = smd_owed.open_items(db)["owed"]
    assert (row["kind"], row["taker"], row["reason"], row["refusal_code"]) == (
        smd_owed.KIND_JOB_STOPPED,
        "workspace",
        "job_stopped",
        "revise_no_such_number",
    )
    assert json.loads(_rows(db)[0]["envelope_json"]) == {"job_id": job}


def test_a_job_stop_writes_nothing_with_the_switch_off_or_on_an_exception(seat, proofs) -> None:
    broker, db, *_ = seat
    _job_ends(broker, "held", "revise_no_such_number: a sentence")
    proofs("job_stopped")
    _job_ends(broker, "failed", "stopped_by_smd: by someone")
    _job_ends(broker, "held", "held_for_smd_discarded: SMD discarded the draft")
    conn = sqlite3.connect(db)
    try:
        tables = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        count = conn.execute("SELECT COUNT(*) FROM smd_owed").fetchone()[0] if "smd_owed" in tables else 0
    finally:
        conn.close()
    assert count == 0


def test_a_job_stop_row_leaves_the_open_read_once_the_job_is_delivered(seat, proofs) -> None:
    broker, db, *_ = seat
    proofs("job_stopped")
    job = _job_ends(broker, "failed", "revise_not_pinned: a sentence")
    assert len(smd_owed.open_items(db)["owed"]) == 1
    call(broker, "drafting_job_record", uid=0, job_id=job, state="running", fields={})
    call(broker, "drafting_job_record", uid=0, job_id=job, state="delivered", fields={"reason": "done"})
    assert smd_owed.open_items(db)["owed"] == []


# -- the hourly triage sees it from the minute it opens -----------------------------------


def test_the_open_read_carries_the_hand_over_columns(ledger, proofs) -> None:
    db, append, _pages = ledger
    proofs("change_to_filed")
    _refuse(db, append)
    (row,) = smd_owed.open_items(db)["owed"]
    assert row["taker"] == "workspace" and row["reason"] == "change_to_filed" and row["deadline_at"]


def test_a_table_from_before_the_hand_over_gains_its_columns(tmp_path) -> None:
    db = str(tmp_path / "old.db")
    conn = sqlite3.connect(db)
    conn.execute(
        "CREATE TABLE smd_owed (id TEXT PRIMARY KEY, created_at TEXT NOT NULL, kind TEXT NOT NULL, "
        "request_ref TEXT NOT NULL, document_class TEXT NOT NULL DEFAULT '', matter_number TEXT NOT NULL DEFAULT '', "
        "refusal_code TEXT NOT NULL DEFAULT '', detail TEXT NOT NULL DEFAULT '', envelope_json TEXT, "
        "closed_at TEXT, closed_why TEXT)"
    )
    conn.execute("INSERT INTO smd_owed (id, created_at, kind, request_ref) VALUES ('A', 't', 'help_question', 'r')")
    conn.commit()
    conn.close()
    (row,) = smd_owed.open_items(db)["owed"]
    assert (row["taker"], row["reason"], row["deadline_at"]) == ("", "", "")


def test_the_lane_proof_validator_knows_the_same_reasons() -> None:
    """The runner's validator keeps its own copy (it does not import the broker): kept in step here."""
    import sys
    from pathlib import Path

    sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "runners" / "jobs"))
    from jobs import lane_proof

    assert lane_proof.HANDOVER_REASONS == handover.REASONS


def test_a_chronology_that_stopped_on_an_admitted_code_is_handed_over(tmp_path, proofs) -> None:
    from workspace_broker.tests.test_medchron_verbs import ROOT, envelope
    from workspace_broker.tests.test_medchron_verbs import call as m_call

    from workspace_broker.audit_ledger import LedgerWriter
    from workspace_broker.medchron_ledger import MedchronLedger
    from workspace_broker.medchron_verbs import MedchronVerbs
    from workspace_broker.tests.test_medchron_verbs import AGENT_UID, CUSTOMER_YAML, GATEWAY_PID

    db = str(tmp_path / "audit.db")
    (tmp_path / "customer.yaml").write_text(CUSTOMER_YAML)
    v = MedchronVerbs(
        MedchronLedger(db, tmp_path / "queue"),
        customer_yaml=str(tmp_path / "customer.yaml"),
        customer_slug="example",
        audit_append=LedgerWriter(db).append,
        gateway_pid=GATEWAY_PID,
        resolve_agent_uid=lambda: AGENT_UID,
    )
    proofs("job_stopped")
    job = m_call(v, "medchron_job_submit", envelope=envelope(request_ref="<chron1@mail.firm.example>"))["job_id"]
    m_call(
        v,
        "medchron_job_record",
        peer_pid=1,
        peer_uid=ROOT,
        job_id=job,
        state="held",
        fields={"reason": "records_unreadable: x"},
    )
    (row,) = smd_owed.open_items(db)["owed"]
    assert (row["kind"], row["taker"], row["refusal_code"]) == (
        handover.KIND_MEDCHRON_STOPPED,
        "workspace",
        "records_unreadable",
    )


def test_a_demand_that_stopped_on_an_admitted_code_is_handed_over(tmp_path, proofs) -> None:
    from workspace_broker.tests.test_demand_verbs import call as d_call
    from workspace_broker.tests.test_demand_verbs import submit as d_submit
    from workspace_broker.audit_ledger import LedgerWriter
    from workspace_broker.demand_ledger import DemandLedger
    from workspace_broker.demand_verbs import DemandVerbs
    from workspace_broker.server import Broker
    from workspace_broker.tests.test_demand_verbs import AGENT_UID, GATEWAY_PID, YAML

    db = str(tmp_path / "audit.db")
    writer = LedgerWriter(db)
    (tmp_path / "customer.yaml").write_text(YAML.format(allowance=25))
    broker = Broker.__new__(Broker)
    broker.gateway_pid, broker.agent_uid, broker.ledger = GATEWAY_PID, AGENT_UID, writer
    broker.demand = DemandVerbs(
        DemandLedger(db, tmp_path / "q"), customer_yaml=str(tmp_path / "customer.yaml"), audit_append=writer.append
    )
    proofs("job_stopped")
    job = d_submit(broker)["job_id"]
    d_call(broker, "demand_job_record", uid=0, job_id=job, state="failed", fields={"reason": "placeholder_in_paper: x"})
    (row,) = smd_owed.open_items(db)["owed"]
    assert (row["kind"], row["taker"], row["refusal_code"]) == (
        handover.KIND_DEMAND_STOPPED,
        "workspace",
        "placeholder_in_paper",
    )


def test_a_hand_over_rows_deadline_is_exact_however_far_the_clock_moves_between_reads(
    ledger, proofs, monkeypatch
) -> None:
    """FALSIFIER: stamp ``created_at`` and ``deadline_at`` from two clock reads again and this fails,
    because every read of this clock moves it on a full second (the CI flake moved it a millisecond)."""
    start = datetime(2026, 12, 10, 18, 0, 0, tzinfo=timezone.utc)
    reads = {"n": 0}

    class _Ticking(datetime):
        @classmethod
        def now(cls, tz=None):
            reads["n"] += 1
            return start + timedelta(seconds=reads["n"])

    from workspace_broker import audit_ledger

    for module in (smd_owed, handover, audit_ledger):
        monkeypatch.setattr(module, "datetime", _Ticking, raising=False)
    db, append, _pages = ledger
    proofs("change_to_filed")
    assert _refuse(db, append) is True
    (row,) = _rows(db)
    opened = datetime.strptime(row["created_at"], "%Y-%m-%dT%H:%M:%S.%fZ")
    due = datetime.strptime(row["deadline_at"], "%Y-%m-%dT%H:%M:%S.%fZ")
    assert reads["n"] >= 1
    assert due - opened == handover.DEADLINE


@pytest.mark.parametrize(
    "reason",
    [
        "a_code_never_seen_before: a sentence",
        "served_prior_draft: the served set is our own earlier draft",
        "filing_send_unknown: whether it reached the matter is unknown",  # the agents check what was filed
        "gate_refused: a sentence",
        "allowance_spent: the month is spent",  # a cap: run inside the firm's caps, escalated if hit
        "walled_text: words from behind the privilege wall",
    ],
)
def test_a_seat_held_drafting_job_follows_the_same_one_rule(seat, proofs, reason) -> None:
    """The Captain (12-14): any job the Operator did not finish goes to the workspace, seat-held ones too.
    FALSIFIER: keep a deny-list on the seat and the review hold or an unknown reason waits for a person."""
    broker, db, *_ = seat
    proofs("job_stopped")
    _job_ends(broker, "held", reason)
    (row,) = smd_owed.open_items(db)["owed"]
    assert (row["taker"], row["reason"]) == ("workspace", "job_stopped")


@pytest.mark.parametrize(
    "reason",
    [
        "stopped_by_smd: by someone",  # a person's stop
        "stop_requested: a person asked for the job to stop",
        "held_for_smd_discarded: SMD discarded the draft",  # a person's discard
        "held_for_smd: held for a person to read before it is filed",  # the review hold a person configured
        "review_held: held for a person to read before it is filed",
        "cost_declined: the client chose not to go over the limit",  # a client's declined spend
    ],
)
def test_the_two_exceptions_never_hand_over_from_the_seat(seat, proofs, reason) -> None:
    broker, db, *_ = seat
    proofs("job_stopped")
    _job_ends(broker, "held", reason)
    assert smd_owed.open_items(db)["owed"] == []


def test_the_rule_is_one_line_with_two_exceptions() -> None:
    assert set(handover.NOT_HANDED_OVER) == {
        "stop_requested",
        "stopped_by_smd",
        "held_for_smd_discarded",
        "held_for_smd",
        "review_held",
        "cost_declined",
    }
    for code in ("anything", "", "cost_limit", "per_job_cap", "filing_send_unknown"):
        assert handover.hands_over(code), code
    for code in handover.NOT_HANDED_OVER:
        assert not handover.hands_over(code), code
    for kind in handover.STOPPED_KINDS:
        assert handover.admitted(kind, "a_code_never_seen") and not handover.admitted(kind, "cost_declined")
