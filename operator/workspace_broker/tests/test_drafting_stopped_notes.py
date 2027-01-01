"""A drafting task that held, failed, or waited on its kind's proof run tells
SMD, never the firm (Captain, 2026-11-06; ``workspace_broker/stop_note.py``).

THE CALL. #3816 sent the attorney a fixed "we are checking it" note for these
states. The same day the Captain reversed it: while the kind of work is still being
refined and watched, SMD should know and the firm should not. Only a delivered
drafting task is replied on.

THE RULES, each with the mutation that breaks it:

1. The gateway's bind refuses every stopped state with a "send nothing" code
   (failed ``job_failed``, held ``job_held``, waiting ``not_ended``), so the
   DELIVER turn has no binding to send on. Mutation: drop the
   ``stop_note.held_silent`` branch in ``reply_binding._verify_task`` and a held
   task binds to its old held words.
2. ``task_note_send`` sends nothing for a stopped task and answers ``not_owed``
   with the state, the class, the key and the reason SMD's page names.
   Mutation: drop its early ``stop_class`` return and an older broker path
   could reach the send.
3. A delivered task is unchanged: one reply, once, in the broker's words.
4. There is no stopped wording left to send (``fixed_wording`` renders none).
"""

from __future__ import annotations

import ast
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))

from test_reply_binding import AGENT_UID, GATEWAY_PID, FakeMailbox, _ack_in_thread, _broker, _call, _drafting_task
from workspace_broker import fixed_wording, work_kinds, reply_text, stop_note
from workspace_broker.drafting_ledger import DraftingLedger
from workspace_broker.reply_binding import BindingRefused

ROOT_PID = 4242


def _box() -> FakeMailbox:
    box = FakeMailbox()
    _ack_in_thread(box)
    return box


def _task(tmp_path: Path, path: list[tuple[str, str]]) -> str:
    """A drafting task moved through ``(state, reason)`` steps."""
    task = _drafting_task(tmp_path, [])
    ledger = DraftingLedger(str(tmp_path / "audit.db"), tmp_path / "dq")
    for state, reason in path:
        ledger.record(task, state, {"reason": reason} if reason else {})
    return task


def _note(broker, task: str, uid: int = 0, pid: int = ROOT_PID) -> dict:
    return broker.handle(
        {"action": "task_note_send", "kind": "drafting_task", "task_id": task}, peer_pid=pid, peer_uid=uid
    )


#: (name, ledger path, the class SMD's page names, the bind's refusal code)
CASES = [
    (
        "held_ours",
        [("running", ""), ("held", "destination_mismatch: the matter id does not carry it")],
        "held",
        "job_held",
    ),
    (
        "held_firm_cause",
        [("running", ""), ("held", "no_readable_documents: the matter file has no readable document")],
        "held_firm_cause",
        "job_held",
    ),
    (
        # SMD's since 2026-11-23: what a request leaves open is never put to the firm.
        "held_request_incomplete",
        [("running", ""), ("held", "request_incomplete: the request is missing what the draft needs: a name")],
        "held",
        "job_held",
    ),
    ("review_held", [("running", ""), ("failed", "review_held: 2 MUST-FIX findings")], "review_held", "job_failed"),
    ("audit_unrepaired", [("running", ""), ("failed", "audit_unrepaired: 3 claims")], "failed", "job_failed"),
    ("no_verdict", [("running", ""), ("failed", "no_verdict: the runner exited -9")], "failed", "job_failed"),
    (
        "killed",
        [("running", ""), ("failed", "retried after runner killed by a signal at draft 4 time(s), failed again")],
        "failed",
        "job_failed",
    ),
    (
        "task_for_workspace",
        [("submitted", "task_for_workspace: document-drafter.discovery_set")],
        "waiting",
        "not_ended",
    ),
    (
        "noted before 2026-12-30",
        [("submitted", "lane_unproven: document-drafter.discovery_set")],
        "waiting",
        "not_ended",
    ),
]
IDS = [c[0] for c in CASES]


@pytest.mark.parametrize(("name", "path", "cls", "code"), CASES, ids=IDS)
def test_the_gateway_bind_refuses_every_stopped_state(tmp_path: Path, name, path, cls, code) -> None:
    """Rule 1. FALSIFIER: on the parent commit every one of these binds
    (``bound`` True, with a "not ready yet" note or the old held words)."""
    task = _task(tmp_path, path)
    box = _box()
    out = _call(_broker(tmp_path, box), "msgraph_reply_bind", {"kind": "drafting_task", "task_id": task})
    assert out["bound"] is False and out["code"] == code, out
    if code != "not_ended":
        assert "Send nothing to anyone" in out["reason"]
    with pytest.raises(BindingRefused):
        _call(
            _broker(tmp_path, box),
            "msgraph_reply_bound",
            {"kind": "drafting_task", "task_id": task},
            payload={"comment": "We are checking it. Nothing is needed from you."},
            session_id="s",
        )
    assert box.replies() == []


@pytest.mark.parametrize(("name", "path", "cls", "code"), CASES, ids=IDS)
def test_task_note_send_sends_nothing_for_a_stopped_task(tmp_path: Path, name, path, cls, code) -> None:
    """Rule 2. FALSIFIER: on the parent commit the outcome is ``sent`` (or the
    old held reply goes out) and one reply reaches the requester."""
    task = _task(tmp_path, path)
    box = _box()
    for _ in range(2):
        out = _note(_broker(tmp_path, box), task)
        assert out["outcome"] == "not_owed" and out["stop_class"] == cls, out
        assert out["state"] == path[-1][0] and out["job_reason"] == path[-1][1]
        assert out["key"] == f"drafting_task:{task}:1:{path[-1][0]}"
    assert box.replies() == []


def test_a_revision_hold_is_silent_too(tmp_path: Path) -> None:
    row = {"state": "held", "revise_of": "01J00000000000000000000000", "reason": "x"}
    assert stop_note.stop_class("drafting_task", row) == "held_revision"
    assert stop_note.held_silent("drafting_task", row)


def test_a_delivered_task_still_gets_its_one_reply(tmp_path: Path) -> None:
    """Rule 3: a lost wake's delivered reply is sent by the broker, once."""
    task = _task(tmp_path, [("running", ""), ("delivered", "")])
    box = _box()
    out = _note(_broker(tmp_path, box), task)
    assert out["outcome"] == "sent" and out["stop_class"] == "", out.get("why")
    assert len(box.replies()) == 1
    assert _note(_broker(tmp_path, box), task)["outcome"] == "already_sent"
    assert len(box.replies()) == 1


def test_a_task_delivered_with_its_exhibits_held_still_gets_its_one_reply(tmp_path: Path) -> None:
    """The responses filed, the exhibits held for SMD (``exhibit_hold``): the
    firm is owed the reply on what was filed, once; the hold is SMD's, never a stop."""
    task = _task(tmp_path, [("running", ""), ("delivered", "exhibit_hold: over the cap before spend")])
    box = _box()
    out = _note(_broker(tmp_path, box), task)
    assert out["outcome"] == "sent" and out["stop_class"] == "", out.get("why")
    assert len(box.replies()) == 1
    assert _note(_broker(tmp_path, box), task)["outcome"] == "already_sent"


def test_a_resumed_task_that_delivers_is_owed_its_reply(tmp_path: Path) -> None:
    task = _task(tmp_path, [("running", ""), ("failed", "no_verdict: x")])
    box = _box()
    assert _note(_broker(tmp_path, box), task)["outcome"] == "not_owed"
    ledger = DraftingLedger(str(tmp_path / "audit.db"), tmp_path / "dq")
    ledger.record(task, "running", {})
    ledger.record(task, "delivered", {})
    out = _note(_broker(tmp_path, box), task)
    assert out["outcome"] == "sent", out.get("why")
    assert len(box.replies()) == 1


def test_no_stopped_wording_is_left_to_send() -> None:
    """Rule 4: the broker renders nothing for a failed or waiting drafting task,
    and no "not ready yet" note survives anywhere in the wording tables."""
    assert fixed_wording.render("drafting_task", {"state": "failed", "matter_number": "900201"}) == []
    assert fixed_wording.render("drafting_task", {"state": "submitted", "reason": "task_for_workspace: x"}) == []
    assert not hasattr(fixed_wording, "STOPPED") and not hasattr(fixed_wording, "stopped_class")
    assert not any("not ready yet" in t for _work_kind, _key, t in fixed_wording.delivered_templates())


def test_other_work_kinds_are_untouched() -> None:
    # Litigation joined the silent set for its stops only (test_litigation_stopped_notes).
    assert stop_note.SILENT_KINDS == {"drafting_task", "litigation_task"}
    # The handed request's reply is code's too (handed_return.py); it has no stops to be silent about.
    assert reply_text.CODE_SENT_KINDS == {"drafting_task", "handed_task"}
    for kind in ("demand_task", "medchron_task"):
        assert stop_note.stop_class(kind, {"state": "held", "reason": "x"}) is None


def test_task_note_send_is_root_only_and_drafting_only(tmp_path: Path) -> None:
    task = _task(tmp_path, [("running", ""), ("delivered", "")])
    box = _box()
    with pytest.raises(PermissionError, match="task_note_send is not permitted"):
        _note(_broker(tmp_path, box), task, uid=AGENT_UID, pid=GATEWAY_PID)
    assert box.replies() == []
    with pytest.raises(Exception, match="sends only"):
        from workspace_broker import task_notes

        task_notes.send_verb(_broker(tmp_path, box), "task_note_send", {"kind": "demand_task", "task_id": task}, 1, 0)


def test_the_broker_and_the_runner_read_one_silent_list() -> None:
    """One list (2026-12-11): ``SILENT_KINDS`` is the generated
    ``SILENT_STOP_TASK_KINDS``, and the runner's copy of that generated module
    holds the same kinds, so the runner's reply watch skips exactly the held
    tasks this broker refuses a reply (tasks/proof/watch.py ``arm_reply_watch``).
    FALSIFIER: give stop_note its own literal set again, or edit one generated
    module by hand, and this fails."""
    root = Path(__file__).resolve().parents[2]
    runner = root / "runners" / "tasks" / "tasks" / "work_kinds.py"
    tree = ast.parse(runner.read_text(encoding="utf-8"))
    (value,) = [
        n.value
        for n in tree.body
        if isinstance(n, ast.AnnAssign) and getattr(n.target, "id", "") == "SILENT_STOP_TASK_KINDS"
    ]
    assert stop_note.SILENT_KINDS == frozenset(work_kinds.SILENT_STOP_TASK_KINDS) == frozenset(ast.literal_eval(value))
    note = ast.parse((root / "workspace_broker" / "stop_note.py").read_text(encoding="utf-8"))
    (assigned,) = [
        n.value
        for n in note.body
        if isinstance(n, ast.Assign) and [getattr(t, "id", "") for t in n.targets] == ["SILENT_KINDS"]
    ]
    assert ast.unparse(assigned) == "frozenset(SILENT_STOP_TASK_KINDS)"
