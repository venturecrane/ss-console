"""A firm person's job request goes straight to the firm's workspace at intake (``job_intake.py``, reason
``request``): the email's hand-over row opens and no lane job starts; root's and the scheduled lanes' submits,
and a plain question (which calls no submit), take today's path. Every value is invented."""

from __future__ import annotations

import json
import sqlite3
from types import SimpleNamespace

import pytest

from workspace_broker import handover, job_intake, verbs
from workspace_broker.tests import test_demand_verbs as demand_seat
from workspace_broker.tests.test_handover import ledger, proofs  # noqa: F401 - pytest finds the imported fixtures by name

GATEWAY = 4242
EMAIL = "<CAjobrequest1@mail.firm.example>"


def _rows(db: str) -> list[dict]:
    conn = sqlite3.connect(db)
    conn.row_factory = sqlite3.Row
    try:
        if not conn.execute("SELECT 1 FROM sqlite_master WHERE name='smd_owed'").fetchone():
            return []  # nothing was ever written
        return [dict(r) for r in conn.execute("SELECT * FROM smd_owed ORDER BY created_at, id")]
    finally:
        conn.close()


def _broker(db: str) -> SimpleNamespace:
    return SimpleNamespace(audit_db_path=db, gateway_pid=GATEWAY)


def _submit(lane_calls: list, broker: SimpleNamespace, action: str, pid: int, envelope: dict) -> dict:
    def lane(_broker, act, _request, _pid, _uid):
        job_intake.at_create()  # every check passed: where a lane's ledger would write its job
        lane_calls.append(act)
        return {"ok": True, "accepted": True, "job_id": "JOB-INVENTED"}

    return job_intake.straight_to_workspace(lane)(broker, action, {"action": action, "envelope": envelope}, pid, 1000)


def _envelope(**extra: str) -> dict:
    return {"request_ref": EMAIL, "matter": {"number": "9999-INV"}, "document_class": "memo", **extra}


@pytest.mark.parametrize("action", sorted(job_intake.LANES))
def test_a_job_email_opens_the_row_and_starts_no_lane_job(ledger, proofs, action) -> None:
    """FALSIFIER: drop the wrapper from the submit verb and the lane queues its own job."""
    db, _append, pages = ledger
    proofs(handover.REQUEST)
    calls: list = []
    got = _submit(calls, _broker(db), action, GATEWAY, _envelope())
    assert got == {
        "ok": True,
        "accepted": False,
        "code": "handed_to_workspace",
        "handed_to_workspace": True,
        "smd_told": False,
    }
    assert calls == []
    (row,) = _rows(db)
    assert (row["kind"], row["taker"], row["reason"]) == (handover.KIND_JOB_REQUEST, "workspace", "request")
    assert row["request_ref"] == EMAIL and row["deadline_at"]
    # The workspace reads the lane back with the row (its kind and cap there), and the matter the turn named, a
    # number alone included (the records tool names no id). Each lane's real envelope: test_job_intake_envelopes.py
    # in the overlay's tests.
    assert json.loads(row["envelope_json"]) == {"lane": job_intake.LANES[action],
                                                "matter": {"id": "", "number": "9999-INV"}}  # fmt: skip
    assert pages == []
    # The same email again (a redelivery): still the workspace's, one row, still no lane job.
    assert _submit(calls, _broker(db), action, GATEWAY, _envelope())["handed_to_workspace"] is True
    assert len(_rows(db)) == 1 and calls == []


def test_switch_off_the_lane_takes_it_as_today(ledger, proofs) -> None:
    db, _append, _pages = ledger
    proofs(handover.NO_REPLY)  # every other reason may be on; this one is off
    calls: list = []
    got = _submit(calls, _broker(db), "drafting_job_submit", GATEWAY, _envelope())
    assert got["accepted"] is True and calls == ["drafting_job_submit"] and _rows(db) == []


def test_root_and_an_email_with_no_message_id_take_todays_path(ledger, proofs) -> None:
    db, _append, _pages = ledger
    proofs(handover.REQUEST)
    calls: list = []
    _submit(calls, _broker(db), "drafting_job_submit", 1, _envelope())  # root, not the gateway
    _submit(calls, _broker(db), "records_job_submit", GATEWAY, _envelope(request_ref=""))
    assert calls == ["drafting_job_submit", "records_job_submit"] and _rows(db) == []


def test_only_the_four_email_submits_are_passed_on() -> None:
    """A plain question calls no submit; the scheduled lanes (negotiation, litigation) are never wrapped."""
    wrapped = {
        v.name
        for v in verbs.VERBS
        if getattr(v.handler, "__wrapped__", None) is not None and v.name.endswith("_job_submit")
    }
    assert (
        wrapped
        == set(job_intake.LANES)
        == {
            "drafting_job_submit",
            "demand_job_submit",
            "records_job_submit",
            "medchron_job_submit",
        }
    )
    for name in ("litigation_job_submit", "negotiation_job_submit", "smd_owed_record"):
        assert getattr(verbs.TABLE[name].handler, "__wrapped__", None) is None


def test_the_firm_seat_has_the_switch_on() -> None:
    """Turned on once the firm's workspace runs the image with bin/ops-monitor (the seat's switch reaches it by
    Deploy at merge, the workspace's scripts only at ``ops-workspace update``)."""
    from pathlib import Path

    import yaml

    seat = Path(__file__).resolve().parents[2] / "customers" / "ashton-price" / "lane-proofs.yaml"
    assert handover.REQUEST in handover.REASONS
    assert handover.REQUEST in yaml.safe_load(seat.read_text())[handover.SWITCH_KEY]


def test_the_row_keeps_the_matter_the_turn_named_and_the_request_words(ledger, proofs) -> None:
    db, _append, _pages = ledger
    proofs(handover.REQUEST)
    env = _envelope(matter={"id": "mat-invented-1", "number": "9999-INV"}, request_text="Invented words.")
    _submit([], _broker(db), "demand_job_submit", GATEWAY, env)
    (row,) = _rows(db)
    kept = json.loads(row["envelope_json"])
    want = {
        "lane": "demand",
        "matter": {"id": "mat-invented-1", "number": "9999-INV"},
        "request_text": "Invented words.",
    }
    assert kept == want


def test_a_lane_refusal_is_the_lanes_own_answer_and_opens_no_row(ledger, proofs) -> None:
    """FALSIFIER: open the row before the lane's handler runs (the bug review of PR #4664) and a request the lane
    refuses (not an administrator, a spent allowance, a job already underway) is done all the same."""
    db, _append, _pages = ledger
    proofs(handover.REQUEST)
    said = {"ok": True, "accepted": False, "reason": "invented refusal", "code": "underway", "underway": True}

    def lane(_broker, _act, _request, _pid, _uid):
        return said

    wrapped = job_intake.straight_to_workspace(lane)
    got = wrapped(_broker(db), "drafting_job_submit", {"envelope": _envelope()}, GATEWAY, 1000)
    assert got == said and _rows(db) == []


def _demand_broker(tmp_path):
    """The demand lane's own test seat (test_demand_verbs.py), behind the real broker."""
    from workspace_broker.audit_ledger import LedgerWriter
    from workspace_broker.demand_ledger import DemandLedger
    from workspace_broker.demand_verbs import DemandVerbs
    from workspace_broker.server import Broker

    db = str(tmp_path / "audit.db")
    writer = LedgerWriter(db)
    yaml_path = tmp_path / "customer.yaml"
    yaml_path.write_text(demand_seat.YAML.format(allowance=25))
    queue = tmp_path / "demand-queue"
    broker = Broker.__new__(Broker)
    broker.gateway_pid = demand_seat.GATEWAY_PID
    broker.agent_uid = demand_seat.AGENT_UID
    broker.ledger = writer
    broker.audit_db_path = db
    broker.demand = DemandVerbs(DemandLedger(db, queue), customer_yaml=str(yaml_path), audit_append=writer.append)
    return broker, db, queue


def test_the_row_opens_where_the_job_would_be_written_never_before_it(tmp_path, proofs) -> None:
    """The real demand lane behind the real broker, with ``request`` on: a non-administrator and a second
    request on a matter whose demand is underway get the lane's own refusal and no row; an administrator's
    fresh request opens the row, and no demand job or queue file is written. FALSIFIER: on the old wrapper the
    non-administrator's request opened a row."""
    proofs(handover.REQUEST)
    broker, db, queue = _demand_broker(tmp_path)
    nobody = demand_seat.submit(broker, requested_by="staff@firm.example")
    assert nobody["accepted"] is False and "Named Administrators" in nobody["reason"] and _rows(db) == []
    handed = demand_seat.submit(broker)
    assert handed["handed_to_workspace"] is True
    (row,) = _rows(db)
    assert row["reason"] == handover.REQUEST
    conn = sqlite3.connect(db)
    try:
        assert conn.execute("SELECT COUNT(*) FROM demand_jobs").fetchone()[0] == 0
    finally:
        conn.close()
    assert not queue.exists() or not list(queue.glob("*.json"))
    # Root queues its own job on the matter (today's path), and the firm's next request there is underway.
    job = demand_seat.call(broker, "demand_job_submit", pid=1, uid=0, envelope=demand_seat._envelope(
        request_ref="<root-queued@mail.firm.example>"))  # fmt: skip
    assert job["accepted"] is True
    second = demand_seat.submit(broker, request_ref="<second-ask@mail.firm.example>")
    assert second["accepted"] is False and "already underway" in second["reason"]
    assert len(_rows(db)) == 1


def test_a_request_rows_deadline_has_room_for_the_whole_job(ledger, proofs) -> None:
    """FALSIFIER: give a request row the general 3-hour DEADLINE and a chronology or demand is swept
    could-not mid-run, never filed."""
    from datetime import datetime

    db, _append, _pages = ledger
    proofs(handover.REQUEST)
    _submit([], _broker(db), "medchron_job_submit", GATEWAY, _envelope())
    (row,) = _rows(db)
    opened, due = (datetime.fromisoformat(row[k].replace("Z", "+00:00")) for k in ("created_at", "deadline_at"))
    assert due - opened == handover.REQUEST_DEADLINE
    assert handover.REQUEST_DEADLINE > handover.DEADLINE


def test_each_lanes_ledger_hands_over_at_its_write_and_writes_nothing(tmp_path) -> None:
    """Under a gateway's passed-on submit the drafting, demand and medchron ledgers stop at their job's write:
    no row, no queue file. Outside it they write as ever. FALSIFIER: drop ``job_intake.at_create`` from a
    ledger's submit and that lane queues its own job on the seat."""
    from workspace_broker.demand_ledger import DemandLedger
    from workspace_broker.drafting_ledger import DraftingLedger
    from workspace_broker.medchron_ledger import MedchronLedger
    from workspace_broker.tests import test_demand_ledger, test_drafting_ledger, test_medchron_verbs

    # The count of each lane's job rows, a fixed statement per table.
    counts = {
        "drafting": "SELECT COUNT(*) FROM drafting_jobs",
        "demand": "SELECT COUNT(*) FROM demand_jobs",
        "medchron": "SELECT COUNT(*) FROM medchron_jobs",
    }
    cases = [
        (DraftingLedger, "drafting", test_drafting_ledger._env(), {}),
        (DemandLedger, "demand", test_demand_ledger._env(), {}),
        (MedchronLedger, "medchron", {**test_medchron_verbs.envelope(), "request_ref": EMAIL}, {"remaining": 9}),
    ]
    for n, (cls, table, env, kw) in enumerate(cases):
        db, queue = str(tmp_path / f"{n}.db"), tmp_path / f"q{n}"
        lane = cls(db, queue)
        token = job_intake._HANDING.set(True)
        try:
            with pytest.raises(job_intake.Handed):
                lane.submit(env, **kw)
        finally:
            job_intake._HANDING.reset(token)
        conn = sqlite3.connect(db)
        try:
            assert conn.execute(counts[table]).fetchone()[0] == 0, table
        finally:
            conn.close()
        assert not queue.exists() or not list(queue.glob("*.json")), table


def test_a_follow_up_on_a_held_request_opens_no_second_row(ledger, proofs) -> None:
    """A firm follow-up email in a request the workspace already holds, with no seat job for the lane to
    collide with: the lane's underway answer and no second row, so the job is done, filed and answered once.
    FALSIFIER: drop the open-request lookup from smd_owed.record and the follow-up opens a second row (a second
    filing, a second reply)."""
    db, _append, _pages = ledger
    proofs(handover.REQUEST)
    lane_calls: list = []
    first = _submit(lane_calls, _broker(db), "drafting_job_submit", GATEWAY, _envelope())
    assert first["handed_to_workspace"] is True
    follow = _submit(lane_calls, _broker(db), "drafting_job_submit", GATEWAY,
                     _envelope(request_ref="<CAfollowup2@mail.firm.example>"))  # fmt: skip
    assert follow == {"ok": True, "accepted": False, "code": "underway", "underway": True,
                      "reason": "drafting on this matter is already underway"}  # fmt: skip
    assert len(_rows(db)) == 1
    # Another class, another lane, another matter, or no matter number: a separate request, its own row.
    others = [
        ("drafting_job_submit", {"document_class": "mediation_brief"}),
        ("demand_job_submit", {}),
        ("drafting_job_submit", {"matter": {"number": "8888-INV"}}),
        ("drafting_job_submit", {"matter": {"number": ""}}),
        ("drafting_job_submit", {"matter": {"number": ""}}),
    ]
    for n, (action, extra) in enumerate(others):
        got = _submit(
            lane_calls, _broker(db), action, GATEWAY, _envelope(request_ref=f"<CAother{n}@mail.firm.example>", **extra)
        )
        assert got["handed_to_workspace"] is True, (action, extra)
    assert len(_rows(db)) == 1 + len(others)
    # Once the held row is closed, the next request on that matter opens its own.
    conn = sqlite3.connect(db)
    with conn:
        conn.execute("UPDATE smd_owed SET closed_at='2026-12-15T00:00:00Z' WHERE request_ref=?", (EMAIL,))
    conn.close()
    again = _submit(lane_calls, _broker(db), "drafting_job_submit", GATEWAY,
                    _envelope(request_ref="<CAafter3@mail.firm.example>"))  # fmt: skip
    assert again["handed_to_workspace"] is True
    assert lane_calls == []


def _held_follow_ups(db: str) -> list[dict]:
    """The held row's follow-ups as the workspace reads the row back (``handover_row``)."""
    from workspace_broker import handover_return

    (row,) = [r for r in _rows(db) if r["request_ref"] == EMAIL]
    return handover_return.read_row(db, row["id"])["envelope"].get("follow_ups", [])


def test_a_follow_up_in_the_requests_own_thread_reaches_the_held_row(ledger, proofs) -> None:
    """FALSIFIER: drop the ``follow_up`` append from smd_owed.record (or its argument from job_intake.hand) and
    the follow-up's words go nowhere: the held row's read carries no ``follow_ups``."""
    db, _append, _pages = ledger
    proofs(handover.REQUEST)
    calls: list = []
    _submit(calls, _broker(db), "drafting_job_submit", GATEWAY, _envelope(request_text="Draft the memo."))
    follow = _envelope(request_ref="<CAsame2@mail.firm.example>", requested_by="atty@firm.example",
                       request_text="Also add the invented section.")  # fmt: skip
    assert _submit(calls, _broker(db), "drafting_job_submit", GATEWAY, follow)["code"] == "underway"
    (got,) = _held_follow_ups(db)
    assert got["message_id"] == "<CAsame2@mail.firm.example>" and got["sender"] == "atty@firm.example"
    assert got["text"] == "Also add the invented section." and got["at"]
    assert len(_rows(db)) == 1 and calls == []


def test_a_follow_up_from_another_thread_reaches_the_held_row_too(ledger, proofs) -> None:
    """The held row is found by its lane, matter and class, never by thread: a follow-up sent as a new email
    (another conversation) is appended all the same, after one in the thread, oldest first."""
    db, _append, _pages = ledger
    proofs(handover.REQUEST)
    calls: list = []
    _submit(calls, _broker(db), "drafting_job_submit", GATEWAY, _envelope())
    conn = sqlite3.connect(db)
    with conn:  # the held row's own thread, as handover_mail.fill records it
        conn.execute("UPDATE smd_owed SET conversation_id='conv-invented-1' WHERE request_ref=?", (EMAIL,))
    conn.close()
    for ref, words in (("<CAinthread@mail.firm.example>", "one"), ("<CAnewthread@mail.firm.example>", "two")):
        assert _submit(calls, _broker(db), "drafting_job_submit", GATEWAY,
                       _envelope(request_ref=ref, request_text=words))["code"] == "underway"  # fmt: skip
    assert [f["text"] for f in _held_follow_ups(db)] == ["one", "two"]


def test_a_repeated_follow_up_message_id_appends_nothing(ledger, proofs) -> None:
    """A redelivered follow-up (the same message id) is one follow-up, and the request's own id is none."""
    db, _append, _pages = ledger
    proofs(handover.REQUEST)
    calls: list = []
    _submit(calls, _broker(db), "drafting_job_submit", GATEWAY, _envelope())
    again = _envelope(request_ref="<CArepeat@mail.firm.example>", request_text="Add the invented exhibit.")
    for _ in range(3):
        assert _submit(calls, _broker(db), "drafting_job_submit", GATEWAY, again)["code"] == "underway"
    assert [f["message_id"] for f in _held_follow_ups(db)] == ["<CArepeat@mail.firm.example>"]
    # The request itself redelivered is still the held row's own, never a follow-up of it.
    assert _submit(calls, _broker(db), "drafting_job_submit", GATEWAY, _envelope())["handed_to_workspace"] is True
    assert len(_held_follow_ups(db)) == 1
