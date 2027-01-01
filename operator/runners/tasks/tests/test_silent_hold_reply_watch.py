"""A held task the broker refuses a reply on arms no reply watch, and still reaches SMD.

THE CAUSE (2026-12-11). ``watch.arm_reply_watch`` armed the 20-minute "did the
requester hear back" watch for every held task except a chronology, but the
broker refuses every reply on a held task of a silent kind (drafting and
litigation, ``workspace_broker/stop_note.SILENT_KINDS``: the firm is told
nothing of a stop, Captain 2026-11-06). So each such hold paged
``reply_unproven`` for a reply nobody may send: 2 of 2 held drafting or
litigation tasks since 2026-11-23.

THE RULES, each with the mutation that breaks it:

1. A held task of a silent kind arms no reply watch and never pages
   ``reply_unproven``. Mutation: drop ``held_reply_refused`` from
   ``arm_reply_watch`` and the watch is armed and pages at the deadline.
2. The hold is not made invisible: the same held task raised its own page to SMD
   when it was recorded (drafting ``task_stopped``, litigation ``gate_held``).
3. A delivered task of a silent kind keeps its watch, and still pages when no
   reply follows. Mutation: skip on the kind alone, not on ``held``.
4. One list: the runner's silent kinds and the broker's ``SILENT_KINDS`` are the
   same generated constant (the parity test lives in
   workspace_broker/tests/test_drafting_stopped_notes.py, where the broker
   package imports).

The task ids below are invented for this file (the 2 past tasks are not named).
"""

from __future__ import annotations

import test_drafting_work_kind as dl
import test_litigation_work_kind as ll
import test_litigation_stops as ls
from litigation_testkit import TASK as LIT_TASK
from tasks import work_kinds
from tasks.proof import watch

DRAFT_TASK = "01SILENTH0LD00000000000000"
DRAFT_HELD = """
import json
print(json.dumps([{"unit": "drafting", "kind": "drafting", "outcome": "held", "stage": "review",
                   "reason": "no_readable_documents: nothing in the folder could be read", "dollars": 2.0}]))
"""


def _codes(requests: list[dict]) -> list[str]:
    return [r["code"] for r in requests if r["action"] == "delivery_proof_alert"]


def _after_deadline(work_kind) -> None:
    """The DELIVER wake was consumed (``daemon.dispatch_wakes``), then the
    deadline passed and the watch was checked."""
    now = work_kind.clock()
    work_kind.clock = lambda: now + watch.REPLY_DEADLINE_SECONDS + 60.0
    watch.check_reply_watches(work_kind)


def _drafting(tmp_path, script):
    work_kind, client = dl._work_kind(tmp_path, script=script)
    dl._submit(work_kind, client, DRAFT_TASK)
    return work_kind, client


def test_a_held_drafting_task_arms_no_watch_and_never_pages_reply_unproven(tmp_path):
    """Rules 1 and 2. FALSIFIER: on the parent commit the watch is armed and
    ``reply_unproven`` pages after the deadline."""
    work_kind, client = _drafting(tmp_path, DRAFT_HELD)
    assert work_kind.tick() == "held"
    assert work_kind._daemon_state(DRAFT_TASK)["wake"]["pending"] is True  # the hold's wake is unchanged
    watch.arm_reply_watch(work_kind, DRAFT_TASK)
    assert "reply_watch" not in work_kind._daemon_state(DRAFT_TASK)
    _after_deadline(work_kind)
    codes = _codes(client.requests)
    assert "reply_unproven" not in codes
    assert codes.count("task_stopped") == 1  # SMD still hears of the hold, once


def test_a_held_litigation_task_arms_no_watch_and_never_pages_reply_unproven(tmp_path):
    """Rules 1 and 2, the other silent kind. Its hold paged ``gate_held`` when
    it was recorded; that page is SMD's notice and stays."""
    work_kind, client = ls._work_kind(tmp_path, ll.HELD)
    ll._submit(work_kind, client)
    assert work_kind.tick() == "held"
    watch.arm_reply_watch(work_kind, LIT_TASK)
    assert "reply_watch" not in work_kind._daemon_state(LIT_TASK)
    _after_deadline(work_kind)
    codes = _codes(client.requests)
    assert "reply_unproven" not in codes
    assert codes.count("gate_held") == 1


def test_a_delivered_drafting_task_keeps_its_watch_and_pages_when_no_reply_follows(tmp_path):
    """Rule 3."""
    work_kind, client = _drafting(tmp_path, dl.RUNNER)
    assert work_kind.tick() == "delivered"
    watch.arm_reply_watch(work_kind, DRAFT_TASK)
    w = work_kind._daemon_state(DRAFT_TASK)["reply_watch"]
    assert w["kind"] == "drafting_task" and w["state"] == "delivered"
    _after_deadline(work_kind)
    assert _codes(client.requests).count("reply_unproven") == 1


def test_a_watch_the_release_before_armed_asks_the_broker_in_this_ones_words(tmp_path):
    """A seat holds a watch armed before its release, whose kind says job; the broker knows it as the task's."""
    work_kind, client = _drafting(tmp_path, dl.RUNNER)
    assert work_kind.tick() == "delivered"
    watch.arm_reply_watch(work_kind, DRAFT_TASK)
    w = work_kind._daemon_state(DRAFT_TASK)["reply_watch"]
    work_kind._write_state(DRAFT_TASK, reply_watch={**w, "kind": "drafting_job"})
    _after_deadline(work_kind)
    asked = [r["kind"] for r in client.requests if r["action"] == "delivery_reply_status"]
    assert asked and set(asked) == {"drafting_task"}


def test_the_silent_kinds_are_the_generated_list_and_only_those_work_kinds_skip(tmp_path):
    """Rule 4 (the runner's half): the skip reads the generated constant, so a
    kind of work leaves the silence by one edit to operator/contracts/work-kinds.yaml."""
    assert set(work_kinds.SILENT_STOP_TASK_KINDS) == {"drafting_task", "litigation_task"}

    class _D:
        WORK_KIND = ""

    d = _D()
    for work_kind in work_kinds.WORK_KINDS:
        d.WORK_KIND = work_kind
        assert watch.held_reply_refused(d) is (
            work_kinds.KIND_TASK_KIND[work_kind] in work_kinds.SILENT_STOP_TASK_KINDS
        )
