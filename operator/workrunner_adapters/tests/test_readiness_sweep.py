"""The readiness sweep at $0 on a fake workspace: invented requests, recorded once by the real driver, replayed.

A fake workspace is made the way a real one is: the real seat driver (seat_job ``run_job``) runs each invented
request on a fake seat with the fake agent program, which leaves the job's home with its recorded answers. The
fake agent program is then removed, so a replay that ran an agent would fail: the sweep replays the homes on
their recorded answers alone. Two kinds hold requests (a discovery response that reaches filing and one that
stops on its declared question; a mediation brief whose replay crashes), a third has none, and a fourth is
refused at load (a paid step that names no model, #4600). A name planted in the requests appears nowhere in
what the sweep prints or writes.
"""

from __future__ import annotations

import json
import os
import sys
from pathlib import Path
from typing import Any

import pytest

from workrunner.core.registry import Registry
from workrunner_adapters import readiness_sweep, seat_job, worker_cli
from workrunner_adapters.readiness_replay import replay_wall
from workrunner_adapters.stub_worker import Answers, PaidPathRefused, StubWorker, stub_paths
from workrunner_adapters.tests.test_rehearse_job import FAKE
from workrunner_adapters.tests.test_seat_job import FakeSeat
from workrunner_adapters.worker_cli import CliWorker

PLANTED = "Zephyrine Quillfeather"
FIRM = "fake-firm"
#: job id -> (document class, the fake agent's mode when the request was first run)
JOBS = {
    "01JREACHREACHREACHREACHREA": ("discovery_response", "ok"),
    "01JSTOPSTOPSTOPSTOPSTOPSTO": ("discovery_response", "missing"),
    "01JCRASHCRASHCRASHCRASHCRA": ("mediation_brief", "ok"),
}
REACH, STOP, CRASH = JOBS


class WorkspaceSeat(FakeSeat):
    """The fake seat, one envelope per invented job; a crash on the matter pull of the job told to crash."""

    def __init__(self, crash: str | None = None) -> None:
        super().__init__()
        self.crash, self.job = crash, ""

    def __call__(self, op: str, args: dict[str, Any]) -> dict[str, Any]:
        if op == "envelope":
            self.job = str(args["job"])
            klass = JOBS[self.job][0]
            job = {"job_id": self.job, "matter_id": "m-7", "matter_number": "M-7", "document_class": klass}
            words = f"please draft it for our client {PLANTED}"
            return {"ok": True, "job": {**job, "requester": "a@firm.example", "request_text": words}}
        if op == "pull_matter" and self.job == self.crash:
            raise KeyError("a defect in today's code")
        if op == "pull_matter":
            (Path(args["dest"]) / f"{PLANTED} intake.pdf").write_bytes(b"%PDF fake")
            return {"ok": True, "files": 1}
        return super().__call__(op, args)


def _record(tmp: Path) -> Path:
    """The fake workspace: each invented request run once by the real driver, its home kept."""
    home = tmp / "ws" / "workrunner"
    (tmp / "fake.py").write_text(FAKE)
    for job, (_klass, mode) in JOBS.items():
        os.environ["FAKE_MODE"] = mode
        try:
            seat_job.run_job(job, home_root=home, seat=WorkspaceSeat(),
                             make_worker=lambda: CliWorker(f"{sys.executable} {tmp / 'fake.py'} {tmp}"), cap_usd=20.0)  # fmt: skip
        finally:
            del os.environ["FAKE_MODE"]
    (tmp / "fake.py").unlink()  # no agent from here on: a replay that ran one would fail
    logs = tmp / "ws" / "logs"
    logs.mkdir()
    (logs / f"workrunner-{STOP}-a1.log").write_text(f"WORKRUNNER_END {STOP} needs_firm:served_missing not_read=0\n")
    (logs / f"workrunner-{REACH}-a1.log").write_text(f"WORKRUNNER_END {REACH} delivered not_read=0\n")
    return home


def _paid_kind(root: Path) -> None:
    kind = root / "fake_paid_kind"
    kind.mkdir(parents=True)
    (kind / "kind.toml").write_text(
        'kind = "fake_paid_kind"\nversion = 1\nplugin = "plugin.py"\n[cost]\ncap_micros = 1\n'
        '[[step]]\nid = "draft"\nmode = "agent"\ncheck = true\npaid = true\n'
    )
    (kind / "plugin.py").write_text("")


def _where(tmp: Path) -> readiness_sweep.Where:
    repo = tmp / "repo"
    proofs = repo / "operator" / "customers" / FIRM
    proofs.mkdir(parents=True)
    (proofs / "lane-proofs.yaml").write_text(
        "schema: 1\nlanes:\n  document-drafter.memo: {proven_at: '2026-01-01'}\n"
        "revoked:\n  - key: document-drafter.discovery_response\n    taken_by: workrunner\n"
    )
    (tmp / "secrets").write_text("export ANTHROPIC_API_KEY='planted-value-for-presence'\n")
    enabled = ["discovery_response", "mediation_brief", "memo", "fake_paid_kind"]
    ws = {"workspaces": {FIRM: {"seat_app": f"hermes-{FIRM}", "workrunner": {"enabled_kinds": enabled}}}}
    (tmp / "workspaces.json").write_text(json.dumps(ws))
    return readiness_sweep.Where(FIRM, repo, tmp / "ws" / "workrunner", tmp / "ws" / "cases", tmp / "ws" / "logs",
                                 tmp / "secrets", workspaces=tmp / "workspaces.json")  # fmt: skip


@pytest.fixture(scope="module")
def swept(tmp_path_factory: pytest.TempPathFactory) -> tuple[dict[str, Any], Path]:
    tmp_path = tmp_path_factory.mktemp("sweep")
    with pytest.MonkeyPatch.context() as mp:
        mp.delenv("ANTHROPIC_API_KEY", raising=False)
        _record(tmp_path)
        _paid_kind(tmp_path / "packs")
        report = readiness_sweep.run(_where(tmp_path), WorkspaceSeat(crash=CRASH), tmp_path / "out", limit=10,
                                     timeout_s=300.0, pack_roots=[seat_job.PACK_KINDS, tmp_path / "packs"])  # fmt: skip
    print("\n".join(readiness_sweep.summary(report)))
    return report, tmp_path


def test_each_replay_is_counted_by_how_it_ended(swept: tuple[dict[str, Any], Path]) -> None:
    report, _ = swept
    responses = report["kinds"]["discovery_response"]
    assert responses["counts"] == {"replayed": 2, "reached_filing": 1, "stopped": 1}, responses
    assert responses["stopped_by_code"] == {"needs_firm:served_missing": 1}
    assert responses["verdict"] == "stopped" and responses["hand_work_known"] == 1
    by_job = {r["job"]: r for r in responses["replays"]}
    assert by_job[REACH]["outcome"] == "reached_filing" and by_job[STOP]["code"] == "needs_firm:served_missing"
    assert by_job[REACH]["served"].get("no_saved_answer", 0) == 0 and sum(by_job[REACH]["served"].values()) >= 2
    brief = report["kinds"]["mediation_brief"]
    assert brief["counts"] == {"replayed": 1, "crashed": 1} and brief["verdict"] == "crashed"
    ((what, n),) = brief["crashed_by"].items()
    assert n == 1 and what.startswith("KeyError at test_readiness_sweep.py:")


def test_a_kind_with_no_saved_request_shows_none_replayed_not_ok(swept: tuple[dict[str, Any], Path]) -> None:
    memo = swept[0]["kinds"]["memo"]
    assert memo["verdict"] == "no_saved_requests" and memo["saved_requests"] == 0 and memo["counts"] == {}
    assert not readiness_sweep.passed(swept[0])


def test_a_paid_step_that_names_no_model_shows_refused_at_load(swept: tuple[dict[str, Any], Path]) -> None:
    paid = swept[0]["kinds"]["fake_paid_kind"]
    assert paid["verdict"] == "refused_at_load" and paid["load"]["code"] == "paid_step_without_model"


def test_the_gates_are_read_and_a_key_is_present_without_its_value(swept: tuple[dict[str, Any], Path]) -> None:
    g = swept[0]["kinds"]["discovery_response"]["gates"]
    assert g["lane_proof"] == {
        "key": "document-drafter.discovery_response",
        "state": "revoked",
        "taken_by": "workrunner",
    }
    assert swept[0]["kinds"]["memo"]["gates"]["lane_proof"]["state"] == "proven"
    assert swept[0]["kinds"]["mediation_brief"]["gates"]["lane_proof"]["state"] == "absent"
    assert g["firm_files"] == {"library": {"state": "read", "base": 1, "examples": 1}}
    assert g["model_key_present"] is True and g["lane"]["enabled"] is True
    assert swept[0]["checkout"]["at_main"] is None  # not a git checkout: unknown, never "at main"


def test_no_client_text_and_no_secret_in_what_the_sweep_writes(swept: tuple[dict[str, Any], Path]) -> None:
    report, tmp = swept
    written = (tmp / "out" / "readiness.json").read_text() + "\n".join(readiness_sweep.summary(report))
    assert json.loads((tmp / "out" / "readiness.json").read_text()) == report
    for planted in (PLANTED, "Zephyrine", "intake.pdf", "planted-value-for-presence"):
        assert planted not in written, planted


def test_a_hand_work_request_is_always_among_those_replayed(swept: tuple[dict[str, Any], Path]) -> None:
    _, tmp = swept
    saved = readiness_sweep.saved_requests(tmp / "ws" / "workrunner", tmp / "ws" / "cases", tmp / "ws" / "logs")
    picked = readiness_sweep.chosen(saved, "discovery_response", 1)
    assert [s.job_id for s in picked] == [STOP] and picked[0].hand_work  # the newest is not it: hand work first


def test_a_saved_miss_case_is_hand_work_and_its_job_copy_is_replayable(tmp_path: Path) -> None:
    import shutil

    home = _record(tmp_path)
    case = tmp_path / "ws" / "cases" / "drafting" / REACH
    case.mkdir(parents=True)
    (case / "miss.json").write_text(json.dumps({"lane": "drafting", "job": REACH, "code": "x"}))
    shutil.move(str(home / REACH), str(case / "job"))
    saved = readiness_sweep.saved_requests(home, tmp_path / "ws" / "cases", tmp_path / "ws" / "logs")
    by_job = {s.job_id: s for s in saved}
    assert by_job[REACH].hand_work and by_job[REACH].kind == "discovery_response" and by_job[REACH].home.name == "job"


def test_a_call_with_no_saved_answer_stops_and_calls_no_agent(tmp_path: Path) -> None:
    home = _record(tmp_path)
    worker = StubWorker(Answers(home / REACH, strict=True))
    with pytest.raises(KeyError):  # Unreplayable: the step fails, nothing is called
        worker.run("1:1:draft:never-recorded:ffff", {"out_dir": str(tmp_path / "o")})
    assert worker.answers.counts == {"no_saved_answer": 1} and dict(worker.answers.missing) == {"never-recorded": 1}
    got = readiness_sweep.outcome({"ending": "help_attempts_exhausted", "no_saved_answer_by_stage": {"draft": 1}},
                                  tmp_path)  # fmt: skip
    assert got == {"outcome": "stopped", "code": "replay_no_saved_answer"}


def test_a_replay_shuts_every_paid_path_and_keeps_an_old_session_run_on_sessions(tmp_path: Path) -> None:
    from workrunner_adapters import direct_model

    with stub_paths(Answers(tmp_path, strict=True)), replay_wall(60.0):
        with pytest.raises(PaidPathRefused):
            worker_cli.walled(deadline=0.0)
        assert direct_model.for_workspace(tmp_path, [])[0] is None  # no direct calls recorded: sessions
    assert worker_cli.CliWorker is CliWorker


def test_a_step_that_failed_with_an_exception_is_a_crash_named_by_class_only(tmp_path: Path) -> None:
    state = tmp_path / "home" / "state"
    state.mkdir(parents=True)
    (state / "steps.log").write_text(f"step check failed: TypeError: {PLANTED} is not a number\n")
    got = readiness_sweep.outcome({"ending": "help_attempts_exhausted"}, tmp_path / "home")
    assert got == {"outcome": "crashed", "exception": "TypeError", "first_frame": "step:check"}


def test_the_pack_loads_every_kind_the_firm_switched_on() -> None:
    """The same load check the sweep shows, over the real workspaces.json: no switched-on kind refused."""
    registry = Registry([seat_job.PACK_KINDS])
    for firm in json.loads(readiness_sweep.WORKSPACES.read_text())["workspaces"]:
        for kind in readiness_sweep.enabled_kinds(readiness_sweep.WORKSPACES, firm):
            assert readiness_sweep.gates.load_state(kind, registry)["state"] == "loaded", (firm, kind)
