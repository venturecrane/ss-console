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
