"""The daemon's demand kind of work: kind dispatch by queue, the demand verbs, the wake
text, deferral on the demand inputs only, and the separate slot."""

from __future__ import annotations

import json

import pytest
import os
from pathlib import Path

from demand_testkit import task_doc, make_inputs
from tasks.medchron.work_kind import MedchronWorkKind
from tasks.demand_work_kind import DemandBroker, DemandWorkKind, build_work_kind

RUNNER = """
import json, sys, pathlib
jd = pathlib.Path(sys.argv[1])
job = json.loads(jd.joinpath('job.json').read_text())
assert job['kind'] == 'demand' and job['month_cents_used'] == 1234, job
out = [{"unit": "demand", "kind": "demand", "outcome": "delivered", "stage": "file", "reason": None, "dollars": 6.5,
        "folder_id": "folder-7", "coverage_report": False,
        "files": [{"name": "Demand.Alpha Example.docx", "size": 41000, "role": "demand"}, {"name": "Gap Audit - 100001 - 10-06-26.docx", "size": 9000, "role": "gap_audit"}],
        "proof": {"readback": "confirmed", "files": [{"name": "x.docx", "file_id": "f1", "size": 10, "sha256": "a" * 64}], "review": "passed", "review_cents": 0}}]
(jd / 'verdict.json').write_text(json.dumps(out))
print(json.dumps(out))
"""
HELD_RUNNER = """
import json
print(json.dumps([{"unit": "demand", "outcome": "held", "stage": "render", "reason": "format", "dollars": 3.0}]))
"""
FAIL_RUNNER = """
import json, sys
print(json.dumps([{"unit": "demand", "outcome": "failed", "stage": "per_job_cap_usd",
                   "reason": "per_job_cap_usd: over the cap; the file named Secret Client.pdf", "dollars": 0}]))
"""


class FakeClient:
    """The raw socket client the DemandBroker wraps."""

    def __init__(self, cents: int | None = 1234) -> None:
        self.rows: dict[str, dict] = {}
        self.records: list[tuple[str, str, dict]] = []
        self.requests: list[dict] = []
        self.cents = cents

    def _request(self, req: dict) -> dict:
        self.requests.append(req)
        a = req["action"]
        if a == "demand_task_status":
            return {"ok": True, "job": self.rows.get(req["task_id"])}
        if a == "demand_task_record":
            self.records.append((req["task_id"], req["state"], req["fields"]))
            self.rows[req["task_id"]]["state"] = req["state"]
            return {"ok": True}
        if a == "demand_allowance":
            return {
                "ok": True,
                "used": 0,
                "remaining": 5,
                **({"cents_used": self.cents} if self.cents is not None else {}),
            }
        if a.startswith("delivery_"):  # the daemon's proven-delivery verbs (proof/watch.py)
            return {"ok": True, "replies": []}
        raise AssertionError(f"the demand lane must speak only demand verbs, not {a}")


def _work_kind(
    tmp_path: Path, script: str = RUNNER, cents: int | None = 1234, inputs: bool = True
) -> tuple[DemandWorkKind, FakeClient]:
    run_dir = tmp_path / "run"
    q = run_dir / "demand-queue"
    q.mkdir(parents=True)
    client = FakeClient(cents)
    p = tmp_path / "runner.py"
    p.write_text(script)
    root = make_inputs(tmp_path / "inputs") if inputs else tmp_path / "missing"
    work_kind = DemandWorkKind(
        run_dir=run_dir,
        broker=DemandBroker(client),
        runner_cmd=[os.environ.get("PYTHON", "python3"), str(p)],
        customer_slug="example",
        sticky_db=str(tmp_path / "sticky.db"),
        cgroup_root=tmp_path / "cg",
        child_uid=None,
        clock=lambda: 1_000_000.0,
        queue_dir=q,
        inputs_dir=str(root),
    )
    return work_kind, client


def _submit(work_kind: DemandWorkKind, client: FakeClient, task_id: str = "01DEMAND0000000000000000AA") -> str:
    client.rows[task_id] = {"state": "submitted"}
    env = {k: v for k, v in task_doc(task_id).items() if k not in ("slug", "month_cents_used")}
    (work_kind.queue / f"{task_id}.json").write_text(json.dumps(env))
    return task_id


def test_the_work_kind_claims_from_the_demand_queue_and_records_through_demand_verbs(tmp_path):
    work_kind, client = _work_kind(tmp_path)
    jid = _submit(work_kind, client)
    assert work_kind.tick() == "delivered"
    assert [s for _j, s, _f in client.records] == ["running", "delivered"]
    fields = client.records[-1][2]
    assert fields["cents"] == 650 and fields["folder_id"] == "folder-7" and fields["delivery"]["cents"] == 650
    assert fields["delivery"]["files"][0] == {"name": "Demand.Alpha Example.docx", "size": 41000, "role": "demand"}
    assert (work_kind.tasks / jid / "job.json").is_file()
    assert {"action": "demand_allowance", "exclude_task_id": jid} in client.requests


def test_the_wake_asks_for_deliver_mode_with_the_contract_fields(tmp_path):
    work_kind, client = _work_kind(tmp_path)
    jid = _submit(work_kind, client)
    work_kind.tick()
    task = work_kind._daemon_state(jid)["wake"]["task"]
    assert task.startswith(f"Run the demand-letter-drafter skill's DELIVER mode for demand task {jid}.")
    for line in (
        "Kind: demand.",
        "Spend cents: 650.",
        "Outcome: delivered.",
        "Matter number: 100001.",
        "Folder id: folder-7.",
        "Files: demand (41000 bytes); gap_audit (9000 bytes).",
        "Requested by: admin@firm.example.",
    ):
        assert line in task
    assert "Alpha Example" not in task  # no client name rides the wake, not even inside a file name


def test_a_failed_task_wakes_with_the_stage_never_the_free_text_reason(tmp_path):
    work_kind, client = _work_kind(tmp_path, script=FAIL_RUNNER)
    jid = _submit(work_kind, client)
    assert work_kind.tick() == "failed"
    assert "Secret Client" in client.records[-1][2]["reason"]  # the ledger keeps it for a person
    task = work_kind._daemon_state(jid)["wake"]["task"]
    assert "Reason: stopped at per_job_cap_usd." in task and "Secret Client" not in task


REVIEW_HELD_RUNNER = """
import json
findings = [{"code": "1 contradicts the record", "finding": "finding %d" % n, "cite": "p. %d" % n, "by": "model"}
            for n in range(1, 6)]
print(json.dumps([{"unit": "demand", "outcome": "failed", "stage": "review", "dollars": 2.0, "findings": findings,
                   "reason": "review_held: the pre-delivery review found 5 must-fix finding(s); nothing was filed"}]))
"""


def test_a_review_holds_findings_ride_the_record_beside_its_one_line_reason(tmp_path):
    work_kind, client = _work_kind(tmp_path, script=REVIEW_HELD_RUNNER)
    jid = _submit(work_kind, client)
    assert work_kind.tick() == "failed"
    fields = client.records[-1][2]
    assert fields["reason"].startswith("review_held:") and "finding 1" not in fields["reason"]
    assert [f["finding"] for f in fields["findings"]] == [f"finding {n}" for n in range(1, 6)]
    assert "finding 1" not in work_kind._daemon_state(jid)["wake"]["task"]  # the wake carries the stage only


def test_a_schema_miss_in_the_demand_inputs_defers_demand_tasks_only(tmp_path):
    work_kind, client = _work_kind(tmp_path, inputs=False)
    _submit(work_kind, client)
    assert work_kind.tick() == "deferred"
    assert client.records == []


def test_an_unknown_month_spend_defers_rather_than_running_unmetered(tmp_path):
    work_kind, client = _work_kind(tmp_path, cents=None)
    _submit(work_kind, client)
    assert work_kind.tick() == "deferred" and client.records == []


def test_the_work_kind_has_its_own_slot_queue_cgroup_and_heartbeat(tmp_path, monkeypatch):
    work_kind, client = _work_kind(tmp_path)
    chron = MedchronWorkKind(
        run_dir=work_kind.run_dir,
        broker=object(),
        runner_cmd=["true"],
        customer_slug="example",
        cgroup_root=tmp_path / "cg",
        child_uid=None,
    )
    assert work_kind.queue != chron.queue and work_kind.tasks != chron.tasks
    assert work_kind.WORK_KIND == "demand" and chron.WORK_KIND == "medchron"
    # a chronology task in progress does not stop the demand kind of work from running its own
    (chron.tasks / "01CHRON").mkdir(parents=True)
    (chron.tasks / "01CHRON" / "daemon.json").write_text(json.dumps({"claimed": True, "state": "running"}))
    assert chron._in_progress() == ["01CHRON"]
    _submit(work_kind, client)
    assert work_kind.tick() == "delivered"
    assert (work_kind.run_dir / "demand-heartbeat.json").is_file() and not (
        work_kind.run_dir / "heartbeat.json"
    ).exists()
    monkeypatch.setenv("SMD_DEMAND_QUEUE_DIR", str(work_kind.queue))
    chron.broker = client  # build_work_kind wraps the chronology daemon's own socket client
    built = build_work_kind(chron)
    assert built is not None and built.queue == work_kind.queue and built.memory_max == 1024 * 1024 * 1024
    monkeypatch.delenv("SMD_DEMAND_QUEUE_DIR")
    assert build_work_kind(chron) is None


def test_a_head_task_that_keeps_deferring_backs_off_and_the_next_task_runs(tmp_path):
    work_kind, client = _work_kind(tmp_path)
    t = {"now": 1_000_000.0}
    work_kind.clock = lambda: t["now"]
    first = _submit(work_kind, client, "01DEMAND0000000000000000AA")
    (work_kind.queue / f"{first}.json").write_text("{not json")  # an envelope the kind cannot read
    second = _submit(work_kind, client, "01DEMAND0000000000000000BB")
    assert work_kind.tick() == "deferred"  # the head task crashed on its envelope, and backed off
    assert work_kind._daemon_state(first)["retry_after"] > t["now"]
    assert work_kind.tick() == "delivered"  # the task behind it was not starved
    assert client.rows[second]["state"] == "delivered"
    t["now"] += 120  # after the backoff the head task is tried again (and backs off longer)
    assert work_kind.tick() == "deferred" and work_kind._daemon_state(first)["deferrals"] == 2


def test_a_resume_marker_for_a_held_demand_is_refused(tmp_path):
    work_kind, client = _work_kind(tmp_path, script=HELD_RUNNER)
    jid = _submit(work_kind, client)
    assert work_kind.tick() == "held"
    (work_kind.queue / f".resume-{jid}.json").write_text(json.dumps({"task_id": jid, "reason": "try again"}))
    work_kind.tick()
    assert not (work_kind.queue / f".resume-{jid}.json").exists()
    assert [s for _j, s, _f in client.records] == ["running", "held"]  # never running again


def test_the_work_kind_reads_cents_used_from_the_real_demand_verbs(tmp_path):
    """The contract against request-edge's real broker verb and the real
    ledger, not a fake field. Skips only while that verb is unmerged."""
    import sys

    operator_dir = Path(__file__).resolve().parents[3]
    sys.path.insert(0, str(operator_dir))
    verbs = pytest.importorskip(
        "workspace_broker.demand_verbs", reason="request-edge's demand verbs are not merged yet"
    )
    from workspace_broker.demand_ledger import DemandLedger

    yaml_path = tmp_path / "customer.yaml"
    yaml_path.write_text(
        "personas:\n  - slug: operator\n    skills:\n      - name: demand-letter-drafter\n"
        "        enabled: true\n        settings:\n          demand_allowance_per_cycle: 25\n"
    )
    ledger = DemandLedger(str(tmp_path / "audit.db"), tmp_path / "q")
    env = {
        k: v
        for k, v in task_doc().items()
        if k in ("matter", "file_to", "requested_by", "request_ref", "request_text", "deliverables")
    }
    a = ledger.submit(env)
    ledger.record(a, "running", {})
    ledger.record(a, "failed", {"cents": 700})
    # A second task needs its own request email: request_ref is UNIQUE in the ledger.
    b = ledger.submit(
        {
            **env,
            "matter": {"id": "0f0f0f0f-0000-4000-8000-0000000000aa", "number": "100002"},
            "request_ref": "<second-request@firm.example>",
        }
    )
    ledger.record(b, "running", {})
    ledger.record(b, "delivered", {"cents": 450})
    v = verbs.DemandVerbs(ledger, customer_yaml=str(yaml_path), audit_append=lambda row: None)

    class Client:
        def _request(self, req):
            return v.handle(req["action"], req, 0)

    broker = DemandBroker(Client())  # type: ignore[arg-type]
    assert broker.month_cents(a) == 450 and broker.month_cents(b) == 700 and broker.month_cents("none") == 1150
    cents, remaining = broker.month_state("none")
    assert cents == 1150 and isinstance(remaining, int)
