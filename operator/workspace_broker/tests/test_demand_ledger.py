"""The demand task ledger: the contract the request edge and the runner share.

Each test defends one property, and fails if the line it defends is removed:
the envelope is exact (no extra or missing field, a requester and a message id
of the right shape); the queue file always has its row; a task that never paid
does not use the allowance; an unfinished task on a matter is visible as a
duplicate; transitions are monotonic with the resume edge; and the completion
reply is claimable exactly once.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from workspace_broker.demand_ledger import DemandLedger, EnvelopeError, SubmitRefused, validate_envelope

MATTER = "b041dd06-30a4-4c1f-912b-27724bd77a64"
LIBRARY = "1dad2f6b-7c5b-4cee-a06d-aab9e1e91a23"


def _env(**over):
    env = {
        "matter": {"id": MATTER, "number": "900201"},
        "file_to": None,
        "requested_by": "Admin@Firm.example",
        "request_ref": "<CA1x2y3z@mail.firm.example>",
        "request_text": "Gap audit and draft demand, please. Cite every fact.",
        "deliverables": ["demand", "gap_audit"],
    }
    env.update(over)
    return env


@pytest.fixture
def ledger(tmp_path):
    return DemandLedger(str(tmp_path / "audit.db"), tmp_path / "queue")


def test_a_resumed_demand_delivered_carries_no_reason_from_its_failure(ledger) -> None:
    task = ledger.submit(_env())
    ledger.record(task, "running", {})
    ledger.record(task, "failed", {"reason": "stage_unfinished: compose"})
    assert ledger.record(task, "running", {})["reason"] is None
    assert ledger.record(task, "delivered", {"folder_id": "f"})["reason"] is None


def test_the_envelope_is_exact_and_normalized() -> None:
    env = validate_envelope(_env())
    assert env["requested_by"] == "admin@firm.example"
    assert env["deliverables"] == ["gap_audit", "demand"]
    for bad in (
        {**_env(), "extra": 1},
        _env(requested_by="not an email"),
        _env(request_ref="no-at-sign"),
        _env(request_text=""),
        _env(deliverables=["settlement_statement"]),
        _env(matter={"id": "x", "number": "900201"}),
    ):
        with pytest.raises(EnvelopeError):
            validate_envelope(bad)


def test_submit_writes_the_row_then_the_queue_file(ledger, tmp_path) -> None:
    task = ledger.submit(_env(file_to={"id": LIBRARY, "number": "OPS-OPERATOR-LIBRARY"}))
    row = ledger.read(task)
    assert row["state"] == "submitted" and row["file_to_matter_id"] == LIBRARY
    queued = json.loads((tmp_path / "queue" / f"{task}.json").read_text())
    assert queued["kind"] == "demand" and queued["task_id"] == task
    assert queued["request_text"].startswith("Gap audit")
    assert "request_text" not in json.dumps(ledger.project(row))  # the projection carries no brief


def test_in_flight_and_paid_tasks_use_the_allowance(ledger) -> None:
    """In flight (submitted/running) reserves a slot; a task that ended
    without paying frees it, and held is an ending. FALSIFIER: count cents > 0
    only and the in-flight task stops reserving, so two submits could take the
    last slot."""
    paid = ledger.submit(_env())
    ledger.record(paid, "running", {})
    ledger.record(paid, "delivered", {"cents": 640})
    running = ledger.submit(
        _env(matter={"id": LIBRARY, "number": "OPS-OPERATOR-LIBRARY"}, request_ref="<second@x.example>")
    )
    ledger.record(running, "running", {})
    state = ledger.allowance(25)
    assert state["used"] == 2 and state["remaining"] == 23 and state["authored"] is True
    ledger.record(running, "held", {"reason": "premise: carrier not identified"})
    assert ledger.allowance(25)["used"] == 1  # held, paid nothing: freed
    assert ledger.allowance(None)["remaining"] == 0  # unauthored: nothing may be submitted


def test_submit_rechecks_inside_its_transaction(ledger) -> None:
    task = ledger.submit(_env())
    with pytest.raises(SubmitRefused) as dup:
        ledger.submit(_env(matter={"id": LIBRARY, "number": "OPS-OPERATOR-LIBRARY"}))
    assert dup.value.task_id == task and "request email" in str(dup.value)
    with pytest.raises(SubmitRefused) as twin:
        ledger.submit(_env(request_ref="<other@x.example>"))
    assert twin.value.task_id == task
    with pytest.raises(SubmitRefused):
        ledger.submit(
            _env(matter={"id": LIBRARY, "number": "OPS-OPERATOR-LIBRARY"}, request_ref="<third@x.example>"),
            allowance=1,
        )


def test_concurrent_submits_take_one_slot(ledger) -> None:
    """Eight threads race for the last slot of an allowance of 1, each with its
    own matter and email. Exactly one is queued. FALSIFIER: drop BEGIN IMMEDIATE
    (or the in-transaction recount) and more than one wins."""
    import threading
    import uuid

    results: list[str] = []
    barrier = threading.Barrier(8)

    def race(i: int) -> None:
        env = _env(
            matter={"id": str(uuid.UUID(int=i + 1)), "number": f"9000{i}"},
            request_ref=f"<race{i}@x.example>",
        )
        barrier.wait()
        try:
            results.append(ledger.submit(env, allowance=1))
        except SubmitRefused:
            results.append("refused")

    threads = [threading.Thread(target=race, args=(i,)) for i in range(8)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert len([r for r in results if r != "refused"]) == 1


def test_spend_is_dated_when_written(ledger) -> None:
    task = ledger.submit(_env())
    ledger.record(task, "running", {"cents": 100})
    ledger.record(task, "running", {"cents": 250})
    ledger.record(task, "running", {"cents": 200})  # a decrease adds nothing
    assert ledger.spend_between("2000-01-01T00:00:00.000Z", "2999-01-01T00:00:00.000Z") == 250
    assert ledger.spend_between("2000-01-01T00:00:00.000Z", "2999-01-01T00:00:00.000Z", exclude=task) == 0


def test_a_resume_starts_a_new_attempt_with_its_own_reply(ledger) -> None:
    task = ledger.submit(_env())
    ledger.record(task, "failed", {"reason": "cap"})
    assert ledger.mark_replied(task, "1:failed") is True
    assert ledger.mark_replied(task, "1:failed") is False
    row = ledger.record(task, "running", {})
    assert row["attempt"] == 2 and row["prev_state"] == "failed"
    ledger.record(task, "failed", {"reason": "cap again"})
    assert ledger.mark_replied(task, "2:failed") is True


def test_the_asking_task_never_counts_against_its_own_slot(ledger) -> None:
    """The runner asks before its first paid stage, excluding itself. The task
    holding the cycle's LAST slot must see 1 remaining, not 0. FALSIFIER: drop
    the exclude from the count and the last task fails before paying."""
    task = ledger.submit(_env())
    ledger.record(task, "running", {})
    assert ledger.allowance(1)["remaining"] == 0
    assert ledger.allowance(1, exclude=task)["remaining"] == 1


def test_a_held_task_does_not_lock_its_matter(ledger) -> None:
    """Held is final in the runner. FALSIFIER: treat held as in flight and the
    matter refuses every later request forever."""
    task = ledger.submit(_env())
    ledger.record(task, "held", {"reason": "premise: carrier not identified"})
    assert ledger.active_on_matter(MATTER) is None
    again = ledger.submit(_env(request_ref="<followup@x.example>"), allowance=25)
    assert again != task
    # The same email still cannot queue twice (request_ref stays UNIQUE).
    with pytest.raises(SubmitRefused):
        ledger.submit(_env())


def test_an_unfinished_task_on_the_matter_is_a_duplicate(ledger) -> None:
    task = ledger.submit(_env())
    assert ledger.active_on_matter(MATTER) == task
    ledger.record(task, "failed", {"reason": "cap"})
    assert ledger.active_on_matter(MATTER) is None


def test_transitions_are_monotonic_with_the_resume_edge(ledger) -> None:
    task = ledger.submit(_env())
    ledger.record(task, "running", {})
    ledger.record(task, "failed", {"reason": "over the cap estimate", "cents": 0})
    ledger.record(task, "running", {})  # a resume
    ledger.record(task, "delivered", {"folder_id": "fold-1", "delivery": {"files": [{"name": "a.docx", "size": 9}]}})
    with pytest.raises(ValueError):
        ledger.record(task, "running", {})
    assert DemandLedger.project(ledger.read(task))["files"] == [{"name": "a.docx", "size": 9}]


def test_the_completion_reply_is_claimed_exactly_once(ledger) -> None:
    task = ledger.submit(_env())
    assert ledger.mark_replied(task) is True
    assert ledger.mark_replied(task) is False
    assert ledger.mark_replied("no-such-job") is False


def test_the_agent_view_drops_the_reason_code_and_root_keeps_it(ledger) -> None:
    """r38 P3. FALSIFIER: project the reason as written and "wall_held" reaches the
    agent that writes the firm's held reply."""
    task = ledger.submit(_env())
    ledger.record(task, "running", {})
    ledger.record(task, "held", {"reason": "wall_held: the drafting gate refused the draft"})
    seen = DemandLedger.project(ledger.read(task))["reason"]
    assert seen == "the drafting gate refused the draft" and "wall_held" not in seen
    assert ledger.read(task)["reason"].startswith("wall_held: ")  # the full row, root's view
