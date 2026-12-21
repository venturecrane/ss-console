"""The readiness sweep at $0 on a fake workspace: invented requests, recorded once by the real driver, replayed.

A fake workspace is made the way a real one is: the real seat driver (seat_job ``run_job``) runs each invented
request on a fake seat with the fake agent program, which leaves the job's home with its recorded answers. The
fake agent program is then removed, so a replay that ran an agent would fail: the sweep replays the homes on
their recorded answers alone. Two kinds hold requests (a discovery response that reaches filing and one that
stops on its declared question; a mediation brief whose replay crashes). A rehearsal of a discovery response
(a runner job no seat job is behind) is replayed through the runner from its own saved inputs. A memo only the
seat still keeps (its listing, ``kept_jobs``) is replayed on nothing saved; a depo outline nobody ever asked
for is ``never_requested``; a fifth kind is refused at load (a paid step that names no model, #4600). A name
planted in the requests appears nowhere in what the sweep prints or writes.
"""

from __future__ import annotations

import json
import os
import sys
from pathlib import Path
from typing import Any

import pytest

from workrunner.core.registry import Registry
from workrunner_adapters import readiness_finder, readiness_sweep, rehearse_job, seat_calls, seat_job, worker_cli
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
#: A memo only the seat still keeps: no home on the workspace.
MEMO = "01JMEMOMEMOMEMOMEMOMEMOMEM"
REPO = Path(__file__).resolve().parents[3]


class WorkspaceSeat(FakeSeat):
    """The fake seat, one envelope per invented job; a crash on the matter pull of the job told to crash."""

    def __init__(self, crash: str | None = None, layout: bool = True) -> None:
        super().__init__()
        self.crash, self.job = crash, ""
        #: The firm's base as the seat holds it now: the rehearsal's own, unless a test changes it.
        self.base_bytes = b"PK base"
        if layout:
            self.layout = seat_calls.layout(REPO)

    def __call__(self, op: str, args: dict[str, Any]) -> dict[str, Any]:
        if op == "kept_jobs":  # the seat's own listing: the three homes' jobs, the memo, and a stranger's tag
            jobs = [{"tag": "0", "job": j, "from": "job_dir", "document_class": k} for j, (k, _m) in JOBS.items()]
            jobs.append({"tag": "0", "job": MEMO, "from": "queue", "document_class": "memo"})
            return {"ok": True, "jobs": [*jobs, {"tag": "99", "job": "01JSTRANGER", "document_class": "memo"}]}
        if op == "ledger_jobs":  # the seat's ledgers: the same jobs, each found once (nearer its saved answers)
            rows = [{"tag": "drafting_jobs", "job": j, "state": "delivered", "document_class": k, "revise": False}
                    for j, (k, _m) in JOBS.items()]  # fmt: skip
            return {"ok": True, "jobs": [*rows, {"tag": "drafting_jobs", "job": MEMO, "state": "submitted",
                                                 "document_class": "memo", "revise": False}]}  # fmt: skip
        if op == "envelope" and args["job"] not in (*JOBS, MEMO):
            return {"ok": False, "error": "not_queued"}
        if op == "envelope":
            self.job = str(args["job"])
            klass = JOBS[self.job][0] if self.job in JOBS else "memo"
            job = {"job_id": self.job, "matter_id": "m-7", "matter_number": "M-7", "document_class": klass}
            words = f"please draft it for our client {PLANTED}"
            return {"ok": True, "job": {**job, "requester": "a@firm.example", "request_text": words}}
        if op == "pull_matter" and self.job == self.crash:
            raise KeyError("a defect in today's code")
        if op == "pull_matter":
            (Path(args["dest"]) / f"{PLANTED} intake.pdf").write_bytes(b"%PDF fake")
            return {"ok": True, "files": 1}
        if op == "library" and "whose" not in args:  # a rehearsal's replay: the base it was rehearsed on, unchanged
            (Path(args["base_dir"]) / "rehearsal-base.docx").write_bytes(self.base_bytes)
            return {"ok": True, "base": 1, "examples": 0}
        if op == "voice" and not args["whose"]:  # a rehearsal's replay: the firm's own voice
            return {"ok": True, "finals": 0, "codes": []}
        if op == "rules" and "whose" not in args:  # a rehearsal's replay: the firm-wide rules, as the seat holds them
            Path(args["dest"]).write_text("Use the firm's caption.")
            return {"ok": True, "rules": True}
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
    _rehearse(tmp, home / "rehearsal-1")
    (tmp / "fake.py").unlink()  # no agent from here on: a replay that ran one would fail
    logs = tmp / "ws" / "logs"
    logs.mkdir()
    (logs / f"workrunner-{STOP}-a1.log").write_text(f"WORKRUNNER_END {STOP} needs_firm:served_missing not_read=0\n")
    (logs / f"workrunner-{REACH}-a1.log").write_text(f"WORKRUNNER_END {REACH} delivered not_read=0\n")
    return home


def _rehearse(tmp: Path, out: Path) -> None:
    """A rehearsal of a discovery response on this workspace (rehearse_job): a runner job no seat job is behind."""
    src = tmp / "rehearsal-src"
    src.mkdir()
    (src / "Special Interrogatories.pdf").write_bytes(b"%PDF fake")
    (tmp / "rehearsal-base.docx").write_bytes(b"PK base")
    (tmp / "rehearsal-rules.txt").write_text("Use the firm's caption.")
    argv = ["--src", str(src), "--base", str(tmp / "rehearsal-base.docx"), "--rules", str(tmp / "rehearsal-rules.txt"),
            "--ask", f"responses for {PLANTED}", "--matter", "M-9", "--out", str(out), "--state", str(out / "state"),
            "--worker-cmd", f"{sys.executable} {tmp / 'fake.py'} {tmp}"]  # fmt: skip
    os.environ["FAKE_MODE"] = "ok"
    try:
        assert rehearse_job.run_job(rehearse_job.build_parser().parse_args(argv))["ending"]["state"] == "finished"
    finally:
        del os.environ["FAKE_MODE"]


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
    enabled = ["discovery_response", "mediation_brief", "memo", "depo_outline", "fake_paid_kind"]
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
    assert responses["by_source"] == {
        "workspace_home": {"replayed": 2, "reached_filing": 1, "stopped": 1},
        "runner_only": {"replayed": 1, "reached_filing": 1},
    }, responses
    assert responses["requests_found"] == {"workspace_home": 2, "runner_only": 1}  # the seat's two: homes here
    assert responses["stopped_by_code"] == {"needs_firm:served_missing": 1}
    assert responses["verdict"] == "stopped" and responses["hand_work_known"] == 1
    by_job = {r["job"]: r for r in responses["replays"]}
    assert by_job[REACH]["outcome"] == "reached_filing" and by_job[STOP]["code"] == "needs_firm:served_missing"
    assert by_job[REACH]["served"].get("no_saved_answer", 0) == 0 and sum(by_job[REACH]["served"].values()) >= 2
    assert report["found"]["seat_listing"] == "read" and report["found"]["seat_kept"] == 4  # the stranger dropped
    brief = report["kinds"]["mediation_brief"]
    assert brief["counts"] == {"replayed": 1, "crashed": 1} and brief["verdict"] == "crashed"
    ((what, n),) = brief["crashed_by"].items()
    assert n == 1 and what.startswith("KeyError at test_readiness_sweep.py:")


def test_a_job_only_the_seat_keeps_is_replayed_on_nothing_saved(swept: tuple[dict[str, Any], Path]) -> None:
    memo = swept[0]["kinds"]["memo"]
    assert memo["requests_found"] == {"seat_envelope": 1} and memo["by_source"]["seat_envelope"]["replayed"] == 1
    assert memo["verdict"] != "reached_filing", memo  # an empty answer: the kind's own checks hold it
    assert memo["replays"][0]["served"].get("stubbed", 0) >= 1


def test_a_kind_nobody_ever_asked_for_says_so(swept: tuple[dict[str, Any], Path]) -> None:
    depo = swept[0]["kinds"]["depo_outline"]
    assert depo["verdict"] == "never_requested" and depo["counts"] == {} and depo["requests_found"] == {}
    assert not readiness_sweep.passed(swept[0])


class NoLedgerSeat(WorkspaceSeat):
    """A seat whose ledgers cannot be read (an audit db that holds none of the lanes' tables)."""

    def __call__(self, op: str, args: dict[str, Any]) -> dict[str, Any]:
        if op == "ledger_jobs":
            return {"ok": False, "error": "no_ledger"}
        return super().__call__(op, args)


def test_a_seat_whose_ledgers_cannot_be_read_leaves_the_gap_unknown_not_never(tmp_path: Path) -> None:
    """never_requested rests on the seat's own record of every job it ran, its ledgers: unread, the gap is unknown,
    however the queue listing went."""
    w = _where(tmp_path)
    report = readiness_sweep.run(w, NoLedgerSeat(layout=False), tmp_path / "out", kinds=["depo_outline"])
    assert report["found"]["seat_listing"] == "no_layout"
    assert report["found"]["seat_ledger"] == "unreadable:no_ledger"
    assert report["kinds"]["depo_outline"]["verdict"] == "no_saved_requests"
    listed = readiness_sweep.run(w, NoLedgerSeat(), tmp_path / "out2", kinds=["depo_outline"])
    assert listed["found"]["seat_listing"] == "read"
    assert listed["kinds"]["depo_outline"]["verdict"] == "no_saved_requests"


def test_a_runner_kind_is_mapped_to_its_seat_class_in_one_place() -> None:
    of = readiness_finder.enabled_kind_of
    assert of("discovery_responses", {}) == "discovery_response"
    assert of("discovery_responses", {"revise": True}) == "revise_discovery_response"
    assert of("legal_memo", {}) == "memo" and of("medical_chronology", {"update": True}) == "revise_medical_chronology"
    assert of("work_order", {}) is None  # the planner: no switched-on kind of its own, counted apart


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
    assert g["firm_files"] == {"library": {"state": "read", "base": 1, "examples": 0}}  # the firm-wide read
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
    saved, _ = readiness_finder.saved_requests(tmp / "ws" / "workrunner", tmp / "ws" / "cases", tmp / "ws" / "logs")
    picked = [s for s in readiness_finder.chosen(saved, "discovery_response", 1) if s.source == "workspace_home"]
    assert [s.job_id for s in picked] == [STOP] and picked[0].hand_work  # the newest is not it: hand work first


def test_a_saved_miss_case_is_hand_work_and_its_job_copy_is_replayable(tmp_path: Path) -> None:
    import shutil

    home = _record(tmp_path)
    case = tmp_path / "ws" / "cases" / "drafting" / REACH
    case.mkdir(parents=True)
    (case / "miss.json").write_text(json.dumps({"lane": "drafting", "job": REACH, "code": "x"}))
    shutil.move(str(home / REACH), str(case / "job"))
    saved, _ = readiness_finder.saved_requests(home, tmp_path / "ws" / "cases", tmp_path / "ws" / "logs")
    by_job = {s.job_id: s for s in saved}
    got = by_job[REACH]
    assert got.hand_work and got.kind == "discovery_response" and got.home is not None and got.home.name == "job"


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


def test_the_seats_listing_reads_queues_and_job_dirs_and_returns_codes_only(tmp_path: Path) -> None:
    """The seat-side script of ``kept_jobs`` (seat_kept.py), run here on a fake run dir: a queued envelope, a
    job dir's kept one, the same job in both (listed once, the queue's), and a file that is no envelope."""
    import subprocess

    from workrunner_adapters.seat_kept import KEPT_SCRIPT

    queue, jobs = tmp_path / "drafting-queue", tmp_path / "drafting-jobs"
    for job, where in (("01JQUEUED", queue / "01JQUEUED.json"), ("01JKEPT", jobs / "01JKEPT" / "envelope.json"),
                       ("01JBOTH", queue / "01JBOTH.json"), ("01JBOTH", jobs / "01JBOTH" / "envelope.json")):  # fmt: skip
        where.parent.mkdir(parents=True, exist_ok=True)
        env = {"job_id": job, "document_class": "memo", "request_text": PLANTED, "revise": {"folder_id": "f"}}
        where.write_text(json.dumps(env))
    (queue / "notes.txt").write_text(PLANTED)
    argv = [sys.executable, "-I", "-c", KEPT_SCRIPT, json.dumps([["0", str(queue), str(jobs)]])]
    done = subprocess.run(argv, capture_output=True, text=True, check=True)  # noqa: S603 - this repo's own script
    assert PLANTED not in done.stdout
    got = seat_calls.RealSeat._payload(done.stdout.encode())
    assert sorted((j["job"], j["from"]) for j in got["jobs"]) == [
        ("01JBOTH", "queue"), ("01JKEPT", "job_dir"), ("01JQUEUED", "queue")
    ]  # fmt: skip
    assert all(j["revise"] is True and j["document_class"] == "memo" for j in got["jobs"])
