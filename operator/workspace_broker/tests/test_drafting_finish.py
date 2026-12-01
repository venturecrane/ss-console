"""``drafting_job_finish_inputs`` and ``drafting_job_finish``: the finisher's two
verbs (drafting_finish.py). Root only; each checks the job, then asks the root
daemon by a marker and returns its answer. The daemon's half is tested in
``runners/jobs/tests/test_finisher_finish.py``; here a stand-in answers the
markers, as the seat's lane thread does, so the broker's own checks and its
wait are what is under test. Every name and value is invented."""

from __future__ import annotations

import json
import sqlite3
import threading
from pathlib import Path
from typing import Any

import pytest

from workspace_broker import drafting_finish, verbs
from workspace_broker.audit_ledger import LedgerWriter
from workspace_broker.drafting_ledger import DraftingLedger
from workspace_broker.drafting_verbs import DraftingVerbs
from workspace_broker.server import Broker

GATEWAY_PID = 4242
AGENT_UID = 10000
YAML = """
scope:
  admins:
    - admin@firm.example
personas:
  - slug: operator
    skills:
      - name: document-drafter
        enabled: true
        settings:
          drafting_allowance_per_cycle: 25
          enabled_classes: 'discovery_set'
"""
ROWS = [{"ask": 1, "region": "block:2", "old": "routine", "new": "brief"}]


@pytest.fixture
def seat(tmp_path: Path) -> tuple[Broker, str, Path]:
    db = str(tmp_path / "audit.db")
    writer = LedgerWriter(db)
    (tmp_path / "customer.yaml").write_text(YAML)
    queue = tmp_path / "drafting-queue"
    broker = Broker.__new__(Broker)
    broker.gateway_pid = GATEWAY_PID
    broker.agent_uid = AGENT_UID
    broker.ledger = writer
    broker.drafting = DraftingVerbs(
        DraftingLedger(db, queue), customer_yaml=str(tmp_path / "customer.yaml"), audit_append=writer.append
    )
    broker.drafting.finish_wait = broker.drafting.finish_inputs_wait = 5.0
    return broker, db, queue


@pytest.fixture
def daemon(seat: Any):
    """Answers each marker as the lane does: the gate's answer, by file."""
    _broker, _db, queue = seat
    seen: list[dict[str, Any]] = []
    stop = threading.Event()

    def loop() -> None:
        while not stop.is_set():
            for m in sorted(queue.glob(f"{drafting_finish.MARKER_PREFIX}*.json")) if queue.is_dir() else []:
                req = json.loads(m.read_text())
                m.unlink()
                seen.append(req)
                out = {"ok": True, "job_id": req["job_id"]} if req["op"] == "inputs" else {"ok": True, "accepted": True}
                name = f"{drafting_finish.ANSWER_PREFIX}{req['job_id']}-{req['key']}.json"
                (queue / name).write_text(json.dumps(out))
            stop.wait(0.02)

    t = threading.Thread(target=loop, daemon=True)
    t.start()
    yield seen
    stop.set()
    t.join(5)


def call(broker: Broker, action: str, *, pid: int = GATEWAY_PID, uid: int = 0, **req: Any) -> dict[str, Any]:
    return broker.handle({"action": action, **req}, peer_pid=pid, peer_uid=uid)


def _job(broker: Broker, end: str = "failed") -> str:
    answer = call(
        broker,
        "drafting_job_submit",
        uid=AGENT_UID,
        envelope={
            "matter": {"id": "b041dd06-30a4-4c1f-912b-27724bd77a64", "number": "900201"},
            "file_to": None,
            "requested_by": "admin@firm.example",
            "request_ref": "<asked-1@mail.firm.example>",
            "request_text": "Please draft the special interrogatories.",
            "document_class": "discovery_set",
        },
    )
    job_id = answer["job_id"]
    if end in ("failed", "delivered"):
        call(broker, "drafting_job_record", job_id=job_id, state="running", fields={})
    if end == "failed":
        call(broker, "drafting_job_record", job_id=job_id, state="failed", fields={"reason": "audit_unsettled: x"})
    if end == "held":
        call(broker, "drafting_job_record", job_id=job_id, state="held", fields={"reason": "gate_refused: x"})
    if end == "delivered":
        call(broker, "drafting_job_record", job_id=job_id, state="delivered", fields={"folder_id": "f"})
    return job_id


def test_the_finishers_verbs_are_root_only() -> None:
    gates = {v.name: v.auth for v in verbs.VERBS}
    assert (
        gates["drafting_job_finish"]
        == gates["drafting_job_finish_inputs"]
        == gates["drafting_job_finish_resume"]
        == gates["drafting_job_resume"]
    )


@pytest.mark.parametrize("action", ["drafting_job_finish_inputs", "drafting_job_finish", "drafting_job_finish_resume"])
def test_the_gateway_and_the_agent_are_refused(seat: Any, action: str) -> None:
    broker, _db, _queue = seat
    with pytest.raises(PermissionError):
        call(broker, action, uid=AGENT_UID, job_id="x", edits=ROWS)


@pytest.mark.parametrize("end", ["failed", "held"])
def test_inputs_and_finish_reach_the_daemon(seat: Any, daemon: list[dict[str, Any]], end: str) -> None:
    broker, _db, _queue = seat
    job_id = _job(broker, end)
    assert call(broker, "drafting_job_finish_inputs", job_id=job_id) == {"ok": True, "job_id": job_id}
    assert call(broker, "drafting_job_finish", job_id=job_id, edits=ROWS) == {"ok": True, "accepted": True}
    assert [r["op"] for r in daemon] == ["inputs", "finish"]
    assert daemon[1]["edits"] == ROWS and daemon[1]["key"] == drafting_finish.key_of(job_id, ROWS)


@pytest.mark.parametrize(
    "end,action,error",
    [
        ("submitted", "drafting_job_finish_inputs", "not_eligible"),
        ("submitted", "drafting_job_finish", "not_eligible"),
        ("delivered", "drafting_job_finish_inputs", "already_delivered"),
    ],
)
def test_the_wrong_state_is_refused_before_the_daemon(
    seat: Any, daemon: list[dict[str, Any]], end: str, action: str, error: str
) -> None:
    broker, _db, _queue = seat
    job_id = _job(broker, end)
    out = call(broker, action, job_id=job_id, edits=ROWS)
    assert out["ok"] is False and out["error"] == error and daemon == []


def test_a_delivered_jobs_finish_still_asks_the_daemon_for_its_kept_answer(seat: Any, daemon: list) -> None:
    broker, _db, _queue = seat
    job_id = _job(broker, "delivered")
    assert call(broker, "drafting_job_finish", job_id=job_id, edits=ROWS)["ok"] and len(daemon) == 1


@pytest.mark.parametrize("edits", [[], "rows", None])
def test_edits_must_be_rows(seat: Any, daemon: list, edits: Any) -> None:
    broker, _db, _queue = seat
    out = call(broker, "drafting_job_finish", job_id=_job(broker), edits=edits)
    assert out["error"] == "bad_request" and daemon == []


def test_an_unknown_job_is_refused(seat: Any) -> None:
    broker, _db, _queue = seat
    assert call(broker, "drafting_job_finish_inputs", job_id="01NOJOB")["error"] == "no_such_job"


def test_no_answer_in_time_is_pending_and_never_accepted(seat: Any) -> None:
    broker, _db, queue = seat
    broker.drafting.finish_wait = 0.2
    job_id = _job(broker)
    out = call(broker, "drafting_job_finish", job_id=job_id, edits=ROWS)
    assert out == {"ok": False, "error": "finish_pending", "message": out["message"]}
    # The marker stays for the daemon: its answer is kept and given on the next call.
    assert list(queue.glob(f"{drafting_finish.MARKER_PREFIX}{job_id}-*.json"))


def test_a_delivered_record_carries_finished_by_to_the_audit_row_only(seat: Any) -> None:
    broker, db, _queue = seat
    job_id = _job(broker)
    call(broker, "drafting_job_record", job_id=job_id, state="running", fields={})
    call(
        broker,
        "drafting_job_record",
        job_id=job_id,
        state="delivered",
        fields={"folder_id": "f", "finished_by": "operator"},
    )
    conn = sqlite3.connect(db)
    try:
        rows = conn.execute(
            "SELECT action_type, metadata FROM audit_log WHERE action_type LIKE '%DELIVERED'"
        ).fetchall()
    finally:
        conn.close()
    assert len(rows) == 1 and json.loads(rows[0][1])["finished_by"] == "operator"
    assert "finished_by" not in json.dumps(call(broker, "drafting_job_status", job_id=job_id))


ASKS = [{"i": 1, "quote": "Please change routine to brief."}]


def test_asks_ride_to_the_daemon_and_into_the_key(seat: Any, daemon: list[dict[str, Any]]) -> None:
    broker, _db, _queue = seat
    job_id = _job(broker)
    assert call(broker, "drafting_job_finish", job_id=job_id, edits=ROWS, asks=ASKS)["ok"]
    assert daemon[0]["asks"] == ASKS and daemon[0]["key"] == drafting_finish.key_of(job_id, ROWS, ASKS)
    assert drafting_finish.key_of(job_id, ROWS, ASKS) != drafting_finish.key_of(job_id, ROWS)


@pytest.mark.parametrize("asks", ["the asks", [{}] * (drafting_finish.MAX_ASKS + 1)])
def test_asks_must_be_a_short_list(seat: Any, daemon: list, asks: Any) -> None:
    broker, _db, _queue = seat
    out = call(broker, "drafting_job_finish", job_id=_job(broker), edits=ROWS, asks=asks)
    assert out["error"] == "bad_request" and daemon == []


@pytest.mark.parametrize("end", ["failed", "held"])
def test_finish_resume_asks_the_daemon_with_no_edits(seat: Any, daemon: list[dict[str, Any]], end: str) -> None:
    broker, _db, _queue = seat
    job_id = _job(broker, end)
    assert call(broker, "drafting_job_finish_resume", job_id=job_id)["ok"]
    assert daemon[0]["op"] == "resume" and "edits" not in daemon[0]


def test_finish_resume_reaches_a_running_job(seat: Any, daemon: list[dict[str, Any]]) -> None:
    """A crash mid-filing leaves the row at running: the root verb still reaches the daemon."""
    broker, _db, _queue = seat
    job_id = _job(broker)
    call(broker, "drafting_job_record", job_id=job_id, state="running", fields={})
    assert call(broker, "drafting_job_finish_resume", job_id=job_id)["ok"] and daemon[0]["op"] == "resume"


def test_the_lane_resume_refuses_a_partial_finisher_filing(seat: Any) -> None:
    """MUTATION: drop ``refuse_partial`` from ``drafting_job_resume`` and the lane files a second version."""
    broker, _db, queue = seat
    job_id = _job(broker)
    call(broker, "drafting_job_record", job_id=job_id, state="running", fields={})
    call(
        broker,
        "drafting_job_record",
        job_id=job_id,
        state="failed",
        fields={"reason": "finisher_partial: the notes did not read back"},
    )
    with pytest.raises(ValueError, match="drafting_job_finish_resume"):
        call(broker, "drafting_job_resume", job_id=job_id, reason="by hand")
    assert not list(queue.glob(f".resume-{job_id}*"))
