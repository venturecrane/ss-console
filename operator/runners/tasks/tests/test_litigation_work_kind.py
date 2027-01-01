"""The daemon's litigation kind of work: its queue and verbs, the stamped task, the
wait behind a live demand or drafting child, the heartbeat during a task, the
wake text, and the CLI's one-line verdict."""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

from litigation_testkit import TASK, envelope, make_inputs, make_task
from tasks import verdict as verdict_mod
from tasks.litigation_work_kind import LitigationBroker, LitigationWorkKind
from tasks.skill_load import load_line

RUNNER = """
import json, sys, pathlib, time
jd = pathlib.Path(sys.argv[1])
job = json.loads(jd.joinpath('job.json').read_text())
assert job['kind'] == 'litigation' and job['month_cents_used'] == 4321, job
assert job['per_job_cap_usd'] == 50.0 and job['monthly_budget_usd'] == 100.0 and job['slug'] == 'example', job
if job.get('wait_for'):  # held open until the test has seen the beats it needs, never for a fixed time
    go, end = pathlib.Path(job['wait_for']), time.monotonic() + 30
    while not go.exists():
        if time.monotonic() > end:
            sys.exit(9)  # no beat arrived at all: the job fails and so does the test
        time.sleep(0.01)
print('a library banner on stdout')
v = {"verdict": "delivered", "stage": "report", "cents": 1234, "matters_total": 12, "matters_reread": 3, "flags_new": 2,
     "files": [{"role": "workbook", "name": "Litigation status 2026-10-07 (Operator 0000AA).xlsx", "size": 20480, "sha256": "ab", "file_id": "up-1"}],
     "folder_id": "folder-7", "proof": {"readback": "confirmed", "files": [{"name": "x.docx", "file_id": "f1", "size": 10, "sha256": "a" * 64}], "review": "passed", "review_cents": 0}}
(jd / 'verdict.json').write_text(json.dumps(v))
print(json.dumps(v))
"""
HELD = """
import json
print(json.dumps({"verdict": "held", "stage": "parity", "cents": 900, "matters_total": 4, "matters_reread": 1, "flags_new": 0,
                  "files": [], "folder_id": "", "reason": "parity_hold: 1 values changed for Gamma Example"}))
"""


class FakeClient:
    def __init__(self) -> None:
        self.rows: dict[str, dict] = {}
        self.records: list[tuple[str, str, dict]] = []

    def _request(self, req: dict) -> dict:
        a = req["action"]
        if a == "litigation_task_status":
            if "task_id" not in req:
                return {"ok": True, "month_cents": 4321, "list_allowance": {"authored": False}}
            return {"ok": True, "job": self.rows.get(req["task_id"])}
        if a == "litigation_task_record":
            self.records.append((req["task_id"], req["state"], req["fields"]))
            return {"ok": True}
        if a.startswith("delivery_"):  # the daemon's proven-delivery verbs (proof/watch.py)
            return {"ok": True, "replies": []}
        raise AssertionError(f"the litigation lane speaks only litigation verbs, not {a}")


def _work_kind(tmp_path: Path, script: str = RUNNER, inputs: bool = True) -> tuple[LitigationWorkKind, FakeClient]:
    run_dir = tmp_path / "run"
    q = run_dir / "litigation-queue"
    q.mkdir(parents=True)
    client = FakeClient()
    p = tmp_path / "runner.py"
    p.write_text(script)
    work_kind = LitigationWorkKind(
        run_dir=run_dir,
        broker=LitigationBroker(client),
        runner_cmd=[sys.executable, str(p)],
        customer_slug="example",
        sticky_db=str(tmp_path / "sticky.db"),
        cgroup_root=tmp_path / "cg",
        child_uid=None,
        clock=lambda: 1_000_000.0,
        queue_dir=q,
        inputs_dir=str(make_inputs(tmp_path / "inputs") if inputs else tmp_path / "missing"),
        state_dir=str(tmp_path / "state"),
    )
    return work_kind, client


def _submit(work_kind: LitigationWorkKind, client: FakeClient, **extra) -> str:
    client.rows[TASK] = {"state": "queued"}
    (work_kind.queue / f"{TASK}.json").write_text(json.dumps({**envelope(), **extra}))
    return TASK


def test_the_work_kind_runs_a_task_and_records_the_counts(tmp_path):
    work_kind, client = _work_kind(tmp_path)
    _submit(work_kind, client)
    assert work_kind.tick() == "delivered"
    assert [s for _j, s, _f in client.records] == ["running", "delivered"]
    f = client.records[-1][2]
    assert f["cents"] == 1234 and f["matters_total"] == 12 and f["matters_reread"] == 3 and f["flags_new"] == 2
    assert f["folder_id"] == "folder-7" and f["files"][0]["role"] == "workbook" and "reason" not in f
    assert (work_kind.run_dir / "litigation-tasks" / TASK / "job.json").is_file()
    assert (
        not (work_kind.run_dir / "litigation-child.pid").exists() and (work_kind.run_dir / "litigation-tick").exists()
    )


def test_the_wake_is_the_interface_text_with_counts_only(tmp_path):
    work_kind, client = _work_kind(tmp_path)
    _submit(work_kind, client)
    work_kind.tick()
    task = work_kind._daemon_state(TASK)["wake"]["task"]
    assert task.splitlines() == [
        f"Run the litigation-status skill's DELIVER mode for litigation task {TASK}.",
        load_line("litigation-status"),
        "Kind: litigation.",
        "Trigger: request.",
        "Outcome: delivered.",
        "Matters: 12; re-read this run: 3; new flags: 2.",
        "Folder id: folder-7.",
        "Files: workbook (20480 bytes).",
        "Requested by: admin@firm.example.",
    ]
    assert "Litigation status" not in task


def test_a_held_task_wakes_with_the_stage_never_the_reason(tmp_path):
    work_kind, client = _work_kind(tmp_path, script=HELD)
    _submit(work_kind, client)
    assert work_kind.tick() == "held"
    assert client.records[-1][2]["reason"].startswith("parity_hold: ")
    task = work_kind._daemon_state(TASK)["wake"]["task"]
    assert "Outcome: held." in task and "Reason: stopped at parity." in task and "Gamma" not in task


def test_the_work_kind_waits_behind_a_live_demand_or_drafting_child(tmp_path):
    work_kind, client = _work_kind(tmp_path)
    _submit(work_kind, client)
    for name in ("demand-child.pid", "drafting-child.pid"):
        (work_kind.run_dir / name).write_text(str(os.getpid()))  # a live process
        assert work_kind.tick() == "waiting" and client.records == []
        assert work_kind._daemon_state(TASK)["retry_after"] == 1_000_030.0
        work_kind._write_state(TASK, retry_after=None)
        (work_kind.run_dir / name).unlink()
    (work_kind.run_dir / "demand-child.pid").write_text("999999999")  # stale: no such process
    work_kind._write_state(TASK, retry_after=None)
    assert work_kind.tick() == "delivered"


def test_the_heartbeat_keeps_the_tick_fresh_during_a_long_task(tmp_path, monkeypatch):
    work_kind, client = _work_kind(tmp_path)
    """The child runs until the beat thread has rewritten the heartbeat three
    times, however slowly the host schedules it: a fixed-length child made the
    count depend on the host's speed (failed once in CI with 3 of 4)."""
    work_kind.heartbeat_seconds = 0.05
    go = tmp_path / "beats-seen"
    beats: list[str | None] = []
    real = work_kind.heartbeat

    def beat(running: str | None = None) -> None:
        beats.append(running)
        real(running=running)
        if beats.count(TASK) >= 4:
            go.touch()

    monkeypatch.setattr(work_kind, "heartbeat", beat)
    _submit(work_kind, client, wait_for=str(go))
    assert work_kind.tick() == "delivered"  # the child saw the beats; with none it exits 9 and the task fails
    assert beats.count(TASK) >= 4  # the tick's own beat plus the thread's during the child


def test_unusable_inputs_defer_once_then_fail_config_missing(tmp_path):
    work_kind, client = _work_kind(tmp_path, inputs=False)
    _submit(work_kind, client)
    assert work_kind.tick() == "deferred" and client.records == []
    work_kind._write_state(TASK, retry_after=None)
    assert work_kind.tick() == "failed"
    assert client.records[-1][1] == "failed" and client.records[-1][2]["reason"].startswith("config_missing: ")


def test_read_verdict_prefers_the_file_and_ignores_noise(tmp_path):
    def read_verdict(task_dir, out):
        return verdict_mod.one(task_dir, out, LitigationWorkKind.ONE_VERDICT)

    (tmp_path / "verdict.json").write_text(json.dumps({"verdict": "held", "stage": "gates"}))
    assert read_verdict(tmp_path, '{"verdict": "delivered"}')["verdict"] == "held"
    (tmp_path / "verdict.json").unlink()
    assert read_verdict(tmp_path, 'banner\n{"verdict": "failed", "stage": "x"}\n')["verdict"] == "failed"
    assert read_verdict(tmp_path, "banner only") is None


def test_the_cli_prints_one_verdict_line_and_exits_by_outcome(tmp_path):
    jd = make_task(tmp_path / "job", task_id="bad")
    env = {k: v for k, v in os.environ.items() if k != "TASKS_LITIGATION_INPUTS"}
    r = subprocess.run(  # noqa: S603 - the test interpreter running this repo's own CLI on a temp dir
        [sys.executable, "-m", "tasks", "litigate", str(jd), "--inputs", str(make_inputs(tmp_path / "in"))],
        capture_output=True,
        text=True,
        env=env,
        check=False,
    )
    lines = [ln for ln in r.stdout.splitlines() if ln.strip()]
    assert len(lines) == 1, r.stdout
    v = json.loads(lines[0])
    assert v["verdict"] == "failed" and v["reason"].startswith("envelope_invalid: ") and r.returncode == 2
    assert json.loads((jd / "verdict.json").read_text()) == v


def test_the_cli_routes_a_runs_own_stdout_to_stderr(tmp_path, monkeypatch, capsys):
    from tasks import __main__ as cli
    from tasks.litigation import run as run_mod
    from tasks.litigation.outcome import Verdict

    def noisy(self):
        print("progress that must not reach stdout")
        return Verdict("held", stage="gates", reason="gate_refused: x")

    monkeypatch.setattr(run_mod.LitigationRun, "__init__", lambda self, *a, **k: None)
    monkeypatch.setattr(run_mod.LitigationRun, "reopen", lambda self, s: None)
    monkeypatch.setattr(run_mod.LitigationRun, "run", noisy)
    jd = tmp_path / "j"
    jd.mkdir()
    assert cli.main(["litigate", str(jd)]) == 1
    out = capsys.readouterr()
    assert out.out.strip().count("\n") == 0 and json.loads(out.out)["verdict"] == "held"
    assert "progress that must not reach stdout" in out.err
