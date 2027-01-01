"""A queued task nothing takes is paged once, in words that say it needs a hand finish.

What takes a kind is never listed here: ``work_kind_takers`` (generated) and the kinds' own commands say it, and each
test reads its kinds of work from them, so a kind that gains or loses a taker moves by itself."""

from __future__ import annotations

import json

import pytest

from tasks import (
    demand_work_kind,
    drafting_work_kind,
    work_kinds,
    task_notes,
    work_kind_proof,
    work_kind_takers,
    library_setup_work_kind,
    litigation_work_kind,
    negotiation_work_kind,
)
from tasks.proof import watch
from test_work_kind_proof import Client
from test_work_kind_runs_on_seat import TASK, _authored, _demand_work_kind, _work_kind, _submit

COMMANDS = {
    "drafting": drafting_work_kind.drafting_runner_cmd(),
    "demand": demand_work_kind.demand_runner_cmd(),
    "negotiation": negotiation_work_kind.negotiation_runner_cmd(),
    "litigation": litigation_work_kind.litigation_runner_cmd(),
}
KEY = work_kinds.KIND_SKILL["demand"]


@pytest.fixture
def pages(monkeypatch) -> list[tuple[str, str]]:
    said: list[tuple[str, str]] = []
    monkeypatch.setattr(
        watch, "alert", lambda d, task, code, detail="", unit="", **kw: said.append((code, detail)) or True
    )
    return said


@pytest.fixture
def demand(tmp_path, real_work_kind_gate):
    client = Client()
    return _demand_work_kind(tmp_path, client), client


@pytest.mark.parametrize("work_kind", sorted(COMMANDS))
def test_the_table_and_the_work_kinds_own_command_agree(work_kind):
    key = work_kind_proof.work_kind_key(work_kind, {})
    d = _work_kind(COMMANDS[work_kind], WORK_KIND=work_kind)
    assert work_kind_proof.nothing_takes(d, {}) is work_kind_takers.nothing_takes(key)
    if key not in work_kind_takers.WORKSPACE_KEYS:
        assert work_kind_proof.runs_on_seat(d, {}) is not work_kind_takers.nothing_takes(key)


@pytest.mark.parametrize("mode", [{}, {"mode": "accept"}])
def test_a_library_setup_task_still_has_its_run(mode):
    d = object.__new__(drafting_work_kind.DraftingWorkKind)
    d.runner_cmd = COMMANDS["drafting"]
    env = {"kind": library_setup_work_kind.KIND, **mode}
    assert work_kind_proof.nothing_takes(d, env) is False
    assert work_kind_takers.nothing_takes(work_kind_proof.work_kind_key("drafting", env)) is False


def test_an_unreadable_switch_file_pages_once_that_the_task_needs_a_hand_finish(demand, pages):
    """The demand kind is not one ``task_notes.WORK_KINDS`` pages. FALSIFIER: page only that table's and nobody is told."""
    d, client = demand
    assert work_kind_takers.nothing_takes(KEY) and "demand" not in task_notes.WORK_KINDS
    (d.run_dir / work_kind_proof.AUTHORED_NAME).write_text("lanes: [not a map")
    _submit(d, client, TASK)
    for _ in range(3):
        assert d.tick() is None
    [(code, detail)] = pages
    assert code == "task_stopped" and len(detail) <= task_notes.ALERT_MAX
    for words in (
        f"needs a hand finish ({KEY})",
        "the seat's switch file could not be read",
        "this request was not handed to the workspace",
        "repairing the file does not release it",
    ):
        assert words in detail, detail
    assert "proof run" not in detail and "work runner" not in detail
    # The note every pickup keys on is unchanged, and nothing ran.
    assert client.records == [(TASK, "submitted", {"reason": f"task_for_workspace: {KEY}"})]
    assert (d.queue / f"{TASK}.json").is_file()


def test_the_longest_key_keeps_every_word_of_the_page():
    """What the broker keeps of an alert is ``ALERT_MAX``: the longest class the declaration holds still says all."""
    proofs = work_kind_proof.Proofs(problems=["unreadable"])
    longest = max((*work_kinds.KIND_SKILL.values(), "document-drafter.revise_discovery_response"), key=len)
    head = "submitted (waiting): "
    assert "does not release it" in (head + work_kind_proof.hand_finish_note(longest, proofs))[: task_notes.ALERT_MAX]


@pytest.mark.parametrize("taken_by", ["workrunner", None])
def test_a_closed_kind_nothing_takes_is_never_said_to_be_the_work_runners(demand, pages, taken_by):
    """The seat's file still says ``taken_by: workrunner`` for kinds the workspace no longer runs."""
    d, client = demand
    _authored(d, {}, [{"key": KEY, "why": "the work runner takes it", **({"taken_by": taken_by} if taken_by else {})}])
    _submit(d, client, TASK)
    d.tick()
    [(_code, detail)] = pages
    assert "needs a hand finish" in detail and "nothing on the seat or in the workspace takes" in detail
    assert "work runner" not in detail and "switch file" not in detail


def test_the_same_task_of_a_kind_a_workspace_takes_is_not_paged_as_a_hand_finish(demand, pages, monkeypatch):
    d, client = demand
    monkeypatch.setattr(work_kind_takers, "WORKSPACE_KEYS", (*work_kind_takers.WORKSPACE_KEYS, KEY))
    _authored(d, {}, [{"key": KEY, "why": "closed", "taken_by": "workrunner"}])
    _submit(d, client, TASK)
    d.tick()
    assert pages == []  # as before: a kind outside task_notes.WORK_KINDS that is only waiting is silent


def test_a_task_already_waiting_is_paged_when_its_kind_loses_its_taker(demand, monkeypatch):
    """A task noted while the workspace took its kind; the kind is then switched off."""
    d, client = demand
    said: list[str] = []
    monkeypatch.setattr(watch, "alert", lambda d, task, code, detail="", **kw: said.append(detail) or True)
    _authored(d, {}, [{"key": KEY, "why": "closed", "taken_by": "workrunner"}])
    _submit(d, client, TASK)
    with monkeypatch.context() as m:
        m.setattr(work_kind_takers, "WORKSPACE_KEYS", (KEY,))
        d.tick()
        assert said == []
    d.tick()
    d.tick()
    assert len(said) == 1 and "needs a hand finish" in said[0]
    [hold] = work_kind_proof.holds(d.run_dir)
    assert hold["hand_finish"] is True and "needs a hand finish" in hold["why"]
    assert json.loads((d.queue / f"{TASK}.json").read_text())["task_id"] == TASK
