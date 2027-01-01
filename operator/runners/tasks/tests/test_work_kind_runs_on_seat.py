"""One rule for which kinds still run a child on the seat (``work_kind_proof.runs_on_seat``): the ``jobs``
command a kind's child would run must be one this build registers. The seat's own drafting, demand and
records runs went 2026-12-12 and its negotiation run 2026-12-14, so their tasks wait for the firm's
workspace, a proven key and a proof run included; litigation and a library setup still run here."""

from __future__ import annotations

import json
from types import SimpleNamespace

import pytest

from tasks import (
    daemon,
    demand_work_kind,
    drafting_work_kind,
    work_kind_proof,
    library_setup_work_kind,
    litigation_work_kind,
    negotiation_work_kind,
    proof_run,
)


def _work_kind(cmd: list[str], **kw) -> SimpleNamespace:
    ns = SimpleNamespace(runner_cmd=cmd, **kw)
    ns.child_verb = lambda env: daemon.Daemon.child_verb(ns, env)  # type: ignore[arg-type]
    return ns


@pytest.mark.parametrize(
    "cmd",
    [
        drafting_work_kind.drafting_runner_cmd(),
        demand_work_kind.demand_runner_cmd(),
        negotiation_work_kind.negotiation_runner_cmd(),
    ],
    ids=["drafting", "demand", "negotiation"],
)
def test_a_work_kind_whose_seat_command_is_gone_runs_nothing_on_the_seat(cmd):
    assert cmd[cmd.index(daemon.RUNNER_BIN) + 1] not in work_kind_proof.seat_verbs()
    assert work_kind_proof.runs_on_seat(_work_kind(cmd), {}) is False


def test_the_litigation_work_kind_still_runs_on_the_seat():
    assert work_kind_proof.runs_on_seat(_work_kind(litigation_work_kind.litigation_runner_cmd()), {}) is True


def test_a_work_kind_that_says_it_runs_no_child_runs_none_whatever_its_command():
    """The chronology kind's own flag still wins (``MedchronWorkKind.RUNS_ON_SEAT``)."""
    work_kind = _work_kind(litigation_work_kind.litigation_runner_cmd(), RUNS_ON_SEAT=False)
    assert work_kind_proof.runs_on_seat(work_kind, {}) is False


def test_a_library_setup_task_runs_its_own_child_on_the_drafting_work_kind():
    work_kind = object.__new__(drafting_work_kind.DraftingWorkKind)
    work_kind.runner_cmd = drafting_work_kind.drafting_runner_cmd()
    assert work_kind.child_verb({"kind": library_setup_work_kind.KIND}) == library_setup_work_kind.CHILD
    assert work_kind_proof.runs_on_seat(work_kind, {"kind": library_setup_work_kind.KIND}) is True
    assert work_kind_proof.runs_on_seat(work_kind, {"kind": "memo"}) is False


def test_a_stand_in_runner_is_not_judged():
    """A test's child (no ``jobs`` command in the argv) is not the seat's to judge."""
    assert work_kind_proof.runs_on_seat(_work_kind(["python3", "child.py"]), {}) is True


def test_a_proof_run_refuses_a_task_whose_seat_command_is_gone(tmp_path):
    """FALSIFIER: without the check, the proof would start ``tasks negotiate``, which no longer exists."""
    env = tmp_path / "envelope.json"
    env.write_text(json.dumps({"kind": "negotiation-watch"}))
    assert proof_run._runs_on_seat(_work_kind(negotiation_work_kind.negotiation_runner_cmd()), env) is False
    assert proof_run._runs_on_seat(_work_kind(litigation_work_kind.litigation_runner_cmd()), env) is True


# -- a real request of a held kind, end to end through the kind's claim ----------------------------

TASK = "01DEMAND0000000000000000AA"


def _demand_work_kind(tmp_path, client):
    import os

    from demand_testkit import make_inputs
    from test_work_kind_proof import RUNNER

    run_dir = tmp_path / "run"
    (run_dir / "demand-queue").mkdir(parents=True)
    script = tmp_path / "runner.py"
    script.write_text(RUNNER)
    # The seat's own argv shape: the runner's path, then the removed command (the script stands in for it).
    cmd = [os.environ.get("PYTHON", "python3"), str(script), daemon.RUNNER_BIN, "demand"]
    return demand_work_kind.DemandWorkKind(
        run_dir=run_dir,
        broker=demand_work_kind.DemandBroker(client),
        runner_cmd=cmd,
        customer_slug="example",
        sticky_db=str(tmp_path / "sticky.db"),
        cgroup_root=tmp_path / "cg",
        child_uid=None,
        clock=lambda: 1_000_000.0,
        queue_dir=run_dir / "demand-queue",
        inputs_dir=str(make_inputs(tmp_path / "inputs")),
    )


def _submit(d, client, task_id):
    from demand_testkit import task_doc

    client.rows[task_id] = {"state": "submitted"}
    env = {k: v for k, v in task_doc(task_id).items() if k not in ("slug", "month_cents_used")}
    (d.queue / f"{task_id}.json").write_text(json.dumps(env))


def _authored(d, work_kinds, revoked):
    import yaml

    (d.run_dir / work_kind_proof.AUTHORED_NAME).write_text(yaml.safe_dump({"lanes": work_kinds, "revoked": revoked}))


def test_a_request_of_a_kind_the_workspace_takes_waits_for_it_as_before(tmp_path, real_work_kind_gate):
    """The route on main, unchanged: a closed kind (revoked, taken by the workspace) is not claimed, its
    envelope stays in the queue where the workspace's take reads it, and its row carries the kind gate's
    ``task_for_workspace`` note, the note every workspace pickup keys on."""
    from test_work_kind_proof import Client

    client = Client()
    d = _demand_work_kind(tmp_path, client)
    _authored(d, {}, [{"key": "demand-letter-drafter", "taken_by": "workrunner", "why": "closed"}])
    _submit(d, client, TASK)
    assert d.tick() is None
    assert client.records == [(TASK, "submitted", {"reason": "task_for_workspace: demand-letter-drafter"})]
    assert (d.queue / f"{TASK}.json").is_file() and not (d.tasks / TASK).exists()
    assert not (d.run_dir / "FILED").exists()


def test_a_proven_kind_with_no_seat_run_is_held_noted_and_never_started(tmp_path, real_work_kind_gate):
    """FALSIFIER for the rule: proven, the same task was claimed and its child started; now it waits with the
    same note, and the hold says nothing takes it rather than that the kind of work is unproven."""
    from test_work_kind_proof import Client

    client = Client()
    d = _demand_work_kind(tmp_path, client)
    _authored(d, {"demand-letter-drafter": {"evidence": "7 delivered"}}, [])
    _submit(d, client, TASK)
    assert d.tick() is None
    assert client.records == [(TASK, "submitted", {"reason": "task_for_workspace: demand-letter-drafter"})]
    assert (d.queue / f"{TASK}.json").is_file() and not (d.tasks / TASK).exists()
    assert not (d.run_dir / "FILED").exists()
    [hold] = work_kind_proof.holds(d.run_dir)
    assert "nothing on the seat or in the workspace takes this queued task" in hold["why"]


def test_the_verb_list_is_the_clis_own_tree():
    """``seat_verbs.VERBS`` names exactly the commands ``jobs`` registers, so a removed command leaves both."""
    from tasks.__main__ import _tree

    assert work_kind_proof.seat_verbs() == frozenset(_tree()[1].choices)
