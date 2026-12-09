"""Every job's measurements and limits, and the seat's ``limits.mode: proceed``, on the broker (Captain,
2026-12-08: "we are lifting all of the limits for now. track them so we can price/charge for them").

The one setting read; the two columns every lane's jobs table gains; the root verb that fills them; the
month's read, which derives what a job went past from them; the queue file's stamp; and every queue-time
limit the setting lifts (each lane's spent month, the drafting and demand counts). Without the setting each
of those refuses exactly as before (the lanes' own tests). Every name here is invented."""

from __future__ import annotations

import json
import sqlite3
from datetime import datetime, timezone

import pytest

from workspace_broker import job_measures as jm
from workspace_broker.demand_ledger import DemandLedger, SubmitRefused as DemandRefused
from workspace_broker.drafting_ledger import DraftingLedger, SubmitRefused as DraftingRefused
from workspace_broker.tests import test_casefile_verbs as cf
from workspace_broker.tests import test_demand_ledger as dl
from workspace_broker.tests import test_demand_verbs as dmv
from workspace_broker.tests import test_drafting_ledger as dr
from workspace_broker.tests import test_drafting_verbs as dv
from workspace_broker.tests import test_litigation_verbs as lv
from workspace_broker.tests import test_negotiation_verbs as nv
from workspace_broker.tests import test_records_verbs as rv

seat_cf = cf.seat
seat_dv = dv.seat
seat_dmv = dmv.seat
seat_lv = lv.seat
seat_nv = nv.seat
seat_rv = rv.seat
OTHER = {"id": dr.LIBRARY, "number": "900202"}
REF2 = "<CB9x8y7z@mail.firm.example>"


@pytest.fixture
def lifted(monkeypatch):
    monkeypatch.setattr(jm, "lifted", lambda path=None: True)


def _row(db: str, table: str, job_id: str) -> dict:
    conn = sqlite3.connect(db)
    conn.row_factory = sqlite3.Row
    try:
        return dict(conn.execute(f"SELECT * FROM {table} WHERE id = ?", (job_id,)).fetchone())  # noqa: S608 - a test's own table name
    finally:
        conn.close()


# -- the setting ------------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("text", "want"),
    [
        ("limits:\n  mode: proceed\n", True),
        ("limits:\n  mode: '  Proceed '\n", True),
        ("limits:\n  mode: stop\n", False),
        ("limits: proceed\n", False),  # the mode is named, never implied
        ("other:\n  mode: proceed\n", False),
        ("limits: [proceed\n", False),  # unreadable: fail closed
    ],
)
def test_only_limits_mode_proceed_lifts(tmp_path, text, want) -> None:
    path = tmp_path / "customer.yaml"
    path.write_text(text, encoding="utf-8")
    assert jm.lifted(path) is want


def test_an_absent_file_lifts_nothing(tmp_path, monkeypatch) -> None:
    monkeypatch.setenv(jm.CUSTOMER_YAML_ENV, str(tmp_path / "missing.yaml"))
    assert jm.lifted() is False


# -- the columns, the verb and the read -------------------------------------------------------------


def test_every_lane_table_gains_the_two_columns(tmp_path) -> None:
    db = str(tmp_path / "audit.db")
    DraftingLedger(db, tmp_path / "q")
    DemandLedger(db, tmp_path / "q2")
    conn = sqlite3.connect(db)
    try:
        for table in ("drafting_jobs", "demand_jobs"):
            have = {r[1] for r in conn.execute(f"PRAGMA table_info({table})")}
            assert set(jm.COLUMNS) <= have, table
    finally:
        conn.close()


class _Broker:
    def __init__(self, db: str) -> None:
        self.audit_db_path = db


def _verb(db: str, **request) -> dict:
    return jm.record_verb(_Broker(db), "job_measures_record", request, 1, 0)  # type: ignore[arg-type]


def test_the_verb_is_root_only_and_merges_onto_the_jobs_row(tmp_path) -> None:
    from workspace_broker import verbs

    assert verbs.TABLE["job_measures_record"].auth == frozenset({verbs.ROOT})
    db = str(tmp_path / "audit.db")
    job = DraftingLedger(db, tmp_path / "q").submit(dr._env(), allowance=25)
    assert _verb(db, lane="drafting", job_id=job, limits={"cap_cents": 1000}) == {"ok": True, "written": True}
    _verb(db, lane="drafting", job_id=job, measures={"pages": 40}, limits={"budget_cents": 5000})
    row = _row(db, "drafting_jobs", job)
    assert json.loads(row["measures_json"]) == {"pages": 40}
    # the queue's count, the daemon's cap and the later budget, merged
    assert json.loads(row["limits_json"]) == {
        "budget_cents": 5000,
        "cap_cents": 1000,
        "count_allowance": 25,
        "count_used": 0,
    }
    assert _verb(db, lane="drafting", job_id="01NOSUCHJOB", limits={"cap_cents": 1}) == {"ok": True, "written": False}


@pytest.mark.parametrize(
    "request_",
    [
        {"lane": "nolane", "job_id": "J1"},
        {"lane": "drafting", "job_id": ""},
        {"lane": "drafting", "job_id": "J1", "limits": {"cap_cents": -1}},
        {"lane": "drafting", "job_id": "J1", "limits": {"cap_cents": True}},
        {"lane": "drafting", "job_id": "J1", "limits": {"what": 1}},
        {"lane": "drafting", "job_id": "J1", "measures": {"pages": 1.5}},
    ],
)
def test_a_malformed_record_is_refused(tmp_path, request_) -> None:
    with pytest.raises(ValueError):
        _verb(str(tmp_path / "audit.db"), **request_)


@pytest.mark.parametrize(
    ("limits", "cents", "pages", "want"),
    [
        ({"cap_cents": 1000, "budget_cents": 5000, "month_cents_used": 4500}, 1600, None, (0, 600, 1100, 0)),
        ({"cap_cents": 1000, "budget_cents": 5000, "month_cents_used": 5200}, 300, None, (0, 0, 300, 0)),
        ({"cap_cents": 1000, "budget_cents": 5000, "month_cents_used": 0}, 900, None, (0, 0, 0, 0)),
        ({"pages_left": 500}, 0, 900, (400, 0, 0, 0)),
        ({"count_allowance": 25, "count_used": 25}, 0, None, (0, 0, 0, 1)),
        ({"count_allowance": 25, "count_used": 24}, 0, None, (0, 0, 0, 0)),
        ({}, 99_999, 99_999, (0, 0, 0, 0)),  # no limit on record: nothing is over
    ],
)
def test_what_a_job_went_past_is_measurement_minus_limit(limits, cents, pages, want) -> None:
    got = jm.over({"limits": limits, "cents": cents, "pages": pages})
    assert (got["pages_over"], got["cents_over_cap"], got["cents_over_month"], got["count_over"]) == want


def test_the_month_reads_every_lanes_jobs_with_their_measures_and_what_they_passed(tmp_path, capsys) -> None:
    db = str(tmp_path / "audit.db")
    led = DraftingLedger(db, tmp_path / "q")
    job = led.submit(dr._env(), allowance=1)
    led.record(job, "running", {})
    led.record(
        job, "delivered", {"cents": 1500, "folder_id": "f-1", "delivery": {"files": [{"name": "a"}, {"name": "b"}]}}
    )
    _verb(db, lane="drafting", job_id=job, measures={"pages": 12}, limits={"cap_cents": 1000})
    month = _row(db, "drafting_jobs", job)["created_at"][:7]
    assert jm.main(["--month", month, "--db", db]) == 0
    got = json.loads(capsys.readouterr().out)
    (one,) = got["jobs"]
    assert (one["lane"], one["kind"], one["cents"], one["pages"], one["documents"]) == (
        "drafting", "discovery_response", 1500, 12, 2,
    )  # fmt: skip
    assert one["over"]["cents_over_cap"] == 500 and one["over"]["count_over"] == 0
    assert got["totals"]["drafting"]["cents_over_cap"] == 500 and got["totals"]["drafting"]["documents"] == 2
    assert "requester" not in one and "matter_number" not in one  # job ids and figures only
    assert jm.main(["--month", month, "--db", str(tmp_path / "missing.db")]) == 1


# -- the queue file's stamp -------------------------------------------------------------------------


def test_the_queue_file_carries_the_setting_only_when_it_is_on(tmp_path, monkeypatch) -> None:
    path = tmp_path / "customer.yaml"
    monkeypatch.setenv(jm.CUSTOMER_YAML_ENV, str(path))
    path.write_text("other: 1\n", encoding="utf-8")
    job = DraftingLedger(str(tmp_path / "a.db"), tmp_path / "q1").submit(dr._env())
    assert "limits" not in json.loads((tmp_path / "q1" / f"{job}.json").read_text())
    path.write_text("limits:\n  mode: proceed\n", encoding="utf-8")
    job = DraftingLedger(str(tmp_path / "b.db"), tmp_path / "q2").submit(dr._env())
    assert json.loads((tmp_path / "q2" / f"{job}.json").read_text())["limits"] == "proceed"


# -- the per-cycle counts ---------------------------------------------------------------------------


def test_a_draft_past_the_count_is_queued_with_the_count_it_passed(tmp_path, lifted) -> None:
    db = str(tmp_path / "audit.db")
    ledger = DraftingLedger(db, tmp_path / "queue")
    ledger.submit(dr._env(), allowance=1)
    job = ledger.submit(dr._env(matter=OTHER, request_ref=REF2), allowance=1)
    assert json.loads(_row(db, "drafting_jobs", job)["limits_json"]) == {"count_allowance": 1, "count_used": 1}


def test_without_the_setting_the_draft_past_the_count_is_refused(tmp_path) -> None:
    ledger = DraftingLedger(str(tmp_path / "audit.db"), tmp_path / "queue")
    ledger.submit(dr._env(), allowance=1)
    with pytest.raises(DraftingRefused):
        ledger.submit(dr._env(matter=OTHER, request_ref=REF2), allowance=1)


def test_a_demand_past_the_count_is_queued_with_the_count_it_passed(tmp_path, lifted) -> None:
    db = str(tmp_path / "audit.db")
    ledger = DemandLedger(db, tmp_path / "queue")
    ledger.submit(dl._env(), allowance=1)
    job = ledger.submit(dl._env(matter=OTHER, request_ref=REF2), allowance=1)
    assert json.loads(_row(db, "demand_jobs", job)["limits_json"]) == {"count_allowance": 1, "count_used": 1}


def test_without_the_setting_the_demand_past_the_count_is_refused(tmp_path) -> None:
    ledger = DemandLedger(str(tmp_path / "audit.db"), tmp_path / "queue")
    ledger.submit(dl._env(), allowance=1)
    with pytest.raises(DemandRefused):
        ledger.submit(dl._env(matter=OTHER, request_ref=REF2), allowance=1)


def test_a_draft_past_the_count_is_accepted_at_the_door_under_the_setting(seat_dv, lifted) -> None:
    broker, _db, yaml_path, _q = seat_dv
    yaml_path.write_text(dv._yaml(allowance=1))
    dv.submit(broker)
    out = dv.submit(broker, matter={"id": dv.OTHER_MATTER, "number": "900202"})
    assert out.get("accepted") is True and "code" not in out


def test_a_demand_past_the_count_is_accepted_at_the_door_under_the_setting(seat_dmv, lifted) -> None:
    broker, _db, yaml_path, _q = seat_dmv
    yaml_path.write_text(dmv.YAML.format(allowance=1))
    first = dmv.submit(broker)
    dmv.call(broker, "demand_job_record", uid=0, job_id=first["job_id"], state="running", fields={"cents": 500})
    assert dmv.submit(broker, matter={"id": dmv.OTHER_MATTER, "number": "900202"})["accepted"] is True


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


def test_a_spent_casefile_month_queues_under_the_setting(seat_cf, tmp_path, lifted) -> None:
    (tmp_path / "casefile-broker-firm.yaml").write_text("monthly_budget_usd: 1\nper_job_cap_usd: 1\n")
    b = seat_cf["broker"]
    b.casefile._now = lambda: datetime.now(timezone.utc)
    cf.deliver_with_lines(seat_cf)
    assert cf.submit(b, message_ref="<again@mail.firm.example>")["accepted"] is True


# -- a lane keyed by job_id (records) ------------------------------------------------------------


def test_a_lane_keyed_by_job_id_is_written_and_read_back() -> None:
    """The records lane keys its jobs by ``job_id``, not ``id``: the writer finds the row and the month's
    read lists it (the read crashed on the seat with KeyError 'id', 2026-12-09)."""
    conn = sqlite3.connect(":memory:")
    conn.row_factory = sqlite3.Row
    conn.execute("CREATE TABLE records_jobs (job_id TEXT PRIMARY KEY, state TEXT, cents INTEGER, created_at TEXT)")
    conn.execute(
        "INSERT INTO records_jobs VALUES ('01JOBRECORDS0000000000000A', 'delivered', 7, '2026-12-02T10:00:00Z')"
    )
    assert jm.write(conn, "records", "01JOBRECORDS0000000000000A", {"pages": 3}, None) is True
    jobs = jm._lane_jobs(conn, "records", "2026-12")
    assert [(j["job_id"], j["cents"], j["pages"]) for j in jobs] == [("01JOBRECORDS0000000000000A", 7, 3)]
