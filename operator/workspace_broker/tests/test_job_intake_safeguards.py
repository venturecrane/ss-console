"""A gateway's job request passed to the workspace runs only the lane's SAFEGUARDS (job_intake ``handing``):
who may ask, the class switched on, the allowance. Its routing checks, the job already underway and the
duplicate, are the workspace agent's to judge (2026-12-15: a second memo on a matter with a memo open was
refused underway, its words went to the running job, and the new request reached no one). With the switch off
every check is today's. Real lanes, real ledgers; every value is invented."""

from __future__ import annotations

import json
import sqlite3

import pytest

from workspace_broker import handover
from workspace_broker.audit_ledger import LedgerWriter
from workspace_broker.demand_ledger import DemandLedger
from workspace_broker.demand_verbs import DemandVerbs
from workspace_broker.drafting_ledger import DraftingLedger
from workspace_broker.drafting_verbs import DraftingVerbs
from workspace_broker.server import Broker
from workspace_broker.tests import test_demand_verbs as demand_t
from workspace_broker.tests import test_drafting_verbs as drafting_t


@pytest.fixture
def seat(tmp_path):
    """test_drafting_verbs' broker, with its audit database where the intake opens rows."""
    broker, db, yaml_path, queue = _drafting(tmp_path)
    broker.audit_db_path = db
    return broker, db, yaml_path, queue


def _drafting(tmp_path):
    db = str(tmp_path / "audit.db")
    writer = LedgerWriter(db)
    yaml_path = tmp_path / "customer.yaml"
    yaml_path.write_text(drafting_t._yaml())
    queue = tmp_path / "drafting-queue"
    broker = Broker.__new__(Broker)
    broker.gateway_pid, broker.agent_uid, broker.ledger = drafting_t.GATEWAY_PID, drafting_t.AGENT_UID, writer
    broker.drafting = DraftingVerbs(DraftingLedger(db, queue), customer_yaml=str(yaml_path), audit_append=writer.append)
    return broker, db, yaml_path, queue


FIRST = "<CAfirst-memo@mail.firm.example>"
SECOND = "<CAsecond-memo@mail.firm.example>"


@pytest.fixture
def switch(monkeypatch):
    """The seat's ``request`` hand-over switch: on(True) / on(False)."""
    state = {"on": False}
    monkeypatch.setattr(handover, "switched_on", lambda: frozenset({handover.REQUEST}) if state["on"] else frozenset())
    return lambda on: state.update(on=on)


def _rows(db: str) -> list[dict]:
    conn = sqlite3.connect(db)
    conn.row_factory = sqlite3.Row
    try:
        return [dict(r) for r in conn.execute("SELECT * FROM smd_owed WHERE reason = 'request' ORDER BY created_at")]
    except sqlite3.OperationalError:
        return []
    finally:
        conn.close()


def _memo(broker, ref: str, **over):
    return drafting_t.submit(broker, request_ref=ref, document_class="memo", request_text=f"Invented memo ask {ref}.",
                             **over)  # fmt: skip


def test_a_second_memo_on_a_matter_with_a_memo_open_is_handed_not_refused(seat, switch) -> None:
    """FALSIFIER: run the ledger's collisions while handing and the second memo is refused ``underway``: no row
    opens, and the overlay carries its words to the running memo instead."""
    broker, db, _yaml, queue = seat
    switch(False)
    first = _memo(broker, FIRST)
    assert first["accepted"] is True
    switch(True)
    got = _memo(broker, SECOND)
    assert got.get("handed_to_workspace") is True and not got.get("underway"), got
    (row,) = _rows(db)
    assert row["request_ref"] == SECOND and json.loads(row["envelope_json"])["lane"] == "drafting"
    assert len(drafting_t.queued(queue)) == 1  # only the first memo's job is queued


def test_with_the_switch_off_the_second_memo_is_refused_underway_as_today(seat, switch) -> None:
    broker, db, _yaml, queue = seat
    switch(False)
    assert _memo(broker, FIRST)["accepted"] is True
    got = _memo(broker, SECOND)
    assert got["accepted"] is False and got["code"] == "underway" and got["underway"] is True
    assert _rows(db) == [] and len(drafting_t.queued(queue)) == 1


def test_a_safeguard_still_refuses_while_handing(seat, switch) -> None:
    """The variation: who may ask is a safeguard, never skipped. A person not named as an administrator is the
    lane's own refusal, and nothing is handed over."""
    broker, db, _yaml, queue = seat
    switch(True)
    got = _memo(broker, SECOND, requested_by="stranger@firm.example")
    assert got["accepted"] is False and got["code"] == "not_admin"
    assert _rows(db) == [] and drafting_t.queued(queue) == []


def test_a_class_not_switched_on_still_refuses_while_handing(seat, switch) -> None:
    broker, db, yaml_path, _queue = seat
    yaml_path.write_text(drafting_t._yaml(classes="'memo'"))
    switch(True)
    got = drafting_t.submit(broker, request_ref=SECOND)  # a mediation brief, not switched on
    assert got["accepted"] is False and got["code"] == "class_not_enabled" and _rows(db) == []


@pytest.fixture
def dseat(tmp_path):
    """test_demand_verbs' broker, with the demand lane's real verbs and ledger."""
    db = str(tmp_path / "audit.db")
    writer = LedgerWriter(db)
    yaml_path = tmp_path / "customer.yaml"
    yaml_path.write_text(demand_t.YAML.format(allowance=25))
    queue = tmp_path / "demand-queue"
    broker = Broker.__new__(Broker)
    broker.gateway_pid, broker.agent_uid, broker.ledger = demand_t.GATEWAY_PID, demand_t.AGENT_UID, writer
    broker.demand = DemandVerbs(DemandLedger(db, queue), customer_yaml=str(yaml_path), audit_append=writer.append)
    broker.audit_db_path = db
    return broker, db, yaml_path, queue


def test_a_second_demand_on_a_matter_with_a_demand_open_is_handed(dseat, switch) -> None:
    """The demand lane's own underway check (demand_ledger ``twin``) is routing too."""
    broker, db, _yaml, queue = dseat
    switch(False)
    assert demand_t.submit(broker, request_ref=FIRST)["accepted"] is True
    switch(True)
    got = demand_t.submit(broker, request_ref=SECOND)
    assert got.get("handed_to_workspace") is True, got
    assert [r["request_ref"] for r in _rows(db)] == [SECOND]
    switch(False)
    refused = demand_t.submit(broker, request_ref="<CAthird-demand@mail.firm.example>")
    assert refused["accepted"] is False and "underway" in refused["reason"]
