"""The drafting task ledger: the contract the request edge and the runner share.

Each test defends one property and fails if the line it defends is removed:
the envelope is exact; the queue file is the runner's flat shape and always
has its row; in-flight and paid tasks use the allowance; the duplicate is per
(matter, class) and per (email, class); submit is atomic; transitions are
monotonic with the resume edge; the reply is claimable once per outcome.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from workspace_broker.drafting_ledger import (
    DOCUMENT_CLASSES,
    DraftingLedger,
    EnvelopeError,
    SubmitRefused,
    validate_envelope,
)

MATTER = "b041dd06-30a4-4c1f-912b-27724bd77a64"
LIBRARY = "1dad2f6b-7c5b-4cee-a06d-aab9e1e91a23"


def _env(**over):
    env = {
        "matter": {"id": MATTER, "number": "900201"},
        "file_to": None,
        "requested_by": "Admin@Firm.example",
        "request_ref": "<CA1x2y3z@mail.firm.example>",
        "request_text": "Draft our responses to their special interrogatories.",
        "document_class": "discovery_response",
    }
    env.update(over)
    return env


@pytest.fixture
def ledger(tmp_path):
    return DraftingLedger(str(tmp_path / "audit.db"), tmp_path / "queue")


def test_the_classes_are_the_seven_the_runner_builds() -> None:
    assert DOCUMENT_CLASSES == (
        "mediation_brief",
        "discovery_set",
        "discovery_response",
        "memo",
        "depo_outline",
        "pleadings_chart",
        "osc_response",
    )


def test_the_envelope_is_exact_and_normalized() -> None:
    env = validate_envelope(_env())
    assert env["requested_by"] == "admin@firm.example"
    for bad in (
        {**_env(), "extra": 1},
        {k: v for k, v in _env().items() if k != "document_class"},
        _env(requested_by="not an email"),
        _env(request_ref="no-at-sign"),
        _env(request_text=""),
        _env(document_class="demand"),
        _env(matter={"id": "x", "number": "900201"}),
        {**{k: v for k, v in _env().items() if k != "document_class"}, "deliverables": ["demand"]},
    ):
        with pytest.raises(EnvelopeError):
            validate_envelope(bad)


def test_submit_writes_the_row_then_the_runners_task_file(ledger, tmp_path) -> None:
    task = ledger.submit(_env(file_to={"id": LIBRARY, "number": "OPS-OPERATOR-LIBRARY"}))
    row = ledger.read(task)
    assert row["state"] == "submitted" and row["file_to_matter_id"] == LIBRARY
    assert row["document_class"] == "discovery_response"
    queued = json.loads((tmp_path / "queue" / f"{task}.json").read_text())
    assert set(queued) == {
        "kind",
        "task_id",
        "matter_id",
        "matter_number",
        "document_class",
        "requester",
        "message_ref",
        "request_text",
        "file_to_matter_id",
        "file_to_matter_number",
    }
    assert queued["kind"] == "drafting" and queued["task_id"] == task
    assert queued["file_to_matter_id"] == LIBRARY and queued["file_to_matter_number"] == "OPS-OPERATOR-LIBRARY"
    assert queued["requester"] == "admin@firm.example"
    assert "request_text" not in json.dumps(ledger.project(row))


def test_in_flight_and_paid_tasks_use_the_allowance(ledger) -> None:
    paid = ledger.submit(_env())
    ledger.record(paid, "running", {})
    ledger.record(paid, "delivered", {"cents": 640})
    running = ledger.submit(_env(document_class="memo", request_ref="<second@x.example>"))
    ledger.record(running, "running", {})
    assert ledger.allowance(25)["used"] == 2
    ledger.record(running, "held", {"reason": "the record lacks the pleadings"})
    assert ledger.allowance(25)["used"] == 1
    assert ledger.allowance(None)["remaining"] == 0


def test_the_duplicate_is_per_matter_and_class(ledger) -> None:
    """FALSIFIER: key the twin check on the matter alone and a memo blocks the brief."""
    task = ledger.submit(_env())
    assert ledger.active_on_matter(MATTER, "discovery_response") == task
    assert ledger.active_on_matter(MATTER, "memo") is None
    with pytest.raises(SubmitRefused) as twin:
        ledger.submit(_env(request_ref="<other@x.example>"))
    assert twin.value.task_id == task
    with pytest.raises(SubmitRefused) as dup:
        ledger.submit(_env(matter={"id": LIBRARY, "number": "OPS-OPERATOR-LIBRARY"}))
    assert "request email" in str(dup.value)
    assert ledger.submit(_env(document_class="memo")) != task
    ledger.record(task, "failed", {"reason": "render"})
    assert ledger.active_on_matter(MATTER, "discovery_response") is None


def test_a_failed_task_frees_its_email_and_class(ledger) -> None:
    """2026-10-13, the litigation kind's twin rule: a failed task filed nothing
    and told nobody, so the same email may queue the same class again.
    FALSIFIER: the old full unique index refuses the second submit."""
    task = ledger.submit(_env())
    ledger.record(task, "running", {})
    ledger.record(task, "failed", {"reason": "render"})
    again = ledger.submit(_env())
    assert again != task
    assert ledger.live_for_ref(_env()["request_ref"], "discovery_response", task) == again
    ledger.record(again, "held", {"reason": "the record lacks the pleadings"})
    with pytest.raises(SubmitRefused) as dup:
        ledger.submit(_env())
    assert "request email" in str(dup.value)


def test_concurrent_submits_take_one_slot(ledger) -> None:
    import threading
    import uuid

    results: list[str] = []
    barrier = threading.Barrier(8)

    def race(i: int) -> None:
        env = _env(matter={"id": str(uuid.UUID(int=i + 1)), "number": f"9000{i}"}, request_ref=f"<race{i}@x.example>")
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
    ledger.record(task, "running", {"cents": 200})
    assert ledger.spend_between("2000-01-01T00:00:00.000Z", "2999-01-01T00:00:00.000Z") == 250
    assert ledger.spend_between("2000-01-01T00:00:00.000Z", "2999-01-01T00:00:00.000Z", exclude=task) == 0


def test_a_later_record_of_less_never_lowers_a_rows_spend(ledger) -> None:
    """2026-11-06: a resumed task that died without a verdict recorded 0, which
    dropped its paid row out of the allowance and, on the next record, billed
    its earlier spend a second time. MUTATION: let a record lower ``cents`` and
    the allowance reads 0 and the month's spend reads 800."""
    task = ledger.submit(_env())
    ledger.record(task, "running", {})
    ledger.record(task, "failed", {"cents": 300, "reason": "no_verdict: the runner exited -15 without a verdict"})
    ledger.record(task, "running", {})
    row = ledger.record(task, "failed", {"cents": 0, "reason": "no_verdict: the runner exited -15 without a verdict"})
    assert row["cents"] == 300
    assert ledger.allowance(25)["used"] == 1
    ledger.record(task, "running", {})
    ledger.record(task, "delivered", {"cents": 500, "folder_id": "f"})
    assert ledger.spend_between("2000-01-01T00:00:00.000Z", "2999-01-01T00:00:00.000Z") == 500


def test_a_resumed_task_delivered_carries_no_reason_from_its_failure(ledger) -> None:
    # 2026-10-08: a drafting task failed at the gate, was resumed and delivered,
    # and the DELIVER turn read the failure's reason off the delivered row and
    # told the firm about refusals the filed document never had.
    task = ledger.submit(_env())
    ledger.record(task, "running", {})
    ledger.record(task, "failed", {"reason": "gate_refused: two quotations"})
    assert ledger.record(task, "running", {})["reason"] is None
    assert ledger.record(task, "delivered", {"folder_id": "f"})["reason"] is None
    # A same-state note keeps the reason; a held or failed move brings its own.
    other = ledger.submit(_env(document_class="memo"))
    ledger.record(other, "running", {})
    ledger.record(other, "failed", {"reason": "render fault"})
    assert ledger.record(other, "failed", {"cents": 5})["reason"] == "render fault"


def test_transitions_are_monotonic_with_the_resume_edge(ledger) -> None:
    task = ledger.submit(_env())
    ledger.record(task, "running", {})
    ledger.record(task, "failed", {"reason": "truncated compose"})
    row = ledger.record(task, "running", {})
    assert row["attempt"] == 2
    ledger.record(task, "delivered", {"folder_id": "f", "delivery": {"files": [{"name": "a.docx", "size": 9}]}})
    with pytest.raises(ValueError):
        ledger.record(task, "running", {})
    held = ledger.submit(_env(document_class="memo"))
    ledger.record(held, "held", {"reason": "premise"})
    with pytest.raises(ValueError):
        ledger.record(held, "running", {})  # held is final; only failed resumes


def test_the_completion_reply_is_claimed_once_per_outcome(ledger) -> None:
    task = ledger.submit(_env())
    ledger.record(task, "running", {})
    ledger.record(task, "delivered", {})
    assert ledger.mark_replied(task, "1:delivered") is True
    assert ledger.mark_replied(task, "1:delivered") is False
    ledger.unmark_replied(task, "1:delivered")
    assert ledger.mark_replied(task, "1:delivered") is True
    assert ledger.mark_replied("no-such-job") is False


def test_a_note_with_only_markers_keeps_the_stored_files(ledger) -> None:
    """FALSIFIER: write the incoming report over the stored one and a later
    markers-only note erases delivery.files."""
    task = ledger.submit(_env())
    ledger.record(task, "running", {})
    ledger.record(task, "delivered", {"delivery": {"files": [{"name": "a.docx", "size": 9, "role": "draft"}]}})
    ledger.record(task, "delivered", {"markers": [{"kind": "ATTORNEY", "text": "target figure"}]})
    proj = DraftingLedger.project(ledger.read(task))
    assert proj["files"] == [{"name": "a.docx", "size": 9, "role": "draft"}]
    assert proj["markers"] == [{"kind": "ATTORNEY", "text": "target figure"}]
    # Incoming keys win over the stored ones.
    ledger.record(task, "delivered", {"delivery": {"files": [{"name": "b.docx", "size": 3}]}})
    proj = DraftingLedger.project(ledger.read(task))
    assert proj["files"] == [{"name": "b.docx", "size": 3}] and proj["markers"][0]["kind"] == "ATTORNEY"
