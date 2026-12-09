"""The seat's ``limits: proceed`` on the broker (Captain, 2026-12-08): the one setting read, the ledger of
what each job went past (kept at the larger figure, read per month), the queue file's stamp, and every
queue-time limit it lifts: each lane's spent month and the per-cycle document counts. Without the setting,
each of them refuses exactly as before (the lanes' own tests)."""

from __future__ import annotations

import json
import sqlite3
from datetime import datetime, timezone

import pytest

from workspace_broker import limit_crossings as lc
from workspace_broker.demand_ledger import DemandLedger, SubmitRefused as DemandRefused
from workspace_broker.drafting_ledger import DraftingLedger, SubmitRefused as DraftingRefused

from workspace_broker.tests import test_casefile_verbs as cf
from workspace_broker.tests import test_demand_ledger as dl
from workspace_broker.tests import test_drafting_ledger as dr
from workspace_broker.tests import test_drafting_verbs as dv
from workspace_broker.tests import test_demand_verbs as dmv
from workspace_broker.tests import test_litigation_verbs as lv
from workspace_broker.tests import test_negotiation_verbs as nv
from workspace_broker.tests import test_records_verbs as rv

seat_cf = cf.seat
seat_dv = dv.seat
seat_dmv = dmv.seat
seat_lv = lv.seat
seat_nv = nv.seat
seat_rv = rv.seat


@pytest.fixture
def lifted(monkeypatch):
    monkeypatch.setattr(lc, "lifted", lambda path=None: True)


def _rows(db: str) -> list[dict]:
    conn = sqlite3.connect(db)
    conn.row_factory = sqlite3.Row
    try:
        return [dict(r) for r in conn.execute("SELECT * FROM limit_crossings ORDER BY lane, job_id")]
    finally:
        conn.close()


# -- the setting ------------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("text", "want"),
    [
        ("limits: proceed\n", True),
        ("limits: '  Proceed '\n", True),
        ("limits: stop\n", False),
        ("limits: true\n", False),
        ("other: proceed\n", False),
        ("limits: [proceed\n", False),  # unreadable: fail closed
    ],
)
def test_only_limits_proceed_lifts(tmp_path, text, want) -> None:
    path = tmp_path / "customer.yaml"
    path.write_text(text, encoding="utf-8")
    assert lc.lifted(path) is want


def test_an_absent_file_lifts_nothing(tmp_path, monkeypatch) -> None:
    monkeypatch.setenv(lc.CUSTOMER_ENV, str(tmp_path / "missing.yaml"))
    assert lc.lifted() is False


# -- the ledger -------------------------------------------------------------------------------------


def test_a_crossing_keeps_the_larger_figures_and_a_row_with_none_is_not_written(tmp_path) -> None:
    db = str(tmp_path / "audit.db")
    assert lc.record(db, "drafting", "J1", "2026-12", {"cents": 500}, "2026-12-08T10:00:00Z") is False
    figures = {"pages": 0, "cents": 1500, "cents_over_cap": 500, "cents_over_month": 0}
    assert lc.record(db, "drafting", "J1", "2026-12", figures, "2026-12-08T10:00:00Z") is True
    later = {"cents": 1200, "cents_over_cap": 200, "cents_over_month": 300}  # a replay never shrinks a figure
    assert lc.record(db, "drafting", "J1", "2026-12", later, "2026-12-08T11:00:00Z") is True
    (row,) = _rows(db)
    assert (row["cents"], row["cents_over_cap"], row["cents_over_month"]) == (1500, 500, 300)
    assert (row["first_at"], row["last_at"]) == ("2026-12-08T10:00:00Z", "2026-12-08T11:00:00Z")


@pytest.mark.parametrize(
    ("lane", "job", "month", "figures"),
    [
        ("nolane", "J1", "2026-12", {"cents_over_cap": 1}),
        ("drafting", "", "2026-12", {"cents_over_cap": 1}),
        ("drafting", "J1", "2026-13", {"cents_over_cap": 1}),
        ("drafting", "J1", "2026-12", {"cents_over_cap": -1}),
        ("drafting", "J1", "2026-12", {"cents_over_cap": True}),
        ("drafting", "J1", "2026-12", {"pages_over": 1.5}),
    ],
)
def test_a_malformed_crossing_is_refused(tmp_path, lane, job, month, figures) -> None:
    with pytest.raises(ValueError):
        lc.record(str(tmp_path / "audit.db"), lane, job, month, figures, "2026-12-08T10:00:00Z")


def test_the_month_reads_each_lanes_totals_and_every_job(tmp_path, capsys) -> None:
    db = str(tmp_path / "audit.db")
    at = "2026-12-08T10:00:00Z"
    lc.record(db, "medchron", "C1", "2026-12", {"pages": 900, "pages_over": 400, "cents": 2000}, at)
    lc.record(db, "drafting", "D1", "2026-12", {"cents": 1500, "cents_over_cap": 500}, at)
    lc.record(db, "drafting", "D2", "2026-12", {"count_over": 1}, at)
    lc.record(db, "drafting", "D3", "2026-11", {"cents_over_month": 9}, at)
    assert lc.main(["--month", "2026-12", "--db", db]) == 0
    got = json.loads(capsys.readouterr().out)
    assert [j["job_id"] for j in got["jobs"]] == ["D1", "D2", "C1"]
    assert got["totals"]["drafting"] == {
        "jobs": 2, "pages": 0, "cents": 1500, "pages_over": 0, "cents_over_cap": 500, "cents_over_month": 0,
        "count_over": 1,
    }  # fmt: skip
    assert got["totals"]["medchron"]["pages_over"] == 400
    assert lc.main(["--month", "2026-12", "--db", str(tmp_path / "empty.db")]) == 1


def test_the_verb_is_root_only_and_writes_the_row(tmp_path) -> None:
    from workspace_broker import verbs

    assert verbs.TABLE["limits_crossed_record"].auth == frozenset({verbs.ROOT})

    class B:
        audit_db_path = str(tmp_path / "audit.db")

    out = lc.record_verb(B(), "limits_crossed_record",
                         {"lane": "records", "job_id": "R1", "month": "2026-12", "cents_over_cap": 7}, 1, 0)  # fmt: skip
    assert out == {"ok": True, "written": True}
    assert _rows(B.audit_db_path)[0]["cents_over_cap"] == 7


# -- the queue file's stamp -------------------------------------------------------------------------


def test_the_queue_file_carries_the_setting_only_when_it_is_on(tmp_path, monkeypatch) -> None:
    path = tmp_path / "customer.yaml"
    monkeypatch.setenv(lc.CUSTOMER_ENV, str(path))
    path.write_text("other: 1\n", encoding="utf-8")
    off = DraftingLedger(str(tmp_path / "a.db"), tmp_path / "q1")
    job = off.submit(dr._env())
    assert "limits" not in json.loads((tmp_path / "q1" / f"{job}.json").read_text())
    path.write_text("limits: proceed\n", encoding="utf-8")
    on = DraftingLedger(str(tmp_path / "b.db"), tmp_path / "q2")
    job = on.submit(dr._env())
    assert json.loads((tmp_path / "q2" / f"{job}.json").read_text())["limits"] == "proceed"


# -- the per-cycle counts ---------------------------------------------------------------------------


def test_a_draft_past_the_count_is_queued_and_written_as_a_crossing(tmp_path, lifted) -> None:
    ledger = DraftingLedger(str(tmp_path / "audit.db"), tmp_path / "queue")
    ledger.submit(dr._env(), allowance=1)
    job = ledger.submit(dr._env(matter={"id": dr.LIBRARY, "number": "900202"}, request_ref="<CB9x8y7z@mail.firm.example>"),
                        allowance=1)  # fmt: skip
    (row,) = _rows(str(tmp_path / "audit.db"))
    assert (row["lane"], row["job_id"], row["count_over"]) == ("drafting", job, 1)


def test_without_the_setting_the_draft_past_the_count_is_refused(tmp_path) -> None:
    ledger = DraftingLedger(str(tmp_path / "audit.db"), tmp_path / "queue")
    ledger.submit(dr._env(), allowance=1)
    with pytest.raises(DraftingRefused):
        ledger.submit(dr._env(matter={"id": dr.LIBRARY, "number": "900202"}, request_ref="<CB9x8y7z@mail.firm.example>"),
                      allowance=1)  # fmt: skip


def test_a_demand_past_the_count_is_queued_and_written_as_a_crossing(tmp_path, lifted) -> None:
    ledger = DemandLedger(str(tmp_path / "audit.db"), tmp_path / "queue")
    ledger.submit(dl._env(), allowance=1)
    job = ledger.submit(dl._env(matter={"id": dl.LIBRARY, "number": "900202"}, request_ref="<CB9x8y7z@mail.firm.example>"),
                        allowance=1)  # fmt: skip
    (row,) = _rows(str(tmp_path / "audit.db"))
    assert (row["lane"], row["job_id"], row["count_over"]) == ("demand", job, 1)


def test_without_the_setting_the_demand_past_the_count_is_refused(tmp_path) -> None:
    ledger = DemandLedger(str(tmp_path / "audit.db"), tmp_path / "queue")
    ledger.submit(dl._env(), allowance=1)
    with pytest.raises(DemandRefused):
        ledger.submit(dl._env(matter={"id": dl.LIBRARY, "number": "900202"}, request_ref="<CB9x8y7z@mail.firm.example>"),
                      allowance=1)  # fmt: skip


# -- each lane's spent month ------------------------------------------------------------------------


def test_a_spent_litigation_month_queues_under_the_setting(seat_lv, lifted) -> None:
    broker, _, _, _, firm = seat_lv
    broker.litigation._now = lambda: datetime.now(timezone.utc)
    firm.write_text(lv.FIRM.format(budget=1))
    job = lv.submit(broker)["job_id"]
    lv.call(broker, "litigation_job_record", pid=1, uid=0, job_id=job, state="running", fields={})
    lv.call(broker, "litigation_job_record", pid=1, uid=0, job_id=job, state="failed", fields={"cents": 100})
    assert lv.submit(broker, message_ref="<again@mail.firm.example>")["accepted"] is True


def test_a_spent_negotiation_month_queues_under_the_setting(seat_nv, lifted) -> None:
    broker, _db, _y, _q = seat_nv
    job = nv.submit(broker)["job_id"]
    nv.call(broker, "negotiation_job_record", uid=0, job_id=job, state="running", fields={})
    nv.call(
        broker, "negotiation_job_record", uid=0, job_id=job, state="delivered", fields={"cents": 2500, "notices": []}
    )
    broker.negotiation._now = lambda: datetime.now(timezone.utc)
    assert nv.submit(broker).get("accepted") is True


def test_a_spent_records_month_queues_under_the_setting(seat_rv, lifted) -> None:
    b = seat_rv["broker"]
    job = rv.submit(b)["job_id"]
    rv.root(b, "records_job_record", job_id=job, state="running", cents=10_000)
    assert rv.submit(b, message_ref=rv.REF + "2")["accepted"] is True


def test_a_spent_casefile_month_queues_under_the_setting(seat_cf, tmp_path, monkeypatch, lifted) -> None:
    firm = tmp_path / "casefile-broker-firm.yaml"
    firm.write_text("monthly_budget_usd: 1\nper_job_cap_usd: 1\n")
    b = seat_cf["broker"]
    b.casefile._now = lambda: datetime.now(timezone.utc)
    cf.deliver_with_lines(seat_cf)
    assert cf.submit(b, message_ref="<again@mail.firm.example>")["accepted"] is True


def test_a_draft_past_the_count_is_accepted_at_the_door_under_the_setting(seat_dv, lifted) -> None:
    broker, db, yaml_path, _q = seat_dv
    yaml_path.write_text(dv._yaml(allowance=1))
    dv.submit(broker)
    out = dv.submit(broker, matter={"id": dv.OTHER_MATTER, "number": "900202"})
    assert out.get("accepted") is True and "code" not in out
    assert [r["count_over"] for r in _rows(db)] == [1]


def test_a_demand_past_the_count_is_accepted_at_the_door_under_the_setting(seat_dmv, lifted) -> None:
    broker, db, yaml_path, _q = seat_dmv
    yaml_path.write_text(dmv.YAML.format(allowance=1))
    first = dmv.submit(broker)
    dmv.call(broker, "demand_job_record", uid=0, job_id=first["job_id"], state="running", fields={"cents": 500})
    out = dmv.submit(broker, matter={"id": dmv.OTHER_MATTER, "number": "900202"})
    assert out["accepted"] is True
    assert [r["count_over"] for r in _rows(db)] == [1]
