"""A stopped litigation task pages SMD once and the firm is told nothing
(Captain, 2026-11-06: "we should know. the firm should not."; tasks/task_notes.py).

THE RULES, each with the mutation that breaks it:

1. A held or failed list raises ONE ``task_stopped`` alert naming the task, its
   state, its class and its reason, and saying the requester was not told; the
   daemon never asks the broker to send (no ``task_note_send``). Mutation: drop
   the ``task_notes.tell`` call in ``LitigationWorkKind._report`` and nothing pages.
2. A hold the firm was asked about before (which staff, whose files, an empty
   scope) is labelled ``held_firm_cause`` with its class, so SMD knows to ask
   the firm by hand.
3. A delivered list is not paged, and a lost wake on one sends nothing in
   code: litigation's delivered reply stays the DELIVER turn's. Mutation: add
   ``litigation`` to ``task_notes.DELIVERED_IN_CODE`` and ``task_note_send`` is asked.
"""

from __future__ import annotations

from pathlib import Path

import test_litigation_work_kind as ll
from litigation_testkit import TASK
from tasks import task_notes
from tasks.proof import watch

FAILS = """
import sys
sys.exit(3)
"""
STAFF_HELD = """
import json
print(json.dumps({"verdict": "held", "stage": "reassign", "cents": 0, "matters_total": 0, "matters_reread": 0,
                  "flags_new": 0, "files": [], "folder_id": "", "reason": "staff_unresolved: from ambiguous"}))
"""


class RowClient(ll.FakeClient):
    """The litigation kind's fake broker, with the ledger keeping each recorded
    state and reason (``task_notes.tell`` reads them back)."""

    def __init__(self) -> None:
        super().__init__()
        self.requests: list[dict] = []

    def _request(self, req: dict) -> dict:
        self.requests.append(req)
        if req["action"] == "task_note_send":
            raise AssertionError("a litigation reply is never sent in code")
        if req["action"] == "litigation_task_record":
            row = self.rows.setdefault(req["task_id"], {})
            row["state"] = req["state"]
            if "reason" in (req["fields"] or {}):
                row["reason"] = req["fields"]["reason"]
        return super()._request(req)


def _work_kind(tmp_path: Path, script: str) -> tuple[ll.LitigationWorkKind, RowClient]:
    work_kind, _ = ll._work_kind(tmp_path, script=script)
    client = RowClient()
    work_kind.broker.client = client
    return work_kind, client


def _alerts(client: RowClient, code: str = "task_stopped") -> list[dict]:
    return [r for r in client.requests if r["action"] == "delivery_proof_alert" and r["code"] == code]


def test_a_failed_list_pages_smd_once_and_sends_nothing(tmp_path):
    """Rule 1. FALSIFIER: on the parent commit no ``task_stopped`` alert."""
    work_kind, client = _work_kind(tmp_path, FAILS)
    ll._submit(work_kind, client)
    assert work_kind.tick() == "failed"
    (alert,) = _alerts(client)
    assert alert["task_id"] == TASK and alert["work_kind"] == "litigation"
    assert alert["detail"].startswith("failed (failed): no_verdict: the runner exited 3")
    assert alert["detail"].endswith(task_notes.NOT_TOLD)
    assert work_kind._daemon_state(TASK)["wake"]["pending"] is True


def test_a_held_list_that_paged_its_own_code_is_not_paged_twice(tmp_path):
    """One page per stop: a parity hold already paged ``gate_held``."""
    work_kind, client = _work_kind(tmp_path, ll.HELD)
    ll._submit(work_kind, client)
    assert work_kind.tick() == "held"
    assert _alerts(client) == [] and len(_alerts(client, "gate_held")) == 1


def test_a_firm_question_hold_is_labelled_for_smd(tmp_path):
    """Rule 2."""
    work_kind, client = _work_kind(tmp_path, STAFF_HELD)
    ll._submit(work_kind, client)
    assert work_kind.tick() == "held"
    (alert,) = _alerts(client)
    assert alert["detail"].startswith("held (held_firm_cause, staff_unresolved): staff_unresolved: from ambiguous")


def test_a_delivered_list_is_not_paged_and_a_lost_wake_sends_nothing(tmp_path):
    """Rule 3."""
    assert "litigation" not in task_notes.DELIVERED_IN_CODE
    work_kind, client = _work_kind(tmp_path, ll.RUNNER)
    ll._submit(work_kind, client)
    assert work_kind.tick() == "delivered"
    assert _alerts(client) == []
    watch.wake_lost(work_kind, TASK, "spawn_failed")
    (lost,) = _alerts(client, "wake_lost")
    assert lost["detail"].endswith("nobody was told")
    assert _alerts(client) == []
