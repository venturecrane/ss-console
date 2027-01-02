"""`tasks.demand.deliver_by_smd`: a demand SMD finished and filed by hand becomes the
demand task's delivery, its files read back from the matter by id (2026-12-09).

Driven against the REAL broker: the demand verbs and ledger, and the real
``delivery_proof_record`` verb writing the ``DELIVERY_PROVEN`` row. Smokeball is a
fake listing that serves invented bytes. Every name, id and address here is
invented.
"""

from __future__ import annotations

import hashlib
import json
import os
import sqlite3
import sys
from datetime import datetime, timezone
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[3]))

from workspace_broker.audit_ledger import LedgerWriter
from workspace_broker.demand_ledger import DemandLedger
from workspace_broker.demand_verbs import DemandVerbs
from workspace_broker.server import Broker

from tasks import daemon as daemon_mod, demand_work_kind
from document_deliverables.seat.wire.broker_client import BrokerError
from tasks.demand import deliver_by_smd as dbs
from tasks.demand_work_kind import DemandBroker, DemandWorkKind
from tasks.proof import readback

GATEWAY_PID = 4242
AGENT_UID = 10000
MATTER = "b041dd06-30a4-4c1f-912b-27724bd77a64"
ADMIN = "admin@firm.example"
REF = "<demand-one@mail.firm.example>"
FOLDER = "folder-0202"
YAML = """
scope:
  admins:
    - admin@firm.example
personas:
  - slug: operator
    skills:
      - name: demand-letter-drafter
        enabled: true
        settings:
          demand_allowance_per_cycle: 25
"""
DEMAND_BYTES = b"an invented demand letter"
AUDIT_BYTES = b"an invented missing-records list"
FILES = {
    "file-demand": {"name": "Demand.Example", "ext": ".docx", "data": DEMAND_BYTES},
    "file-audit": {"name": "Gap Audit - 900201", "ext": ".docx", "data": AUDIT_BYTES},
}
FILED = ["file-demand", "file-audit:gap_audit"]
NOW = datetime(2026, 3, 5, 0, 0, tzinfo=timezone.utc)
TODAY = "2026-03-04T23:10:00Z"  # 4:10 PM Phoenix, the same day as NOW


class _MatterSeat:
    """The seat's Smokeball client, read only: a listing, a mint and a fetch."""

    def __init__(self, files: dict = FILES, folder: str = FOLDER, when: str = TODAY) -> None:
        self.files, self.folder, self.when = files, folder, when

    def list_files(self, matter_id: str) -> list[dict]:
        assert matter_id == MATTER
        return [
            {
                "id": fid,
                "name": f["name"],
                "ext": f["ext"],
                "size": len(f["data"]),
                "folderId": f.get("folder", self.folder),
                "modified": self.when,
                "deleted": False,
            }
            for fid, f in self.files.items()
        ]

    def mint(self, matter_id: str, file_ids: list[str]) -> list[dict]:
        return [{"id": fid, "url": f"https://fake.invalid/{fid}"} for fid in file_ids]

    def fetch(self, url: str, dest: Path, expected_size: int | None) -> int:
        data = self.files[url.rsplit("/", 1)[1]]["data"]
        dest.write_bytes(data)
        return len(data)


class _Client:
    """The runner's broker client, over the real broker in-process (uid 0)."""

    def __init__(self, broker: Broker) -> None:
        self.broker = broker
        self.replies: list[dict] = []
        self.fail_once: set[str] = set()

    def _request(self, req: dict) -> dict:
        if req["action"] in self.fail_once:
            self.fail_once.discard(req["action"])
            raise BrokerError("broker socket: timed out")
        if req["action"] == "delivery_reply_status":
            return {"ok": True, "replies": list(self.replies)}
        try:
            resp = self.broker.handle(dict(req), peer_pid=1, peer_uid=0)
        except Exception as exc:  # the socket turns every exception into a refusal
            raise BrokerError(str(exc)) from exc
        if resp.get("ok") is not True:
            raise BrokerError(f"broker refused: {resp}")
        return resp


def _envelope() -> dict:
    return {
        "matter": {"id": MATTER, "number": "900201"},
        "file_to": None,
        "requested_by": ADMIN,
        "request_ref": REF,
        "request_text": "Gap audit and draft demand, please.",
        "deliverables": ["gap_audit", "demand"],
    }


@pytest.fixture(autouse=True)
def _seat_zone(monkeypatch, tmp_path):
    monkeypatch.setenv("HERMES_TIMEZONE", "America/Phoenix")
    monkeypatch.setenv("SMD_REQUEST_INDEX_DB_PATH", str(tmp_path / "no-requests.db"))
    monkeypatch.setattr(readback, "READBACK_PAUSE_SECONDS", 0)


@pytest.fixture
def seat(tmp_path):
    db = str(tmp_path / "audit.db")
    writer = LedgerWriter(db)
    yaml_path = tmp_path / "customer.yaml"
    yaml_path.write_text(YAML)
    queue = tmp_path / "broker-demand-queue"
    broker = Broker.__new__(Broker)
    broker.gateway_pid, broker.agent_uid, broker.ledger = GATEWAY_PID, AGENT_UID, writer
    broker.demand = DemandVerbs(DemandLedger(db, queue), customer_yaml=str(yaml_path), audit_append=writer.append)
    client = _Client(broker)
    run_dir = tmp_path / "run"
    (run_dir / "demand-queue").mkdir(parents=True)
    work_kind = DemandWorkKind(
        run_dir=run_dir,
        broker=DemandBroker(client),
        runner_cmd=[os.environ.get("PYTHON", "python3"), "-c", "raise SystemExit(9)"],
        customer_slug="example",
        sticky_db=str(tmp_path / "sticky.db"),
        cgroup_root=tmp_path / "cg",
        child_uid=None,
        clock=lambda: 1_000_000.0,
        queue_dir=run_dir / "demand-queue",
        inputs_dir=str(tmp_path / "no-inputs"),
    )
    return broker, client, work_kind, db, queue


def _ended(seat, how: str = "stopped") -> str:
    """A demand task submitted as the gateway submits one, claimed, and ended
    ``how``: failed, stopped by SMD (``tasks.stop``), or held."""
    broker, _client, work_kind, _db, queue = seat
    out = broker.handle(
        {"action": "demand_task_submit", "envelope": _envelope()}, peer_pid=GATEWAY_PID, peer_uid=AGENT_UID
    )
    assert out["accepted"], out
    jid = out["task_id"]
    jd = work_kind.task_dir(jid)
    jd.mkdir(parents=True)
    (queue / f"{jid}.json").replace(jd / "envelope.json")

    def record(state, fields):
        broker.handle(
            {"action": "demand_task_record", "task_id": jid, "state": state, "fields": fields}, peer_pid=1, peer_uid=0
        )

    record("running", {})
    if how == "held":
        record("held", {"cents": 120, "reason": "review_held: two findings"})
        st = {"claimed": True, "state": "held", "attempts": 1, "finished_at": 9.0}
    else:
        reason = "stopped_by_smd: by staff: finished by hand" if how == "stopped" else "stage_unfinished: compose"
        record("failed", {"cents": 120, "reason": reason})
        st = {"claimed": True, "state": "stopped_by_smd" if how == "stopped" else "failed", "attempts": 1}
    (jd / "daemon.json").write_text(json.dumps(st))
    return jid


def _row(broker, jid) -> dict:
    return broker.demand.ledger.read(jid)


def _audits(db: str, kind: str) -> int:
    conn = sqlite3.connect(db)
    try:
        return conn.execute("SELECT COUNT(*) FROM audit_log WHERE action_type=?", (kind,)).fetchone()[0]
    finally:
        conn.close()


def _proven(db: str) -> list[dict]:
    conn = sqlite3.connect(db)
    try:
        rows = conn.execute("SELECT metadata FROM audit_log WHERE action_type='DELIVERY_PROVEN'").fetchall()
    finally:
        conn.close()
    return [json.loads(r[0]) for r in rows]


def _plan(work_kind, jid, matter=None, **kw):
    ms = matter or _MatterSeat()
    return dbs.plan(work_kind, jid, dbs.parse_filed(FILED), by="pat", seat_factory=lambda: ms, now=NOW, **kw)


def _cli(monkeypatch, work_kind, ms=None):
    ms = ms or _MatterSeat()
    monkeypatch.setattr(daemon_mod, "build", lambda: None)
    monkeypatch.setattr(demand_work_kind, "build_work_kind", lambda _d: work_kind)
    monkeypatch.setattr(dbs.hand_delivery, "daemon_env", lambda _names: {})
    monkeypatch.setattr(dbs.hand_notify, "_seat_client", lambda: ms)


def _args(jid, *more):
    return [jid, "--filed", FILED[0], "--filed", FILED[1], "--by", "pat", *more]


def _dry(monkeypatch, capsys, work_kind, jid) -> dict:
    assert dbs.main(_args(jid, "--dry-run")) == 0
    out = capsys.readouterr().out
    return json.loads(out[: out.rindex("}") + 1])


# -- the five the build is judged by ------------------------------------------------


def test_a_dry_run_writes_nothing(seat, monkeypatch, capsys):
    broker, client, work_kind, db, _q = seat
    jid = _ended(seat)
    _cli(monkeypatch, work_kind)
    before = (_row(broker, jid), _audits(db, "DELIVERY_PROVEN"), work_kind._daemon_state(jid))
    p = _dry(monkeypatch, capsys, work_kind, jid)
    assert p["dry_run"] is True and p["records"][-1][0] == "delivered"
    assert (_row(broker, jid), _audits(db, "DELIVERY_PROVEN"), work_kind._daemon_state(jid)) == before
    assert _row(broker, jid)["state"] == "failed"


def test_the_confirm_records_the_filed_ids_read_back_from_the_matter(seat, monkeypatch, capsys):
    broker, client, work_kind, db, _q = seat
    jid = _ended(seat)
    _cli(monkeypatch, work_kind)
    p = _dry(monkeypatch, capsys, work_kind, jid)
    assert dbs.main(_args(jid)) == 2  # a live run with no digest is refused
    assert dbs.main(_args(jid, "--confirm", "0" * 16)) == 2  # and with the wrong one
    assert _row(broker, jid)["state"] == "failed"
    assert dbs.main(_args(jid, "--confirm", p["digest"])) == 0
    row = _row(broker, jid)
    assert row["state"] == "delivered" and row["folder_id"] == FOLDER and row["reason"] is None
    stored = json.loads(row["delivery_json"])
    assert [(f["name"], f["size"], f["role"]) for f in stored["files"]] == [
        ("Demand.Example.docx", len(DEMAND_BYTES), "demand"),
        ("Gap Audit - 900201.docx", len(AUDIT_BYTES), "gap_audit"),
    ]
    assert stored["delivered_by"] == "smd" and stored["by"] == "smd:pat"
    (proof,) = _proven(db)
    assert proof["work_kind"] == "demand" and proof["task_id"] == jid
    assert [(f["file_id"], f["sha256"]) for f in proof["files"]] == [
        ("file-demand", hashlib.sha256(DEMAND_BYTES).hexdigest()),
        ("file-audit", hashlib.sha256(AUDIT_BYTES).hexdigest()),
    ]
    st = work_kind._daemon_state(jid)
    assert st["state"] == "delivered" and st["delivered_by"] == "smd"


def test_without_notify_nothing_is_sent(seat):
    broker, client, work_kind, _db, _q = seat
    jid = _ended(seat)
    p = _plan(work_kind, jid)
    assert p["email"].startswith("no email will be sent")
    dbs.hand_delivery.apply(work_kind, p)
    st = work_kind._daemon_state(jid)
    assert st["wake"]["pending"] is False and work_kind._wakes_pending() == []
    assert "Delivered by: SMD, by hand." in st["wake"]["task"]


def test_a_file_id_not_on_the_matter_is_refused(seat):
    broker, client, work_kind, db, _q = seat
    jid = _ended(seat)
    with pytest.raises(dbs.Refused, match="file file-elsewhere is not on matter"):
        dbs.plan(work_kind, jid, dbs.parse_filed(["file-demand", "file-elsewhere"]), by="pat", seat_factory=_MatterSeat)
    assert _row(broker, jid)["state"] == "failed" and _audits(db, "DELIVERY_PROVEN") == 0


def test_a_second_record_is_refused(seat):
    broker, client, work_kind, db, _q = seat
    jid = _ended(seat)
    dbs.hand_delivery.apply(work_kind, _plan(work_kind, jid))
    with pytest.raises(dbs.Refused, match="delivered"):
        _plan(work_kind, jid)
    assert _audits(db, "DELIVERY_PROVEN") == 1 and _audits(db, "DEMAND_TASK_DELIVERED") == 1


# -- the rest of drafting's checks, on the demand kind of work --------------------------------


def test_with_notify_the_bound_reply_is_armed_once(seat):
    broker, client, work_kind, _db, _q = seat
    jid = _ended(seat)
    p = _plan(work_kind, jid, notify=True)
    assert p["email"].startswith("the Operator WILL email the requester")
    dbs.hand_delivery.apply(work_kind, p)
    assert work_kind._wakes_pending() == [jid]
    task = work_kind._daemon_state(jid)["wake"]["task"]
    assert task.startswith(f"Run the demand-letter-drafter skill's DELIVER mode for demand task {jid}.")
    assert "Outcome: delivered." in task and f"Folder id: {FOLDER}." in task
    assert "Files: demand (25 bytes); gap_audit (32 bytes)." in task
    assert "Demand.Example" not in task  # never a file name on the unfenced wake


def test_notify_refuses_a_file_filed_on_another_day(seat):
    broker, client, work_kind, _db, _q = seat
    jid = _ended(seat)
    with pytest.raises(dbs.Refused, match="not today"):
        _plan(work_kind, jid, _MatterSeat(when="2026-03-01T18:00:00Z"), notify=True)
    assert _row(broker, jid)["state"] == "failed"


def test_a_held_task_is_refused_until_withdrawn(seat):
    broker, client, work_kind, _db, _q = seat
    jid = _ended(seat, "held")
    with pytest.raises(dbs.Refused, match="is held. Withdraw it first"):
        _plan(work_kind, jid)
    assert _row(broker, jid)["state"] == "held"


def test_files_in_two_folders_are_refused(seat):
    broker, client, work_kind, _db, _q = seat
    jid = _ended(seat)
    files = {**FILES, "file-audit": {**FILES["file-audit"], "folder": "folder-other"}}
    with pytest.raises(dbs.Refused, match="not in one folder"):
        _plan(work_kind, jid, _MatterSeat(files=files))


def test_a_write_cut_short_is_finished_by_a_re_run(seat):
    broker, client, work_kind, _db, _q = seat
    jid = _ended(seat)
    client.fail_once.add("demand_task_record")
    with pytest.raises(BrokerError):
        dbs.hand_delivery.apply(work_kind, _plan(work_kind, jid))
    dbs.hand_delivery.apply(work_kind, _plan(work_kind, jid))
    assert _row(broker, jid)["state"] == "delivered" and work_kind._daemon_state(jid)["state"] == "delivered"


def test_another_live_demand_on_the_matter_is_refused(seat):
    broker, client, work_kind, db, _q = seat
    jid = _ended(seat)
    env = {**_envelope(), "request_ref": "<demand-two@mail.firm.example>"}
    again = broker.handle({"action": "demand_task_submit", "envelope": env}, peer_pid=GATEWAY_PID, peer_uid=AGENT_UID)
    assert again["accepted"], again
    with pytest.raises(dbs.Refused, match=f"task {again['task_id']} is live"):
        _plan(work_kind, jid)
    assert _audits(db, "DELIVERY_PROVEN") == 0


@pytest.mark.parametrize(
    "filed, match",
    [
        (["file-audit:gap_audit"], "role demand"),
        (["file-demand", "file-demand"], "twice"),
        (["file-demand:letter"], "role must be one of"),
    ],
)
def test_a_bad_filed_list_is_refused(filed, match):
    with pytest.raises(dbs.Refused, match=match):
        dbs.parse_filed(filed)
