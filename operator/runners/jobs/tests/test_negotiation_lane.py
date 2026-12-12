"""The daemon's negotiation lane, since the seat's own negotiation run was removed (2026-12-12): the
firm's workspace runs every slot, and the lane only holds each queued slot for it and sends the wakes
the workspace's delivery leaves (``negotiation_lane.report``): one per new offer, each on its own notice
id; one for a failed job; none for a run with nothing new. It never claims a slot, runs a proof or takes
a resume, whatever the lane proof says. Every id and figure is invented."""

from __future__ import annotations

import json
from pathlib import Path


from jobs import lane_proof
from jobs.negotiation_lane import NegotiationBroker, NegotiationLane, report, wake_task
from jobs.skill_load import load_line

JOB = "01KTJ0BX0000000000000000NG"
N1 = "01KTJ0BX0000000000000000N1"
N2 = "01KTJ0BX0000000000000000N2"
NOTICE = {"matter_id": "m", "matter_number": "1", "status": "entered", "text": "x"}


class FakeClient:
    def __init__(self, notice_ids=()):
        self.rows: dict[str, dict] = {}
        self.records: list[tuple[str, str, dict]] = []
        self.notice_ids = list(notice_ids)

    def _request(self, req: dict) -> dict:
        a = req["action"]
        if a == "negotiation_job_status":
            if "job_id" not in req:
                return {"ok": True, "month_cents": 77}
            return {"ok": True, "job": self.rows.get(req["job_id"])}
        if a == "negotiation_job_record":
            self.records.append((req["job_id"], req["state"], req["fields"]))
            return {"ok": True, "notice_ids": self.notice_ids if req["state"] == "delivered" else []}
        if a.startswith("delivery_"):  # the daemon's proven-delivery verbs (proof/watch.py)
            return {"ok": True, "replies": []}
        raise AssertionError(f"the negotiation lane speaks only negotiation verbs, not {a}")


def _lane(tmp_path: Path, notice_ids=()):
    run_dir = tmp_path / "run"
    q = run_dir / "negotiation-queue"
    q.mkdir(parents=True)
    client = FakeClient(notice_ids)
    lane = NegotiationLane(
        run_dir=run_dir,
        broker=NegotiationBroker(client),
        runner_cmd=[],
        customer_slug="example",
        sticky_db=str(tmp_path / "sticky.db"),
        cgroup_root=tmp_path / "cg",
        child_uid=None,
        clock=lambda: 1_000_000.0,
        queue_dir=q,
        state_dir=str(tmp_path / "state"),
    )
    client.rows[JOB] = {"state": "queued"}
    (q / f"{JOB}.json").write_text(json.dumps({"kind": "negotiation", "trigger": "scheduled"}))
    return lane, client


def _delivered(notices: list) -> dict:
    return {"verdict": "delivered", "stage": "report", "cents": 40, "matters_total": 9, "matters_seeded": 0,
            "docs_read": 2, "docs_failed": 0, "notices": notices,
            "proof": {"readback": "confirmed", "rows": 1, "review": "code_only", "review_cents": 0}}  # fmt: skip


def test_each_new_offer_gets_its_own_wake_and_the_job_none(tmp_path):
    lane, client = _lane(tmp_path, [N1, N2])
    lane.job_dir(JOB).mkdir(parents=True)
    assert report(lane, JOB, _delivered([NOTICE] * 2)) == "delivered"
    assert [s for _j, s, _f in client.records] == ["delivered"]
    assert len(client.records[-1][2]["notices"]) == 2
    assert "wake" not in lane._daemon_state(JOB)
    for nid in (N1, N2):
        st = lane._daemon_state(nid)
        assert st["state"] == "delivered" and st["wake"]["pending"] is True
        assert st["wake"]["task"] == wake_task(nid, "notice")
    assert lane._wakes_pending() == [N1, N2] and lane._in_progress() == []


def test_the_same_delivery_recorded_again_writes_each_wake_once(tmp_path):
    lane, client = _lane(tmp_path, [N1])
    lane.job_dir(JOB).mkdir(parents=True)
    report(lane, JOB, _delivered([NOTICE]))
    lane._write_state(N1, wake={"pending": False, "attempts": 1, "task": "sent"})
    report(lane, JOB, _delivered([NOTICE]))
    assert lane._daemon_state(N1)["wake"]["pending"] is False  # never written again once sent


def test_the_wake_text_carries_no_matter_fact(tmp_path):
    task = wake_task(N1, "notice")
    assert task.splitlines() == [
        f"Run the negotiation-watch skill's DELIVER mode for negotiation job {N1}.",
        load_line("negotiation-watch"),
        "Kind: negotiation.",
        "Trigger: scheduled.",
        "Outcome: notice.",
    ]


def test_a_run_with_nothing_new_wakes_nobody(tmp_path):
    lane, _ = _lane(tmp_path)
    lane.job_dir(JOB).mkdir(parents=True)
    assert report(lane, JOB, _delivered([])) == "delivered"
    assert lane._wakes_pending() == []


def test_a_failed_job_wakes_once_on_its_own_id(tmp_path):
    lane, client = _lane(tmp_path)
    lane.job_dir(JOB).mkdir(parents=True)
    v = {"verdict": "failed", "stage": "read", "cents": 0, "reason": "unexpected: a stage failed"}
    assert report(lane, JOB, v) == "failed"
    assert client.records[-1][1] == "failed" and client.records[-1][2]["notices"] == []
    task = lane._daemon_state(JOB)["wake"]["task"]
    assert "Outcome: failed." in task and f"negotiation job {JOB}" in task


def test_a_queued_slot_is_never_claimed_even_when_the_gate_admits_it(tmp_path, monkeypatch):
    """MUTATION: drop ``SEAT_RUNS`` from the claim and the lane takes the slot the workspace takes."""
    lane, client = _lane(tmp_path)
    monkeypatch.setattr(lane_proof, "admits", lambda *a, **k: True)
    assert lane.tick() is None
    assert (lane.queue / f"{JOB}.json").is_file() and client.records == []
    assert not lane.job_dir(JOB).exists()


def test_a_proven_lane_still_holds_the_slot_for_the_workspace(tmp_path, real_lane_gate):
    """The seat's proof of the old run never reopens it (a revocation left out, or reverted)."""
    lane, client = _lane(tmp_path)
    lane_proof.append_event(
        lane.run_dir, {"event": "proven", "key": "negotiation-watch", "verify_id": "vfy_01KTJ0BX0000000000000000AA"}
    )
    assert lane.tick() is None
    assert (lane.queue / f"{JOB}.json").is_file()
    assert [(s, f["reason"]) for _j, s, f in client.records] == [("queued", "lane_unproven: negotiation-watch")]


def test_a_proof_or_resume_marker_is_refused_and_removed(tmp_path):
    lane, client = _lane(tmp_path)
    (lane.queue / f".prove-{JOB}.json").write_text(json.dumps({"job_id": JOB, "attempt": "20261212T000000Z"}))
    (lane.queue / f".resume-{JOB}.json").write_text(json.dumps({"job_id": JOB, "reason": "x", "redo": []}))
    lane.tick()
    assert sorted(p.name for p in lane.queue.iterdir()) == [f"{JOB}.json"]
    assert not lane.job_dir(JOB).exists() and [s for _j, s, _f in client.records if s != "queued"] == []
