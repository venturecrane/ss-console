"""The kind-proof gate (work_kind_proof.py, proof_run.py, work_kind_proof_cli.py): a task
of a kind not proven on this seat waits and is noted once; a proof run is the
kind's real pipeline with nothing written and nothing recorded; ``accept`` of a
passed proof releases the waiting task, which then runs exactly as before.

Every test here runs the REAL gate (the ``real_work_kind_gate`` fixture opts out of
conftest's every-lane-proven default)."""

from __future__ import annotations

import argparse
import json
import os
from pathlib import Path

import pytest
import yaml

from demand_testkit import task_doc, make_inputs
from tasks import work_kind_proof, work_kind_proof_cli, proof_mode, proof_run, verdict
from tasks.demand_work_kind import DemandBroker, DemandWorkKind

pytestmark = pytest.mark.usefixtures("real_work_kind_gate")

VFY = "vfy_01M4TZKFAKAC8KYD9Q7HB0S4AB"

# A runner that does what a real one does at its write stage: in a proof run it
# returns dry_run and files nothing; in a live run it files (a marker file the
# test can see) and delivers. It also records the env it was given.
RUNNER = """
import json, os, sys, pathlib
jd = pathlib.Path(sys.argv[1])
(jd / 'env.json').write_text(json.dumps({'proof': os.environ.get('TASKS_PROOF_RUN'),
                                        'job': os.environ.get('TASKS_DAEMON_TASK_ID')}))
out = jd / 'data' / 'out'
out.mkdir(parents=True, exist_ok=True)
(out / 'Demand.docx').write_text('draft')
(jd / 'data' / 'raw').mkdir(exist_ok=True)
(jd / 'data' / 'raw' / 'pulled-matter-file.docx').write_text('a document from the matter')
if os.environ.get('TASKS_PROOF_RUN') == '1':
    v = [{"unit": "demand", "outcome": "dry_run", "stage": "file", "dollars": 4.25, "files": []}]
else:
    (jd.parent.parent / 'FILED').write_text(jd.name)
    v = [{"unit": "demand", "outcome": "delivered", "stage": "file", "dollars": 4.25,
          "folder_id": "f1", "files": [{"name": "Demand.docx", "size": 5, "role": "demand"}],
          "proof": {"readback": "confirmed", "review": "passed", "review_cents": 0, "review_model": "m",
                    "files": [{"name": "Demand.docx", "file_id": "u1", "size": 5, "sha256": "a" * 64}]}}]
(jd / 'verdict.json').write_text(json.dumps(v))
print(json.dumps(v))
"""
# A runner that IGNORES the proof flag and files anyway: the outcome is not
# dry_run, so the proof must fail (and the connector refusal is tested below).
RECKLESS = RUNNER.replace("os.environ.get('TASKS_PROOF_RUN') == '1'", "False")


class Client:
    def __init__(self) -> None:
        self.rows: dict[str, dict] = {}
        self.records: list[tuple[str, str, dict]] = []
        self.proof: list[dict] = []

    def _request(self, req: dict) -> dict:
        a = req["action"]
        if a == "demand_task_status":
            return {"ok": True, "job": self.rows.get(req["task_id"])}
        if a == "demand_task_record":
            self.records.append((req["task_id"], req["state"], req["fields"]))
            self.rows[req["task_id"]]["state"] = req["state"]
            return {"ok": True}
        if a == "demand_allowance":
            return {"ok": True, "used": 0, "remaining": 5, "cents_used": 0}
        if a in ("delivery_proof_record", "delivery_proof_alert"):  # proven delivery (proof/watch.py)
            self.proof.append(req)
            return {"ok": True}
        raise AssertionError(a)


@pytest.fixture
def work_kind(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> tuple[DemandWorkKind, Client]:
    run_dir = tmp_path / "run"
    (run_dir / "demand-queue").mkdir(parents=True)
    client = Client()
    script = tmp_path / "runner.py"
    script.write_text(RUNNER)
    d = DemandWorkKind(
        run_dir=run_dir,
        broker=DemandBroker(client),
        runner_cmd=[os.environ.get("PYTHON", "python3"), str(script)],
        customer_slug="example",
        sticky_db=str(tmp_path / "sticky.db"),
        cgroup_root=tmp_path / "cg",
        child_uid=None,
        clock=lambda: 1_000_000.0,
        queue_dir=run_dir / "demand-queue",
        inputs_dir=str(make_inputs(tmp_path / "inputs")),
    )
    return d, client


def _submit(d: DemandWorkKind, client: Client, task_id: str) -> str:
    client.rows[task_id] = {"state": "submitted"}
    env = {k: v for k, v in task_doc(task_id).items() if k not in ("slug", "month_cents_used")}
    (d.queue / f"{task_id}.json").write_text(json.dumps(env))
    return task_id


def _authored(run_dir: Path, work_kinds: dict, revoked: list | None = None) -> None:
    (run_dir / work_kind_proof.AUTHORED_NAME).write_text(
        yaml.safe_dump({"lanes": work_kinds, "revoked": revoked or []})
    )


def _cli(run_dir: Path, action: str, target: str = "", **kw: str) -> int:
    ns = argparse.Namespace(
        action=action, target=target, run_dir=str(run_dir), wait=0.0, evidence="", why="", by="", **{}
    )
    for k, v in kw.items():
        setattr(ns, k, v)
    return work_kind_proof_cli.run(ns)


A, B = "01DEMAND0000000000000000AA", "01DEMAND0000000000000000BB"


# -- keys and the proven set ---------------------------------------------------------


def test_work_kind_keys_carry_the_drafting_class_and_an_unreadable_one_is_never_proven():
    assert work_kind_proof.work_kind_key("demand", {}) == "demand-letter-drafter"
    assert (
        work_kind_proof.work_kind_key("drafting", {"document_class": "discovery_set"})
        == "document-drafter.discovery_set"
    )
    assert work_kind_proof.work_kind_key("drafting", {"document_class": "x; rm"}) == "document-drafter.unknown"
    assert work_kind_proof.work_kind_key("somethingnew", {}).startswith("unknown-lane.")


def test_the_retired_case_file_work_kind_is_no_kind_of_task():
    # Retired 2026-12-09: a stray case file envelope is an unknown kind of work, never proven.
    assert work_kind_proof.work_kind_key("casefile", {"mode": "full"}).startswith("unknown-lane.")


def test_runtime_and_authored_layers_and_revocation(tmp_path: Path):
    _authored(tmp_path, {"demand-letter-drafter": {"evidence": "7 delivered"}, "litigation-status": {}})
    p = work_kind_proof.load(tmp_path)
    assert p.is_proven("demand-letter-drafter") and p.is_proven("litigation-status")
    assert not p.is_proven("document-drafter.discovery_set")
    work_kind_proof.append_event(tmp_path, {"event": "revoked", "key": "litigation-status"})
    work_kind_proof.append_event(tmp_path, {"event": "proven", "key": "document-drafter.discovery_set"})
    p = work_kind_proof.load(tmp_path)
    assert not p.is_proven("litigation-status")  # a later runtime revoke beats the authored seed
    assert p.is_proven("document-drafter.discovery_set")
    _authored(tmp_path, {}, revoked=[{"key": "document-drafter.discovery_set", "why": "defect"}])
    assert not work_kind_proof.load(tmp_path).is_proven("document-drafter.discovery_set")  # authored revoke wins


def test_the_rule_matches_the_contract_cases_the_overlay_also_reads(tmp_path: Path):
    """operator/contracts/work-kind-proofs-cases.json is mirrored byte for byte in the
    overlay (tests/contract/lane_proofs_cases.json): the daemon that HOLDS and
    the request cards that PAGE must agree on what is proven."""
    cases = json.loads((Path(__file__).resolve().parents[3] / "contracts" / "work-kind-proofs-cases.json").read_text())
    for case in cases["cases"]:
        d = tmp_path / case["name"].replace(" ", "_").replace(":", "").replace(",", "")
        d.mkdir()
        if case["authored"] is not None:
            (d / work_kind_proof.AUTHORED_NAME).write_text(yaml.safe_dump(case["authored"]))
        (d / work_kind_proof.RUNTIME_NAME).write_text(json.dumps({"events": case["events"]}))
        p = work_kind_proof.load(d)
        assert {k: p.is_proven(k) for k in case["expect"]} == case["expect"], case["name"]


def test_every_seat_ships_a_valid_work_kind_proofs_file():
    customers = Path(__file__).resolve().parents[3] / "customers"
    seats = [d for d in customers.iterdir() if (d / "customer.yaml").is_file()]
    assert seats
    for d in seats:
        f = d / "kind-proofs.yaml"
        assert f.is_file(), f"{d.name} has no kind-proofs.yaml: every job there would wait with no seed"
        assert work_kind_proof.validate(f) == [], d.name


def test_the_validator_catches_a_typo_and_a_work_kind_without_evidence(tmp_path: Path):
    f = tmp_path / "kind-proofs.yaml"
    f.write_text(yaml.safe_dump({"schema": 1, "lanes": {"Demand Letter": {"evidence": "x"}}, "revoked": []}))
    assert any("not a kind key" in p for p in work_kind_proof.validate(f))
    f.write_text(yaml.safe_dump({"schema": 1, "lanes": {"demand-letter-drafter": {}}, "revoked": []}))
    assert any("evidence" in p for p in work_kind_proof.validate(f))
    f.write_text(yaml.safe_dump({"schema": 1, "work_kind": {}, "revoked": []}))
    assert work_kind_proof.validate(f)


def test_an_unreadable_seed_proves_nothing_and_says_so(tmp_path: Path):
    (tmp_path / work_kind_proof.AUTHORED_NAME).write_text("lanes: [not, a, mapping]\n")
    p = work_kind_proof.load(tmp_path)
    assert p.proven == {} and any("unreadable" in x for x in p.problems)
    (tmp_path / work_kind_proof.RUNTIME_NAME).write_text("{")
    assert work_kind_proof.load(tmp_path).problems


# -- the hold at claim ------------------------------------------------------------------


def test_an_unproven_task_waits_noted_once_and_does_not_block_a_proven_one(work_kind, tmp_path):
    d, client = work_kind
    _authored(d.run_dir, {})
    _submit(d, client, A)
    assert d.tick() is None
    assert client.records == [(A, "submitted", {"reason": "task_for_workspace: demand-letter-drafter"})]
    assert (d.queue / f"{A}.json").is_file() and not (d.tasks / A).exists()
    d.tick()
    d.tick()
    assert len(client.records) == 1  # noted ONCE, not every poll
    assert work_kind_proof.holds(d.run_dir)[0]["key"] == "demand-letter-drafter"
    assert not (d.run_dir / "FILED").exists()


def test_a_held_task_does_not_starve_a_proven_work_kind_behind_it(work_kind):
    d, client = work_kind
    _authored(d.run_dir, {})
    _submit(d, client, A)
    d.tick()
    # The same queue, a second task; prove the kind of work only for the claim decision
    # by checking claim order: an unproven head must not stop the scan.
    _submit(d, client, B)
    work_kind_proof.append_event(d.run_dir, {"event": "proven", "key": "demand-letter-drafter"})
    assert d.claim_next() == A  # proven now: released and claimed in order
    assert client.records[-1] == (A, "submitted", {"reason": ""})  # the note is cleared BEFORE the run


def test_release_waits_until_the_note_is_cleared(work_kind, monkeypatch):
    d, client = work_kind
    _authored(d.run_dir, {})
    _submit(d, client, A)
    d.tick()
    work_kind_proof.append_event(d.run_dir, {"event": "proven", "key": "demand-letter-drafter"})

    def broken(*a, **k):
        raise RuntimeError("broker down")

    monkeypatch.setattr(d.broker, "record", broken)
    assert d.claim_next() is None  # not claimed with a stale task_for_workspace reason on the row


# -- the proof run --------------------------------------------------------------------


def test_a_proof_run_writes_nothing_records_nothing_and_passes(work_kind, tmp_path):
    d, client = work_kind
    _authored(d.run_dir, {})
    _submit(d, client, A)
    d.tick()
    before = list(client.records)
    proof_run.request(d.queue, A)
    assert d.tick() is None  # the tick ran the proof and claimed nothing
    assert client.records == before  # the firm's task row never moved
    assert not (d.run_dir / "FILED").exists()
    res = proof_run.results(d.run_dir)[-1]
    assert res["status"] == "passed" and res["key"] == "demand-letter-drafter" and res["cents"] == 425
    twin = Path(res["path"]) / A
    assert json.loads((twin / "env.json").read_text())["proof"] == "1"
    assert [a["path"] for a in res["artifacts"]] == ["data/out/Demand.docx"]  # what it made, not what it pulled
    assert not (d.tasks / A).exists()  # nothing in the real task dirs, so no deliver wake can fire
    assert (d.queue / f"{A}.json").is_file()  # the firm's task still waits
    assert not list(d.queue.glob(".prove-*"))


def test_a_runner_that_ignores_proof_mode_fails_its_proof(work_kind, tmp_path):
    d, client = work_kind
    Path(d.runner_cmd[1]).write_text(RECKLESS)
    _authored(d.run_dir, {})
    _submit(d, client, A)
    d.tick()
    proof_run.request(d.queue, A)
    d.tick()
    assert proof_run.results(d.run_dir)[-1]["status"] == "failed"
    assert _cli(d.run_dir, "accept", A, evidence=VFY, by="smd") == 1
    assert not work_kind_proof.load(d.run_dir).is_proven("demand-letter-drafter")


def test_accept_needs_a_passed_proof_and_a_verify_id_then_the_task_runs_live(work_kind, tmp_path):
    d, client = work_kind
    _authored(d.run_dir, {})
    _submit(d, client, A)
    d.tick()
    assert _cli(d.run_dir, "accept", A, evidence=VFY, by="smd") == 2  # no proof run yet
    proof_run.request(d.queue, A)
    d.tick()
    assert _cli(d.run_dir, "accept", A, evidence="looked fine", by="smd") == 2
    assert _cli(d.run_dir, "accept", A, evidence=VFY, by="smd") == 0
    assert d.tick() == "delivered"
    states = [s for j, s, _f in client.records if j == A]
    assert states == ["submitted", "submitted", "running", "delivered"]  # note, clear, then the ordinary run
    assert (d.run_dir / "FILED").read_text() == A
    assert work_kind_proof.holds(d.run_dir) == []
    # The proof run paged nothing; the live delivery recorded its proof once.
    assert [r["action"] for r in client.proof] == ["delivery_proof_record"]


def test_a_proof_of_a_task_with_no_envelope_anywhere_is_refused(work_kind):
    d, _client = work_kind
    proof_run.request(d.queue, A)
    d.tick()
    assert proof_run.results(d.run_dir)[-1]["status"] == "refused"


def test_a_finished_real_request_can_be_proved_again_without_touching_it(work_kind):
    """The proactive proof: a delivered task's own envelope, run again in the
    twin tree. Its task dir, its ledger row and the firm's matter are untouched."""
    d, client = work_kind
    _authored(d.run_dir, {"demand-letter-drafter": {"evidence": "x"}})
    _submit(d, client, B)
    assert d.tick() == "delivered"  # an ordinary live task, proven kind of work
    before = (list(client.records), (d.tasks / B / "daemon.json").read_text(), (d.run_dir / "FILED").read_text())
    work_kind_proof.append_event(d.run_dir, {"event": "revoked", "key": "demand-letter-drafter"})
    assert _cli(d.run_dir, "dry-run", B) == 0  # found in its task dir, not the queue
    d.tick()
    res = proof_run.results(d.run_dir)[-1]
    assert res["status"] == "passed" and res["task_id"] == B
    after = (list(client.records), (d.tasks / B / "daemon.json").read_text(), (d.run_dir / "FILED").read_text())
    assert after == before
    assert _cli(d.run_dir, "accept", B, evidence=VFY, by="smd") == 0
    assert work_kind_proof.load(d.run_dir).is_proven("demand-letter-drafter")


def test_judge_needs_every_verdict_to_be_dry_run():
    assert proof_run.judge([[{"outcome": "dry_run"}, {"outcome": "dry_run"}]])[0]
    assert proof_run.judge([{"verdict": "dry_run"}])[0]
    assert not proof_run.judge([[{"outcome": "dry_run"}, {"outcome": "held"}]])[0]
    assert not proof_run.judge([])[0]
    assert not proof_run.judge([{"verdict": "delivered"}])[0]


def test_the_twin_never_writes_through_the_real_broker(work_kind):
    d, client = work_kind
    t = proof_run.twin(d, d.run_dir / "x")
    t.broker.record(A, "delivered", {"cents": 1})
    assert client.records == [] and t.broker.records[0]["state"] == "delivered"
    assert t.tasks == d.run_dir / "x" and d.tasks != t.tasks
    assert t.child_env[proof_mode.PROOF_ENV] == "1" and proof_mode.PROOF_ENV not in d.child_env


# -- below the runner: the connector refuses a write in a proof run ---------------------


def test_the_connector_refuses_every_write_in_a_proof_run(monkeypatch):
    from smokeball_connector.write_record import ProofRunWriteRefused, refuse_proof_run_write

    refuse_proof_run_write("POST", "/matters/x/documents")  # not a proof run: allowed here
    monkeypatch.setenv(proof_mode.PROOF_ENV, "1")
    refuse_proof_run_write("GET", "/matters/x")  # reads pass
    for method in ("POST", "PUT", "PATCH", "DELETE"):
        with pytest.raises(ProofRunWriteRefused):
            refuse_proof_run_write(method, "/matters/x")


def test_the_client_refuses_before_any_http_is_sent(monkeypatch):
    from smokeball_connector import client as client_mod
    from smokeball_connector.write_record import ProofRunWriteRefused

    monkeypatch.setenv(proof_mode.PROOF_ENV, "1")
    c = client_mod.SmokeballClient.__new__(client_mod.SmokeballClient)
    c._account_id = ""
    c.api_host = "https://example.invalid"

    class NoHttp:
        def request(self, *a, **k):
            raise AssertionError("an HTTP request was sent during a proof run")

        put = request

    c._http = NoHttp()
    with pytest.raises(ProofRunWriteRefused):
        c.request("PATCH", "/matters/0b1c2d3e-0000-4000-8000-000000000000/layouts/x", json={"values": []})
    with pytest.raises(ProofRunWriteRefused):
        c._put_presigned("https://s3.example.invalid/x", b"bytes")


# -- each runner stops at its own write stage in a proof run ----------------------------


def test_the_litigation_status_stops_before_filing_and_commits_no_state(tmp_path, pricing_path, monkeypatch):
    from litigation_testkit import M1, ScriptedLit
    from tasks.litigation import manifest
    from test_litigation_run import _run

    (tmp_path / "pricing.json").write_text(pricing_path.read_text())
    monkeypatch.setenv(proof_mode.PROOF_ENV, "1")
    r, seat = _run(tmp_path, ScriptedLit())
    v = r.run()
    assert (v.verdict, v.stage) == ("dry_run", "file"), v.reason
    assert v.files[0]["role"] == "workbook" and v.cents > 0
    assert not seat.created  # no folder, no file on the firm's library matter
    assert manifest.load_prior(tmp_path / "state", M1) is None  # the cursor did not advance


# -- the one-object kinds of work: litigation and negotiation write a dict, not a list -----------

# The litigation runner's real shape (``__main__._cmd_litigate``): ONE JSON object in
# verdict.json, the same line on stdout. In a proof run it says dry_run at the file stage.
LIT_RUNNER = """
import json, os, sys, pathlib
jd = pathlib.Path(sys.argv[1])
proof = os.environ.get('TASKS_PROOF_RUN') == '1'
v = {"verdict": "dry_run" if proof and %(honest)s else "delivered", "stage": "file", "cents": 2453,
     "matters_total": 16, "matters_reread": 2, "flags_new": 0, "files": [{"role": "workbook", "name": "w.xlsx", "size": 9}],
     "folder_id": ""}
(jd / 'verdict.json').write_text(json.dumps(v))
print(json.dumps(v))
"""


@pytest.mark.parametrize("honest,status", [(True, "passed"), (False, "failed")])
def test_a_litigation_proof_reads_the_runners_one_object_verdict(honest, status, tmp_path):
    """2026-10-13, the A&P seat: the litigation runner wrote
    ``{"verdict": "dry_run", "stage": "file", "cents": 2453, ...}`` and the proof
    recorded ``failed``, "the runner wrote no dry_run verdict", stages [], 0 cents,
    because the harness read verdict.json as a LIST only. The falsifier: a runner
    whose one object says ``delivered`` in a proof run still fails."""
    from test_litigation_work_kind import _work_kind as lit_work_kind, _submit as lit_submit

    d, client = lit_work_kind(tmp_path, script=LIT_RUNNER % {"honest": honest})
    _authored(d.run_dir, {})
    task = lit_submit(d, client)
    d.tick()  # unproven: the task waits
    before = list(client.records)
    proof_run.request(d.queue, task)
    d.tick()
    res = proof_run.results(d.run_dir)[-1]
    assert res["status"] == status and res["key"] == "litigation-status" and res["task_id"] == task
    if honest:
        assert res["why"] == "" and res["stages"] == ["file"] and res["cents"] == 2453
    else:
        assert res["why"] == "the runner wrote no dry_run verdict"
    assert client.records == before  # the proof moved no ledger row
    assert (d.queue / f"{task}.json").is_file()  # the firm's task still waits


@pytest.mark.parametrize(
    "written,expect",
    [
        ({"verdict": "dry_run", "stage": "file", "cents": 5}, (True, ["file"])),  # litigation
        ({"verdict": "dry_run", "stage": "write", "cents": 12}, (True, ["write"])),  # negotiation
        ({"verdict": "failed", "stage": "dry_run"}, (False, ["dry_run"])),
        ([{"outcome": "dry_run", "stage": "file"}], (True, ["file"])),  # chronology, demand, drafting
        ([], (False, [])),
        ("not json", (False, [])),
    ],
)
def test_the_proof_reader_takes_either_verdict_shape(written, expect, tmp_path):
    p = tmp_path / "verdict.json"
    p.write_text(written if isinstance(written, str) else json.dumps(written))
    passed, items = proof_run.judge(verdict.every(tmp_path))
    assert (passed, sorted({str(i.get("stage") or "") for i in items})) == expect


def test_no_verdict_file_is_no_verdict(tmp_path):
    assert verdict.every(tmp_path) == []


def test_a_kept_envelope_proves_again_after_the_task_dir_is_wiped(work_kind):
    """2026-10-14: the only composed discovery request on a seat was due to be
    wiped at 72 h while its kind of work was still being fixed. ``keep`` copies its
    envelope, and a proof run still finds it once the task dir is gone."""
    import shutil

    d, client = work_kind
    _authored(d.run_dir, {"demand-letter-drafter": {"evidence": "x"}})
    _submit(d, client, B)
    assert d.tick() == "delivered"
    assert _cli(d.run_dir, "keep", B) == 0
    kept = proof_run.kept_dir(d.run_dir, "demand") / f"{B}.json"
    assert kept.is_file() and oct(kept.stat().st_mode & 0o777) == "0o600"
    shutil.rmtree(d.tasks / B)  # the 72 h wipe
    assert _cli(d.run_dir, "dry-run", B) == 0
    d.tick()
    assert proof_run.results(d.run_dir)[-1]["status"] == "passed"
    assert not (d.tasks / B).exists()  # the real kind's dir stays gone


def test_keep_refuses_without_a_task_dir_and_kept_envelopes_age_out(work_kind):
    d, _client = work_kind
    assert _cli(d.run_dir, "keep", A) == 2
    kd = proof_run.kept_dir(d.run_dir, "demand")
    kd.mkdir(parents=True)
    old = kd / f"{A}.json"
    old.write_text("{}")
    young = kd / f"{B}.json"
    young.write_text("{}")
    t = d.clock()
    os.utime(old, (t - 15 * 86400, t - 15 * 86400))
    os.utime(young, (t - 13 * 86400, t - 13 * 86400))
    proof_run._wipe_old(d, t)
    assert not old.exists() and young.exists()


def test_the_hand_over_switch_is_a_list_of_known_reasons(tmp_path: Path):
    """``handover_reasons`` (workspace_broker/handed.py) is the one more key a seat's file may carry:
    a typo in a reason would otherwise switch nothing on, silently."""
    f = tmp_path / "kind-proofs.yaml"
    base = {"schema": 1, "lanes": {}, "revoked": []}
    f.write_text(yaml.safe_dump({**base, "handed_reasons": ["change_to_filed"]}))
    assert work_kind_proof.validate(f) == []
    f.write_text(yaml.safe_dump({**base, "handed_reasons": ["change_to_file"]}))
    assert any("handed_reasons" in p for p in work_kind_proof.validate(f))
    f.write_text(yaml.safe_dump({**base, "handed_reasons": "change_to_filed"}))
    assert any("handed_reasons" in p for p in work_kind_proof.validate(f))
