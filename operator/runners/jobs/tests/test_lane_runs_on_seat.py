"""One rule for which lanes still run a child on the seat (``lane_proof.runs_on_seat``): the ``jobs``
command a lane's child would run must be one this build registers. The seat's own drafting, demand and
records runs went 2026-12-12 and its negotiation run 2026-12-14, so their jobs wait for the firm's
workspace, a proven key and a proof run included; litigation and a library setup still run here."""

from __future__ import annotations

import json
from types import SimpleNamespace

import pytest

from jobs import (
    daemon,
    demand_lane,
    drafting_lane,
    lane_proof,
    library_setup_lane,
    litigation_lane,
    negotiation_lane,
    proof_run,
    records_lane,
)


def _lane(cmd: list[str], **kw) -> SimpleNamespace:
    ns = SimpleNamespace(runner_cmd=cmd, **kw)
    ns.child_verb = lambda env: daemon.Daemon.child_verb(ns, env)  # type: ignore[arg-type]
    return ns


@pytest.mark.parametrize(
    "cmd",
    [
        drafting_lane.drafting_runner_cmd(),
        demand_lane.demand_runner_cmd(),
        records_lane.records_runner_cmd(),
        negotiation_lane.negotiation_runner_cmd(),
    ],
    ids=["drafting", "demand", "records", "negotiation"],
)
def test_a_lane_whose_seat_command_is_gone_runs_nothing_on_the_seat(cmd):
    assert cmd[cmd.index(daemon.RUNNER_BIN) + 1] not in lane_proof.seat_verbs()
    assert lane_proof.runs_on_seat(_lane(cmd), {}) is False


def test_the_litigation_lane_still_runs_on_the_seat():
    assert lane_proof.runs_on_seat(_lane(litigation_lane.litigation_runner_cmd()), {}) is True


def test_a_lane_that_says_it_runs_no_child_runs_none_whatever_its_command():
    """The chronology lane's own flag still wins (``MedchronLane.RUNS_ON_SEAT``)."""
    lane = _lane(litigation_lane.litigation_runner_cmd(), RUNS_ON_SEAT=False)
    assert lane_proof.runs_on_seat(lane, {}) is False


def test_a_library_setup_job_runs_its_own_child_on_the_drafting_lane():
    lane = object.__new__(drafting_lane.DraftingLane)
    lane.runner_cmd = drafting_lane.drafting_runner_cmd()
    assert lane.child_verb({"kind": library_setup_lane.KIND}) == library_setup_lane.CHILD
    assert lane_proof.runs_on_seat(lane, {"kind": library_setup_lane.KIND}) is True
    assert lane_proof.runs_on_seat(lane, {"kind": "memo"}) is False


def test_a_stand_in_runner_is_not_judged():
    """A test's child (no ``jobs`` command in the argv) is not the seat's to judge."""
    assert lane_proof.runs_on_seat(_lane(["python3", "child.py"]), {}) is True


def test_a_proof_run_refuses_a_job_whose_seat_command_is_gone(tmp_path):
    """FALSIFIER: without the check, the proof would start ``jobs negotiate``, which no longer exists."""
    env = tmp_path / "envelope.json"
    env.write_text(json.dumps({"kind": "negotiation-watch"}))
    assert proof_run._runs_on_seat(_lane(negotiation_lane.negotiation_runner_cmd()), env) is False
    assert proof_run._runs_on_seat(_lane(litigation_lane.litigation_runner_cmd()), env) is True


# -- a real request of a held kind, end to end through the lane's claim ----------------------------

JOB = "01DEMAND0000000000000000AA"


def _demand_lane(tmp_path, client):
    import os

    from demand_testkit import make_inputs
    from test_lane_proof import RUNNER

    run_dir = tmp_path / "run"
    (run_dir / "demand-queue").mkdir(parents=True)
    script = tmp_path / "runner.py"
    script.write_text(RUNNER)
    # The seat's own argv shape: the runner's path, then the removed command (the script stands in for it).
    cmd = [os.environ.get("PYTHON", "python3"), str(script), daemon.RUNNER_BIN, "demand"]
    return demand_lane.DemandLane(
        run_dir=run_dir,
        broker=demand_lane.DemandBroker(client),
        runner_cmd=cmd,
        customer_slug="example",
        sticky_db=str(tmp_path / "sticky.db"),
        cgroup_root=tmp_path / "cg",
        child_uid=None,
        clock=lambda: 1_000_000.0,
        queue_dir=run_dir / "demand-queue",
        inputs_dir=str(make_inputs(tmp_path / "inputs")),
    )


def _submit(d, client, job_id):
    from demand_testkit import job_doc

    client.rows[job_id] = {"state": "submitted"}
    env = {k: v for k, v in job_doc(job_id).items() if k not in ("slug", "month_cents_used")}
    (d.queue / f"{job_id}.json").write_text(json.dumps(env))


def _authored(d, lanes, revoked):
    import yaml

    (d.run_dir / lane_proof.AUTHORED_NAME).write_text(yaml.safe_dump({"lanes": lanes, "revoked": revoked}))


def test_a_request_of_a_kind_the_workspace_takes_waits_for_it_as_before(tmp_path, real_lane_gate):
    """The route on main, unchanged: a closed kind (revoked, taken by the work runner) is not claimed, its
    envelope stays in the queue where the workspace's take reads it, and its row carries the lane gate's
    ``lane_unproven`` note, the note every workspace pickup keys on."""
    from test_lane_proof import Client

    client = Client()
    d = _demand_lane(tmp_path, client)
    _authored(d, {}, [{"key": "demand-letter-drafter", "taken_by": "workrunner", "why": "closed"}])
    _submit(d, client, JOB)
    assert d.tick() is None
    assert client.records == [(JOB, "submitted", {"reason": "lane_unproven: demand-letter-drafter"})]
    assert (d.queue / f"{JOB}.json").is_file() and not (d.jobs / JOB).exists()
    assert not (d.run_dir / "FILED").exists()


def test_a_proven_kind_with_no_seat_run_is_held_noted_and_never_started(tmp_path, real_lane_gate):
    """FALSIFIER for the rule: proven, the same job was claimed and its child started; now it waits with the
    same note, and the hold says the seat has no run for it rather than that the lane is unproven."""
    from test_lane_proof import Client

    client = Client()
    d = _demand_lane(tmp_path, client)
    _authored(d, {"demand-letter-drafter": {"evidence": "7 delivered"}}, [])
    _submit(d, client, JOB)
    assert d.tick() is None
    assert client.records == [(JOB, "submitted", {"reason": "lane_unproven: demand-letter-drafter"})]
    assert (d.queue / f"{JOB}.json").is_file() and not (d.jobs / JOB).exists()
    assert not (d.run_dir / "FILED").exists()
    [hold] = lane_proof.holds(d.run_dir)
    assert "no run of its own on this seat (jobs demand is removed)" in hold["why"]


def test_the_verb_list_is_the_clis_own_tree():
    """``seat_verbs.VERBS`` names exactly the commands ``jobs`` registers, so a removed command leaves both."""
    from jobs.__main__ import _tree

    assert lane_proof.seat_verbs() == frozenset(_tree()[1].choices)
