"""The litigation task on the firm's workspace, the seat's side (tasks/litigation/workspace_task.py): the take of a
task waiting under its kind-hold note, its release, the read-only inputs (the task file the seat's route would
write, the firm's settings, the allowance, the kind's state on request), the allowance's hold, and the delivery,
which hands the workspace's verdict to the kind's own report and records only the workspace's own take.

Driven against the REAL broker (the litigation verbs and ledger, its release edge and audit rows). Every name,
id and address here is invented."""

from __future__ import annotations

import base64
import json
import sqlite3
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[3]))

from workspace_broker import handed
from workspace_broker.audit_ledger import LedgerWriter
from workspace_broker.litigation_ledger import LitigationLedger
from workspace_broker.litigation_verbs import LitigationVerbs
from workspace_broker.server import Broker
from workspace_broker.tests import test_litigation_verbs as lv

from litigation_testkit import make_inputs
from tasks import workspace_take
from tasks.hand_delivery import Refused
from tasks.work_kind_proof import HOLD_PREFIX
from tasks.litigation import workspace_task as wj
from tasks.litigation_work_kind import LitigationBroker, LitigationWorkKind

KEY = "litigation-status"


class _Client:
    """The runner's broker client, over the real broker in-process (uid 0)."""

    def __init__(self, broker: Broker) -> None:
        self.broker = broker

    def _request(self, req: dict) -> dict:
        if req["action"].startswith("delivery_"):  # the daemon's proven-delivery verbs (proof/watch.py)
            return {"ok": True, "replies": []}
        out = self.broker.handle(req, peer_pid=1, peer_uid=0)
        if not out.get("ok", True):
            raise AssertionError(out)
        return out


@pytest.fixture
def seat(tmp_path):
    db = str(tmp_path / "audit.db")
    writer = LedgerWriter(db)
    yaml_path = tmp_path / "customer.yaml"
    yaml_path.write_text(lv._yaml())
    firm = tmp_path / "litigation-broker-firm.yaml"
    firm.write_text(lv.FIRM.format(budget=750))
    run_dir = tmp_path / "run"
    queue = run_dir / "litigation-queue"
    queue.mkdir(parents=True)
    broker = Broker.__new__(Broker)
    broker.gateway_pid, broker.agent_uid, broker.ledger = lv.GATEWAY_PID, lv.AGENT_UID, writer
    broker.litigation = LitigationVerbs(
        LitigationLedger(db, queue),
        customer_yaml=str(yaml_path),
        audit_append=writer.append,
        firm_config_path=str(firm),
        now=lambda: lv.FIXED_NOW,
    )
    state = tmp_path / "state"
    (state / "m").mkdir(parents=True)
    (state / "m" / "prior.json").write_text('{"number": "EX-1"}')
    tc = tmp_path / "textcache"
    (tc / "pages" / "ab").mkdir(parents=True)
    (tc / "pages" / "ab" / "1.json").write_text('{"text": "invented page"}')
    work_kind = LitigationWorkKind(
        run_dir=run_dir,
        broker=LitigationBroker(_Client(broker)),
        runner_cmd=[sys.executable, "-c", "raise SystemExit(9)"],
        customer_slug="example",
        sticky_db=str(tmp_path / "sticky.db"),
        cgroup_root=tmp_path / "cg",
        child_uid=None,
        clock=lambda: 1_000_000.0,
        queue_dir=queue,
        inputs_dir=str(make_inputs(tmp_path / "inputs")),
        state_dir=str(state),
        textcache_dir=str(tc),
    )
    return broker, work_kind, db


def _record(broker, jid: str, state: str, fields: dict) -> None:
    broker.handle(
        {"action": "litigation_task_record", "task_id": jid, "state": state, "fields": fields}, peer_pid=1, peer_uid=0
    )


def _waiting(seat, n: int = 1) -> str:
    """A list submitted as the gateway submits one and noted by the kind gate (its route closed); ``n`` makes
    each request its own email."""
    broker, _work_kind, _db = seat
    out = lv.submit(broker, message_ref=f"<req-{n}@mail.firm.example>")
    assert out.get("ok") is not False and out.get("task_id"), out
    jid = out["task_id"]
    _record(broker, jid, "queued", {"reason": f"{HOLD_PREFIX}{KEY}"})
    return jid


def _types(db: str) -> list[str]:
    conn = sqlite3.connect(db)
    try:
        return [r[0] for r in conn.execute("SELECT action_type FROM audit_log ORDER BY rowid")]
    finally:
        conn.close()


def _verdict(tmp_path: Path, **v) -> str:
    p = tmp_path / "verdict-in.json"
    p.write_text(json.dumps(v))
    return str(p)


def test_a_waiting_list_is_taken_noted_released_and_taken_again(seat) -> None:
    broker, work_kind, db = seat
    jid = _waiting(seat)
    workspace_take.take(work_kind, jid, by="workrunner", b=wj.BINDING)
    row = broker.litigation._db.read(jid)
    assert row["state"] == "running" and row["reason"] == f"workrunner: taken by the firm's workspace ({KEY})"
    assert (work_kind.queue / f"{jid}.json").is_file()  # the envelope still read where the waiting task's was
    wj.progress(work_kind, jid, by="workrunner", marker="running_2")
    workspace_take.release(work_kind, jid, by="workrunner", b=wj.BINDING)
    assert broker.litigation._db.read(jid)["state"] == "queued"
    assert _types(db)[1:] == [
        "LITIGATION_TASK_KIND_HELD", "LITIGATION_TASK_RUNNING", "LITIGATION_TASK_PROGRESS", "LITIGATION_TASK_RELEASED"
    ]  # fmt: skip
    workspace_take.take(work_kind, jid, by="workrunner", b=wj.BINDING)
    assert broker.litigation._db.read(jid)["state"] == "running"


def test_the_inputs_are_the_seats_own_task_file_the_firms_settings_and_the_state_only_when_asked(seat) -> None:
    _broker, work_kind, _db = seat
    jid = _waiting(seat)
    with pytest.raises(Refused):
        wj.inputs(work_kind, jid, by="workrunner")  # read only for the workspace's own take
    workspace_take.take(work_kind, jid, by="workrunner", b=wj.BINDING)
    got = wj.inputs(work_kind, jid, by="workrunner")
    assert got["job"] == work_kind.task_doc(jid)  # one stamp for both routes
    assert got["job"]["slug"] == "example" and got["job"]["kind"] == "litigation"
    assert "litigation-firm.yaml" in got["firm"] and got["allowance"] is None and "state" not in got
    with_state = wj.inputs(work_kind, jid, by="workrunner", with_state=True)
    assert base64.b64decode(with_state["state"]["m/prior.json"]) == b'{"number": "EX-1"}'


def test_the_delivery_hands_the_verdict_to_the_work_kinds_own_report_once(seat, tmp_path) -> None:
    broker, work_kind, db = seat
    jid = _waiting(seat)
    workspace_take.take(work_kind, jid, by="workrunner", b=wj.BINDING)
    files = [{"role": "workbook", "name": "Litigation status (Operator 0000AA).xlsx", "size": 2048, "sha256": "a" * 64}]
    v = _verdict(tmp_path, verdict="delivered", stage="report", cents=321, matters_total=3, matters_reread=1,
                 flags_new=0, folder_id="folder-9", files=files,
                 proof={"readback": "confirmed", "files": [{"name": files[0]["name"], "file_id": "f1", "size": 2048,
                        "sha256": "a" * 64}], "review": "passed", "review_cents": 0})  # fmt: skip
    out = wj.deliver(work_kind, jid, v, by="workrunner")
    assert out["state"] == "delivered"
    row = broker.litigation._db.read(jid)
    assert row["state"] == "delivered" and row["cents"] == 321 and row["folder_id"] == "folder-9"
    assert not row["reason"]  # the take's reason does not stay on a delivered row
    st = work_kind._daemon_state(jid)
    assert st["state"] == "delivered" and st["wake"]["pending"] is True  # the DELIVER wake replies to the firm
    assert "Outcome: delivered." in st["wake"]["task"]
    assert _types(db)[-1] == "LITIGATION_TASK_DELIVERED"
    with pytest.raises(wj.Already):
        wj.deliver(work_kind, jid, v, by="workrunner")


def test_a_held_verdict_is_recorded_held_with_its_stage_as_the_seats_route_held_it(seat, tmp_path) -> None:
    broker, work_kind, _db = seat
    jid = _waiting(seat)
    workspace_take.take(work_kind, jid, by="workrunner", b=wj.BINDING)
    v = _verdict(tmp_path, verdict="held", stage="gates", cents=90, reason="gates_held: an invented rule")
    assert wj.deliver(work_kind, jid, v, by="workrunner")["state"] == "held"
    row = broker.litigation._db.read(jid)
    assert row["state"] == "held" and row["stage"] == "gates"
    assert "Reason: stopped at gates." in work_kind._daemon_state(jid)["wake"]["task"]


def test_a_list_the_old_route_runs_is_never_taken_read_or_delivered_by_the_workspace(seat, tmp_path) -> None:
    broker, work_kind, _db = seat
    jid = _waiting(seat)
    jd = work_kind.task_dir(jid)
    jd.mkdir(parents=True)
    (work_kind.queue / f"{jid}.json").replace(jd / "envelope.json")  # the old kind's claim
    _record(broker, jid, "running", {})
    (jd / "daemon.json").write_text(json.dumps({"claimed": True, "state": "running", "attempts": 1}))
    with pytest.raises(Refused):
        workspace_take.take(work_kind, jid, by="workrunner", b=wj.BINDING)
    with pytest.raises(Refused):
        wj.inputs(work_kind, jid, by="workrunner")
    with pytest.raises(Refused):
        wj.deliver(work_kind, jid, _verdict(tmp_path, verdict="delivered"), by="workrunner")
    assert broker.litigation._db.read(jid)["state"] == "running"


def test_a_verdict_with_no_ending_is_refused(seat, tmp_path) -> None:
    _broker, work_kind, _db = seat
    jid = _waiting(seat)
    workspace_take.take(work_kind, jid, by="workrunner", b=wj.BINDING)
    with pytest.raises(Refused):
        wj.deliver(work_kind, jid, _verdict(tmp_path, verdict="maybe"), by="workrunner")


def _held_by(how: str, work_kind, jid: str, tmp_path: Path, monkeypatch) -> None:
    """The two ways a list the workspace took ends held: its allowance, or a held verdict (its gates)."""
    if how == "allowance":
        monkeypatch.setattr(
            type(work_kind), "_allowance_reason", lambda self, j: "list_allowance: 2 of the 2 status lists"
        )
        assert wj.allowance(work_kind, jid, by="workrunner")["held"] == "held"
    else:
        v = _verdict(tmp_path, verdict="held", stage="gates", cents=90, reason="gates_held: an invented rule")
        assert wj.deliver(work_kind, jid, v, by="workrunner")["state"] == "held"


@pytest.mark.parametrize("how", ["allowance", "gates"])
def test_a_list_held_after_the_take_leaves_no_queue_copy_and_the_seat_never_runs_it(
    seat, tmp_path, monkeypatch, how
) -> None:
    """2026-12-13: the take's queue copy outlived a hold; the seat's own route then claimed the held list
    (every kind proven here, the conftest default), so a proven kind would run and file it a second time."""
    broker, work_kind, _db = seat
    jid = _waiting(seat)
    workspace_take.take(work_kind, jid, by="workrunner", b=wj.BINDING)
    _held_by(how, work_kind, jid, tmp_path, monkeypatch)
    reason = broker.litigation._db.read(jid)["reason"]
    assert not (work_kind.queue / f"{jid}.json").exists()
    assert work_kind.claim_next() is None
    st = work_kind._daemon_state(jid)
    assert st["state"] == "held" and not st.get("claimed")
    assert broker.litigation._db.read(jid)["reason"] == reason  # the held reason stands
    with pytest.raises(Refused):
        workspace_take.take(work_kind, jid, by="workrunner", b=wj.BINDING)  # nor is it offered to the workspace again


def test_a_held_list_whose_queue_copy_survived_is_set_aside_by_the_claim(seat, tmp_path, monkeypatch) -> None:
    """The claim's own rule, whatever left the copy (a Machine stopped between the hold and its set-aside)."""
    broker, work_kind, _db = seat
    jid = _waiting(seat)
    workspace_take.take(work_kind, jid, by="workrunner", b=wj.BINDING)
    copy = (work_kind.queue / f"{jid}.json").read_bytes()
    _held_by("gates", work_kind, jid, tmp_path, monkeypatch)
    (work_kind.queue / f"{jid}.json").write_bytes(copy)
    reason = broker.litigation._db.read(jid)["reason"]
    assert work_kind.claim_next() is None
    assert not (work_kind.queue / f"{jid}.json").exists()
    assert work_kind._daemon_state(jid)["state"] == "held"
    assert broker.litigation._db.read(jid)["reason"] == reason


def _handed(seat, monkeypatch, n: int = 1) -> tuple[str, dict]:
    """A list request handed to the workspace: the id its handed row keeps the list under, and the envelope."""
    broker, _work_kind, db = seat
    broker.audit_db_path = db
    with monkeypatch.context() as m:
        m.setattr(handed, "switched_on", lambda: frozenset({handed.REQUEST}))
        out = lv.submit(broker, message_ref=f"<handed-{n}@mail.firm.example>")
    assert out.get("handed_to_workspace") is True, out
    conn = sqlite3.connect(db)
    try:
        (kept,), *_ = conn.execute("SELECT envelope_json FROM smd_owed ORDER BY rowid DESC").fetchall()
    finally:
        conn.close()
    (block,) = json.loads(kept)["submitted"]
    return block["id"], block["envelope"]


def test_a_handed_requests_build_notes_its_cost_with_no_take_and_reads_its_inputs(seat, monkeypatch) -> None:
    broker, work_kind, db = seat
    owed, block = _handed(seat, monkeypatch)
    before = _types(db)
    with pytest.raises(Refused, match="there is no litigation task"):
        wj.inputs(work_kind, owed, by="workrunner", dry=True, envelope=block)  # no build begun yet
    with pytest.raises(Refused):
        wj.progress(work_kind, owed, by="someone", marker="build")
    wj.progress(work_kind, owed, by="workrunner", marker="build")
    got = wj.inputs(work_kind, owed, by="workrunner", dry=True, envelope=block)
    assert got["allowance"] is None and got["job"]["scope"] == block["scope"] and got["job"]["task_id"] == owed
    counts = {"matters_total": 12, "matters_reread": 3, "flags_new": 1}
    wj.progress(work_kind, owed, by="workrunner", marker="built", cents=700, counts=counts)
    wj.progress(work_kind, owed, by="workrunner", marker="built", cents=400)  # a stale total never lowers it
    row = broker.litigation._db.read(owed)
    assert (row["state"], row["cents"], row["matters_total"], row["handed"]) == ("running", 700, 12, 1)
    assert _types(db) == before  # no task audit row: the pickup and work-health never read it as a seat task
    assert lv.queued(work_kind.queue) == []


def test_counts_are_a_handed_requests_only(seat) -> None:
    _broker, work_kind, _db = seat
    jid = _waiting(seat)
    workspace_take.take(work_kind, jid, by="workrunner", b=wj.BINDING)
    with pytest.raises(Refused, match="handed request"):
        wj.progress(work_kind, jid, by="workrunner", marker="built", counts={"matters_total": 1})
    with pytest.raises(ValueError):
        wj._counts("[1]")


@pytest.mark.parametrize("lifted", [False, True])
def test_a_handed_list_past_the_allowance_stops_unless_its_envelope_lifts_limits(seat, monkeypatch, lifted) -> None:
    """The lift is read from the envelope given, never from a task dir a handed list does not have."""
    _broker, work_kind, _db = seat
    owed, block = _handed(seat, monkeypatch)
    wj.progress(work_kind, owed, by="workrunner", marker="build")
    spent = {"authored": True, "readable": True, "used": 40, "allowance": 40, "cycle": "this cycle"}
    monkeypatch.setattr(work_kind.broker, "list_allowance", lambda _task: spent)
    env = {**block, **({"limits": "proceed"} if lifted else {})}
    why = wj.inputs(work_kind, owed, by="workrunner", dry=True, envelope=env)["allowance"]
    assert why is None if lifted else str(why).startswith("list_allowance: 40 of the 40")
