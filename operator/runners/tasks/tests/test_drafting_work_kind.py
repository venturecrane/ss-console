"""The daemon's drafting kind of work: its own queue, the drafting verbs, the wake text,
deferral on the drafting inputs only, and its start beside the demand kind of work."""

from __future__ import annotations

import json
import os
from pathlib import Path

from drafting_testkit import envelope, make_inputs
from tasks.drafting_work_kind import DraftingBroker, DraftingWorkKind, build_work_kind

RUNNER = """
import json, sys, pathlib
jd = pathlib.Path(sys.argv[1])
job = json.loads(jd.joinpath('job.json').read_text())
assert job['kind'] == 'drafting' and job['month_cents_used'] == 1234 and job['allowance_remaining'] == 5, job
assert job['slug'] == 'example' and job['document_class'] == 'mediation_brief', job
out = [{"unit": "drafting", "kind": "drafting", "outcome": "delivered", "stage": "file", "reason": None, "dollars": 12.5,
        "document_class": "mediation_brief", "folder_id": "folder-9",
        "files": [{"name": "Mediation Brief - 100001 - 10-07-26.docx", "size": 52000, "role": "draft"},
                  {"name": "Mediation Brief - 100001 - 10-07-26 - attorney notes.docx", "size": 9000, "role": "attorney_notes"}],
        "caption_discrepancies": [{"field": "case_number", "document_value": "CV-0001", "record_value": "CV-0010",
                                   "why": "differs", "source": "Complaint Gamma Example.pdf", "quote": "Case No. CV-0001"}],
        "caption_corrections": [{"field": "plaintiff", "from": "Gamma Exampel", "to": "GAMMA EXAMPLE",
                                 "source_document": "Complaint Gamma Example"}],
        "markers": [{"kind": "ATTORNEY", "text": "settlement authority"}],
        "proof": {"readback": "confirmed", "files": [{"name": "x.docx", "file_id": "f1", "size": 10, "sha256": "a" * 64}], "review": "passed", "review_cents": 0}}]
(jd / 'verdict.json').write_text(json.dumps(out))
print(json.dumps(out))
"""
FAIL_RUNNER = """
import json
print(json.dumps([{"unit": "drafting", "outcome": "failed", "stage": "gate",
                   "reason": "the gate refused text quoting Secret Client.pdf", "dollars": 3.0}]))
"""


class FakeClient:
    def __init__(self) -> None:
        self.rows: dict[str, dict] = {}
        self.records: list[tuple[str, str, dict]] = []
        self.requests: list[dict] = []

    def _request(self, req: dict) -> dict:
        self.requests.append(req)
        a = req["action"]
        if a == "drafting_task_status":
            return {"ok": True, "job": self.rows.get(req["task_id"])}
        if a == "drafting_task_record":
            self.records.append((req["task_id"], req["state"], req["fields"]))
            self.rows[req["task_id"]]["state"] = req["state"]
            if "reason" in (req["fields"] or {}):  # the ledger keeps it (tasks/task_notes.py reads it)
                self.rows[req["task_id"]]["reason"] = req["fields"]["reason"]
            return {"ok": True}
        if a == "drafting_allowance":
            return {"ok": True, "used": 0, "remaining": 5, "cents_used": 1234}
        if a.startswith("delivery_"):  # the daemon's proven-delivery verbs (proof/watch.py)
            return {"ok": True, "replies": []}
        if a == "task_note_send":  # a delivered task's lost-wake reply in code (tasks/task_notes.py)
            row = self.rows.get(req["task_id"]) or {}
            return {"ok": True, "outcome": "sent", "state": row.get("state", ""), "stop_class": "", "key": "k"}
        raise AssertionError(f"the drafting lane must speak only drafting verbs, not {a}")


def _work_kind(tmp_path: Path, script: str = RUNNER, inputs: bool = True) -> tuple[DraftingWorkKind, FakeClient]:
    run_dir = tmp_path / "run"
    q = run_dir / "drafting-queue"
    q.mkdir(parents=True)
    client = FakeClient()
    p = tmp_path / "runner.py"
    p.write_text(script)
    root = make_inputs(tmp_path / "inputs") if inputs else tmp_path / "missing"
    work_kind = DraftingWorkKind(
        run_dir=run_dir,
        broker=DraftingBroker(client),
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


def _submit(work_kind: DraftingWorkKind, client: FakeClient, task_id: str = "01DRAFTJ0B000000000000000A") -> str:
    client.rows[task_id] = {"state": "submitted"}
    (work_kind.queue / f"{task_id}.json").write_text(json.dumps(envelope(task_id)))
    return task_id


def test_the_work_kind_claims_from_its_queue_and_records_through_drafting_verbs(tmp_path):
    work_kind, client = _work_kind(tmp_path)
    jid = _submit(work_kind, client)
    assert work_kind.tick() == "delivered"
    assert [s for _j, s, _f in client.records] == ["running", "delivered"]
    f = client.records[-1][2]
    assert f["cents"] == 1250 and f["folder_id"] == "folder-9" and f["delivery"]["cents"] == 1250
    assert f["delivery"]["files"][0]["role"] == "draft"
    assert f["caption_discrepancies"][0]["field"] == "case_number" and f["markers"][0]["kind"] == "ATTORNEY"
    assert f["caption_corrections"][0]["to"] == "GAMMA EXAMPLE"
    assert {"action": "drafting_allowance", "exclude_task_id": jid} in client.requests
    assert (work_kind.run_dir / "drafting-tasks" / jid / "job.json").is_file()


def test_the_wake_asks_for_deliver_mode_and_carries_no_client_text(tmp_path):
    work_kind, client = _work_kind(tmp_path)
    jid = _submit(work_kind, client)
    work_kind.tick()
    task = work_kind._daemon_state(jid)["wake"]["task"]
    assert task.splitlines()[0] == f"Run the document-drafter skill's DELIVER mode for drafting task {jid}."
    for line in (
        "Kind: drafting.",
        "Document class: mediation_brief.",
        "Outcome: delivered.",
        "Spend cents: 1250.",
        "Matter number: 100001.",
        "Folder id: folder-9.",
        "Files: draft (52000 bytes); attorney_notes (9000 bytes).",
        "Requested by: admin@firm.example.",
        "Caption discrepancies: 1.",
        "Caption corrections: 1.",
    ):
        assert line in task
    assert "Gamma Example" not in task and "CV-0001" not in task
    assert "GAMMA EXAMPLE" not in task and "Gamma Exampel" not in task  # a correction's names never ride the wake


def test_a_failed_task_records_failed_and_wakes_with_the_stage_only(tmp_path):
    work_kind, client = _work_kind(tmp_path, script=FAIL_RUNNER)
    jid = _submit(work_kind, client)
    assert work_kind.tick() == "failed"
    assert "Secret Client" in client.records[-1][2]["reason"]
    task = work_kind._daemon_state(jid)["wake"]["task"]
    assert "Reason: stopped at gate." in task and "Secret Client" not in task


def test_a_schema_miss_defers_drafting_tasks_and_backs_off(tmp_path):
    work_kind, client = _work_kind(tmp_path, inputs=False)
    jid = _submit(work_kind, client)
    assert work_kind.tick() == "deferred"
    assert client.records == []
    assert work_kind._daemon_state(jid)["retry_after"] > 1_000_000.0


def test_no_queue_env_no_work_kind(monkeypatch, tmp_path):
    monkeypatch.delenv("SMD_DRAFTING_QUEUE_DIR", raising=False)

    class D:
        pass

    assert build_work_kind(D()) is None  # type: ignore[arg-type]


def test_the_daemon_starts_the_drafting_work_kind_beside_the_demand_work_kind_and_survives_its_failure(monkeypatch):
    from tasks import (
        demand_work_kind,
        drafting_work_kind,
        work_kind_modules,
        litigation_work_kind,
        negotiation_work_kind,
    )
    from tasks.medchron import work_kind as medchron_work_kind

    assert work_kind_modules.WORK_KINDS == (
        "demand_work_kind",
        "drafting_work_kind",
        "litigation_work_kind",
        "negotiation_work_kind",
        "medchron",
    )
    assert (
        work_kind_modules._module("demand_work_kind") is demand_work_kind
        and work_kind_modules._module("medchron") is medchron_work_kind
    )
    assert (
        work_kind_modules._module("drafting_work_kind") is drafting_work_kind
        and work_kind_modules._module("negotiation_work_kind") is negotiation_work_kind
    )
    assert work_kind_modules._module("litigation_work_kind") is litigation_work_kind
    started: list[str] = []

    def boom(*_a, **_k):
        raise RuntimeError("drafting lane cannot start")

    monkeypatch.setattr(demand_work_kind, "start_work_kind", lambda *_a, **_k: started.append("demand"))
    monkeypatch.setattr(drafting_work_kind, "start_work_kind", boom)
    monkeypatch.setattr(litigation_work_kind, "start_work_kind", lambda *_a, **_k: started.append("litigation"))
    monkeypatch.setattr(negotiation_work_kind, "start_work_kind", lambda *_a, **_k: started.append("negotiation"))
    monkeypatch.setattr(medchron_work_kind, "start_work_kind", lambda *_a, **_k: started.append("medchron"))
    work_kind_modules.start_work_kinds(object(), stop=lambda: True, poll_seconds=1.0)
    # one kind of work failing to start stops none of the others
    assert started == ["demand", "litigation", "negotiation", "medchron"]


def test_unusable_inputs_defer_once_then_fail_with_config_missing(tmp_path):
    work_kind, client = _work_kind(tmp_path, inputs=False)
    jid = _submit(work_kind, client)
    assert work_kind.tick() == "deferred"
    assert client.records == []
    work_kind._write_state(jid, retry_after=0)
    assert work_kind.tick() == "failed"
    state, fields = client.records[-1][1], client.records[-1][2]
    assert state == "failed" and fields["reason"].startswith("config_missing: ")
    task = work_kind._daemon_state(jid)["wake"]["task"]
    assert "Outcome: failed." in task and "Reason: stopped at config." in task


def test_a_running_demand_child_makes_drafting_wait_without_backoff(tmp_path):
    work_kind, client = _work_kind(tmp_path)
    jid = _submit(work_kind, client)
    (work_kind.run_dir / "demand-child.pid").write_text("123")
    assert work_kind.tick() == "waiting"
    st = work_kind._daemon_state(jid)
    assert st["retry_after"] == 1_000_000.0 + 30.0 and not st.get("deferrals")
    assert client.records == []


def test_the_drafting_child_joins_the_demand_work_kinds_memory_cgroup(tmp_path, monkeypatch):
    import tasks.drafting_work_kind as dl

    work_kind, _client = _work_kind(tmp_path)
    monkeypatch.setattr(dl, "memory_cap_mode", lambda _root: "cgroup2")
    work_kind.cgroup_root.mkdir(parents=True, exist_ok=True)
    pre = work_kind._cgroup_preexec()
    assert pre is not None
    assert (work_kind.cgroup_root / "demand").is_dir() and not (work_kind.cgroup_root / "drafting").exists()
