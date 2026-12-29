"""A queued job nothing takes is paged once, in words that say it needs a hand finish.

What takes a lane is never listed here: ``lane_takers`` (generated) and the lanes' own commands say it, and each
test reads its lanes from them, so a lane that gains or loses a taker moves by itself."""

from __future__ import annotations

import json

import pytest

from jobs import (
    demand_lane,
    drafting_lane,
    job_lanes,
    job_notes,
    lane_proof,
    lane_takers,
    library_setup_lane,
    litigation_lane,
    negotiation_lane,
)
from jobs.proof import watch
from test_lane_proof import Client
from test_lane_runs_on_seat import JOB, _authored, _demand_work_kind, _lane, _submit

COMMANDS = {
    "drafting": drafting_lane.drafting_runner_cmd(),
    "demand": demand_lane.demand_runner_cmd(),
    "negotiation": negotiation_lane.negotiation_runner_cmd(),
    "litigation": litigation_lane.litigation_runner_cmd(),
}
KEY = job_lanes.LANE_SKILL["demand"]


@pytest.fixture
def pages(monkeypatch) -> list[tuple[str, str]]:
    said: list[tuple[str, str]] = []
    monkeypatch.setattr(
        watch, "alert", lambda d, job, code, detail="", unit="", **kw: said.append((code, detail)) or True
    )
    return said


@pytest.fixture
def demand(tmp_path, real_lane_gate):
    client = Client()
    return _demand_work_kind(tmp_path, client), client


@pytest.mark.parametrize("lane", sorted(COMMANDS))
def test_the_table_and_the_work_kinds_own_command_agree(lane):
    key = lane_proof.lane_key(lane, {})
    d = _lane(COMMANDS[lane], LANE=lane)
    assert lane_proof.nothing_takes(d, {}) is lane_takers.nothing_takes(key)
    if key not in lane_takers.WORKSPACE_KEYS:
        assert lane_proof.runs_on_seat(d, {}) is not lane_takers.nothing_takes(key)


@pytest.mark.parametrize("mode", [{}, {"mode": "accept"}])
def test_a_library_setup_task_still_has_its_run(mode):
    d = object.__new__(drafting_lane.DraftingLane)
    d.runner_cmd = COMMANDS["drafting"]
    env = {"kind": library_setup_lane.KIND, **mode}
    assert lane_proof.nothing_takes(d, env) is False
    assert lane_takers.nothing_takes(lane_proof.lane_key("drafting", env)) is False


def test_an_unreadable_switch_file_pages_once_that_the_task_needs_a_hand_finish(demand, pages):
    """The demand lane is not one ``job_notes.LANES`` pages. FALSIFIER: page only that table's and nobody is told."""
    d, client = demand
    assert lane_takers.nothing_takes(KEY) and "demand" not in job_notes.LANES
    (d.run_dir / lane_proof.AUTHORED_NAME).write_text("lanes: [not a map")
    _submit(d, client, JOB)
    for _ in range(3):
        assert d.tick() is None
    [(code, detail)] = pages
    assert code == "job_stopped" and len(detail) <= job_notes.ALERT_MAX
    for words in (
        f"needs a hand finish ({KEY})",
        "the seat's switch file could not be read",
        "this request was not handed to the workspace",
        "repairing the file does not release it",
    ):
        assert words in detail, detail
    assert "proof run" not in detail and "work runner" not in detail
    # The note every pickup keys on is unchanged, and nothing ran.
    assert client.records == [(JOB, "submitted", {"reason": f"lane_unproven: {KEY}"})]
    assert (d.queue / f"{JOB}.json").is_file()


def test_the_longest_key_keeps_every_word_of_the_page():
    """What the broker keeps of an alert is ``ALERT_MAX``: the longest class the declaration holds still says all."""
    proofs = lane_proof.Proofs(problems=["unreadable"])
    longest = max((*job_lanes.LANE_SKILL.values(), "document-drafter.revise_discovery_response"), key=len)
    head = "submitted (waiting): "
    assert "does not release it" in (head + lane_proof.hand_finish_note(longest, proofs))[: job_notes.ALERT_MAX]


@pytest.mark.parametrize("taken_by", ["workrunner", None])
def test_a_closed_kind_nothing_takes_is_never_said_to_be_the_work_runners(demand, pages, taken_by):
    """The seat's file still says ``taken_by: workrunner`` for kinds the workspace no longer runs."""
    d, client = demand
    _authored(d, {}, [{"key": KEY, "why": "the work runner takes it", **({"taken_by": taken_by} if taken_by else {})}])
    _submit(d, client, JOB)
    d.tick()
    [(_code, detail)] = pages
    assert "needs a hand finish" in detail and "nothing on the seat or in the workspace takes" in detail
    assert "work runner" not in detail and "switch file" not in detail


def test_the_same_task_of_a_kind_a_workspace_takes_is_not_paged_as_a_hand_finish(demand, pages, monkeypatch):
    d, client = demand
    monkeypatch.setattr(lane_takers, "WORKSPACE_KEYS", (*lane_takers.WORKSPACE_KEYS, KEY))
    _authored(d, {}, [{"key": KEY, "why": "closed", "taken_by": "workrunner"}])
    _submit(d, client, JOB)
    d.tick()
    assert pages == []  # as before: a lane outside job_notes.LANES that is only waiting is silent


def test_a_task_already_waiting_is_paged_when_its_kind_loses_its_taker(demand, monkeypatch):
    """A job noted while the workspace took its kind; the kind is then switched off."""
    d, client = demand
    said: list[str] = []
    monkeypatch.setattr(watch, "alert", lambda d, job, code, detail="", **kw: said.append(detail) or True)
    _authored(d, {}, [{"key": KEY, "why": "closed", "taken_by": "workrunner"}])
    _submit(d, client, JOB)
    with monkeypatch.context() as m:
        m.setattr(lane_takers, "WORKSPACE_KEYS", (KEY,))
        d.tick()
        assert said == []
    d.tick()
    d.tick()
    assert len(said) == 1 and "needs a hand finish" in said[0]
    [hold] = lane_proof.holds(d.run_dir)
    assert hold["hand_finish"] is True and "needs a hand finish" in hold["why"]
    assert json.loads((d.queue / f"{JOB}.json").read_text())["job_id"] == JOB
