"""A stopped drafting task pages SMD once and its requester is told nothing
(Captain, 2026-11-06, tasks/task_notes.py).

THE RULES, each with the mutation that breaks it:

1. A held or failed drafting task raises ONE ``task_stopped`` alert, naming the
   task, its state, its class and its reason, and saying the requester was not
   told; the daemon never asks the broker to send (no ``task_note_send``).
   Mutation: route stopped tasks through ``_send_delivered`` and the send is
   asked for.
2. A delivered task is not paged: its wake turn sends it.
3. One ``task_stopped`` alert per task state (the broker's reply key). Mutation:
   drop ``unit=`` in ``_page_stopped`` and a second state in one attempt is
   never paged.
4. A lost wake on a delivered task has the broker send its reply in code and
   says so; on a stopped task it sends nothing and says nobody was told.
5. A task waiting on its kind's proof run is paged once, nothing sent.
6. Only code-sent kinds of work; a broker that cannot be reached still pages.
"""

from __future__ import annotations

import pytest
import test_drafting_work_kind as dl
from tasks import task_notes, work_kind_proof
from document_deliverables.seat.wire.broker_client import BrokerError
from tasks.proof import watch

TASK = "01DRAFTJ0B000000000000000A"


class NoteClient(dl.FakeClient):
    """The drafting kind's fake broker; ``task_note_send`` answers like the real
    one for a delivered task (it is never asked for a stopped one)."""

    def __init__(self, outcome: str = "sent") -> None:
        super().__init__()
        self.outcome = outcome
        self.down = False

    def _request(self, req: dict) -> dict:
        if self.down and req["action"] in ("task_note_send", "drafting_task_status"):
            self.requests.append(req)
            raise BrokerError("broker unreachable")
        if req["action"] != "task_note_send":
            return super()._request(req)
        self.requests.append(req)
        row = self.rows.get(req["task_id"]) or {}
        return {"ok": True, "outcome": self.outcome, "state": row.get("state"), "stop_class": "", "key": "k"}


def _work_kind(tmp_path, script=dl.FAIL_RUNNER, outcome="sent"):
    work_kind, _client = dl._work_kind(tmp_path, script=script)
    client = NoteClient(outcome)
    work_kind.broker.client = client
    return work_kind, client


def _actions(client) -> list[str]:
    return [r["action"] for r in client.requests]


def _alerts(client, code="task_stopped") -> list[dict]:
    return [r for r in client.requests if r["action"] == "delivery_proof_alert" and r["code"] == code]


def test_a_failed_task_pages_smd_once_and_sends_nothing(tmp_path):
    """Rule 1. FALSIFIER: on the parent commit ``task_note_send`` is asked and
    the page says the requester was sent its note."""
    work_kind, client = _work_kind(tmp_path)
    dl._submit(work_kind, client, TASK)
    assert work_kind.tick() == "failed"
    acts = _actions(client)
    assert "task_note_send" not in acts
    (alert,) = _alerts(client)
    assert alert["task_id"] == TASK and alert["work_kind"] == "drafting"
    assert alert["detail"].startswith("failed (failed): the gate refused")
    assert alert["detail"].endswith(task_notes.NOT_TOLD)
    assert work_kind._daemon_state(TASK)["wake"]["pending"] is True


def test_a_held_task_pages_smd_once_and_sends_nothing(tmp_path):
    work_kind, client = _work_kind(tmp_path)
    dl._submit(work_kind, client, TASK)
    (work_kind.tasks / TASK).mkdir(parents=True, exist_ok=True)
    client.rows[TASK] = {"state": "held", "reason": "request_incomplete: a name", "attempt": 1}
    assert task_notes.tell(work_kind, TASK, why="t") == task_notes.NOT_OWED
    assert "task_note_send" not in _actions(client)
    (alert,) = _alerts(client)
    assert alert["detail"] == f"held (held): request_incomplete: a name; {task_notes.NOT_TOLD}"


def test_a_delivered_task_is_not_paged_by_the_daemon(tmp_path):
    """Rule 2."""
    work_kind, client = _work_kind(tmp_path, script=dl.RUNNER)
    dl._submit(work_kind, client, TASK)
    assert work_kind.tick() == "delivered"
    assert "task_note_send" not in _actions(client) and _alerts(client) == []


def test_one_alert_per_task_state_and_a_new_state_pages_again(tmp_path):
    """Rule 3: the alert is keyed on the reply key, not the attempt."""
    work_kind, client = _work_kind(tmp_path)
    dl._submit(work_kind, client, TASK)
    (work_kind.tasks / TASK).mkdir(parents=True, exist_ok=True)
    client.rows[TASK] = {"state": "held", "reason": "destination_mismatch: x"}
    task_notes.tell(work_kind, TASK, why="t")
    task_notes.tell(work_kind, TASK, why="t")
    assert len(_alerts(client)) == 1
    client.rows[TASK] = {"state": "failed", "reason": "no_verdict: the runner exited -9 without a verdict"}
    task_notes.tell(work_kind, TASK, why="t")
    assert len(_alerts(client)) == 2 and "no_verdict" in _alerts(client)[-1]["detail"]
    assert "task_note_send" not in _actions(client)


def test_an_unreachable_broker_still_pages(tmp_path):
    """Rule 6."""
    work_kind, client = _work_kind(tmp_path)
    client.down = True
    assert task_notes.tell(work_kind, TASK, why="the task ended failed") == "failed"
    assert "could not be read; nothing was sent" in _alerts(client)[-1]["detail"]


def test_a_lost_wake_sends_a_delivered_reply_in_code_and_says_so(tmp_path):
    """Rule 4, delivered: unchanged from the parent commit."""
    work_kind, client = _work_kind(tmp_path, script=dl.RUNNER)
    dl._submit(work_kind, client, TASK)
    work_kind.tick()
    client.rows[TASK]["state"] = "delivered"
    watch.wake_lost(work_kind, TASK, "status 500")
    assert _actions(client).count("task_note_send") == 1
    (lost,) = _alerts(client, "wake_lost")
    assert "the requester was sent the reply in code" in lost["detail"]
    assert _alerts(client) == []


def test_a_lost_wake_on_a_stopped_task_sends_nothing(tmp_path):
    """Rule 4, stopped. FALSIFIER: on the parent commit the broker is asked to
    send and the page says the requester was sent the reply."""
    work_kind, client = _work_kind(tmp_path)
    dl._submit(work_kind, client, TASK)
    work_kind.tick()
    client.requests.clear()
    watch.wake_lost(work_kind, TASK, "status 500")
    assert "task_note_send" not in _actions(client)
    (lost,) = _alerts(client, "wake_lost")
    assert lost["detail"].endswith("nobody was told")


def test_other_work_kinds_are_not_paged(tmp_path):
    """Rule 6: only the code-sent kinds of work."""
    work_kind, client = _work_kind(tmp_path)
    work_kind.WORK_KIND = "demand"
    assert task_notes.tell(work_kind, TASK, why="t") == task_notes.NOT_OWED
    assert "task_note_send" not in _actions(client) and _alerts(client) == []


@pytest.mark.parametrize(
    ("row", "cls"),
    [
        ({"state": "failed", "reason": "review_held: 2"}, "review_held"),
        ({"state": "failed", "reason": "audit_unrepaired: 3"}, "failed"),
        ({"state": "submitted", "reason": "task_for_workspace: x"}, "waiting"),
        ({"state": "held", "revise_of": "01J", "reason": "x"}, "held_revision"),
        ({"state": "held", "reason": "x"}, "held"),
    ],
)
def test_the_page_names_the_stop_class(row, cls):
    assert task_notes.stop_class(row) == cls


@pytest.mark.usefixtures("real_work_kind_gate")
def test_a_task_waiting_on_its_work_kinds_proof_is_paged_once_and_told_nothing(tmp_path):
    """Rule 5. FALSIFIER: on the parent commit the waiting task's requester is
    sent a "we are checking it" note (``task_note_send``)."""
    work_kind, client = _work_kind(tmp_path)
    (work_kind.run_dir / work_kind_proof.AUTHORED_NAME).write_text("schema: 1\nlanes: {}\nrevoked: []\n")
    dl._submit(work_kind, client, TASK)
    for _ in range(3):
        assert work_kind.claim_next() is None
    assert "task_note_send" not in _actions(client)
    (alert,) = _alerts(client)
    assert alert["detail"].startswith("submitted (waiting): task_for_workspace: document-drafter.")
    note = next(r for r in client.records if r[1] == "submitted")
    assert note[2]["reason"].startswith("task_for_workspace: document-drafter.")
