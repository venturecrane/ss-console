"""Case-manager tools: the task review, the date-prep brief, and the reply to either.

The contract sentences (ss-console ``docs/specs/operator/case-manager-deadline-work.md``):

* a reply that approves every line of a task review but 2, and holds 2, writes
  ``approved`` for each and ``held`` for 2, and the task writes that follow are EXACTLY the approved
  tasks, taken from the raise rows, never from the model;
* a close the firm's level permits happens before the review is rendered, and
  the review says "Closed just now" only for what actually closed;
* a brief carries at most two decisions, each from the envelope's closed catalog;
* every refusal writes nothing.
"""

from __future__ import annotations

import json
from datetime import datetime, timezone

import pytest
from core.gatekeeper import inbound

from shared import casework_acts, casework_ledger, sent_lines
from shared.casework_acts import CASEWORK_ACTS, TaskWrite
from tests.conftest import load_plugin

plugin = load_plugin("hermes-smd-escalation")
casework = plugin.casework

SESSION = "cron_job-tlk_20260928_080500"
REPLY_SESSION = "sess-reply-cw"
THREAD = "thread-review-0928"
REF = "e" * 32
ATTORNEY = "atty@firm.example"
PARALEGAL = "para@firm.example"
NOW = datetime(2026, 9, 28, 15, 6, tzinfo=timezone.utc)


def _key(task: str, matter: str = "m-104", kind: str = "task") -> str:
    return casework_ledger.item_key(matter_id=matter, kind=kind, source_id=task)


K1, K2, K3, K9 = _key("t-1"), _key("t-2"), _key("t-3"), _key("t-9")
K_DATE = _key("ev-1", "m-105", "date")


# ---------------------------------------------------------------------------
# Fixtures
# ---------------------------------------------------------------------------


@pytest.fixture(autouse=True)
def _clean(monkeypatch):
    monkeypatch.setattr(inbound, "SESSION_INBOUND_ORIGIN", inbound.SessionInboundOrigin())
    for session in (SESSION, REPLY_SESSION):
        CASEWORK_ACTS.clear(session)
    from plugin_hermes_smd_escalation import casework_rules

    for session in (SESSION, REPLY_SESSION):
        casework_rules._REPLIES.pop(session)
    rows: list[dict] = []
    CASEWORK_ACTS.set_writer(lambda event: rows.append(event) or {"ok": True})
    yield rows
    CASEWORK_ACTS.set_writer(None)


@pytest.fixture
def rows(_clean):
    return _clean


# ---------------------------------------------------------------------------
# The replay register
# ---------------------------------------------------------------------------


def _write(task_id="t-1", key=K1) -> TaskWrite:
    return TaskWrite(
        task_id=task_id,
        staff_id="staff-atty",
        item_key=key,
        matter_id="m-104",
        skill="task-list-keeper",
        is_completed=True,
    )


def test_a_session_with_no_queue_is_untouched(rows):
    args = {"task_id": "model-chosen", "is_completed": True}
    replay = CASEWORK_ACTS.replay("other-session", casework_acts.UPDATE_TASK_TOOL, args)
    assert replay.act is None and replay.refusal is None
    assert args == {"task_id": "model-chosen", "is_completed": True}


def test_the_model_task_id_is_replaced_by_the_queue_head(rows):
    CASEWORK_ACTS.load(SESSION, [_write()])
    args = {"task_id": "model-chosen", "subject": "rename it", "staff_id": "someone"}
    replay = CASEWORK_ACTS.replay(SESSION, casework_acts.UPDATE_TASK_TOOL, args)
    assert replay.act is not None
    assert args == {"task_id": "t-1", "staff_id": "staff-atty", "is_completed": True}


def test_a_call_beyond_the_queue_is_refused(rows):
    CASEWORK_ACTS.load(SESSION, [_write()])
    CASEWORK_ACTS.replay(SESSION, casework_acts.UPDATE_TASK_TOOL, {})
    CASEWORK_ACTS.on_post_tool(casework_acts.UPDATE_TASK_TOOL, SESSION, {"tool_call_id": "tc-1"})
    replay = CASEWORK_ACTS.replay(SESSION, casework_acts.UPDATE_TASK_TOOL, {"task_id": "t-9"})
    assert replay.refusal == casework_acts.BEYOND_QUEUE


def test_post_tool_writes_completed_with_its_call_id(rows):
    CASEWORK_ACTS.load(SESSION, [_write()])
    CASEWORK_ACTS.replay(SESSION, casework_acts.UPDATE_TASK_TOOL, {})
    CASEWORK_ACTS.on_post_tool(
        casework_acts.UPDATE_TASK_TOOL, SESSION, {"tool_call_id": "tc-1", "result": "{}"}
    )
    [row] = rows
    assert row["event"] == "completed"
    assert row["tool_call_id"] == "tc-1"
    assert row["kind"] == "task" and row["source_id"] == "t-1"
    assert row["item_key"] == K1 and row["ts"] is None


@pytest.mark.parametrize(
    "kwargs",
    [
        {"status": "error"},
        {"error_type": "ToolError"},
        {"result": json.dumps({"error": "400 Bad Request"})},
    ],
)
def test_a_failed_call_writes_write_failed(rows, kwargs):
    CASEWORK_ACTS.load(SESSION, [_write()])
    CASEWORK_ACTS.replay(SESSION, casework_acts.UPDATE_TASK_TOOL, {})
    CASEWORK_ACTS.on_post_tool(casework_acts.UPDATE_TASK_TOOL, SESSION, kwargs)
    assert [r["event"] for r in rows] == ["write_failed"]


@pytest.mark.parametrize(
    ("error", "known"),
    [
        ("SmokeballApiError: Smokeball PUT /tasks/t-1 -> HTTP 400: bad", True),
        ("SmokeballApiError: Smokeball GET /tasks/t-1 -> HTTP 404: gone", True),
        ("SmokeballApiError: Smokeball PUT /tasks/t-1 -> HTTP 408: slow", False),
        ("SmokeballApiError: Smokeball PUT /tasks/t-1 -> HTTP 503: down", False),
        ("ReadTimeout: timed out", False),
    ],
)
def test_only_smokeballs_own_refusal_says_the_task_was_not_changed(rows, error, known):
    CASEWORK_ACTS.load(SESSION, [_write()])
    CASEWORK_ACTS.replay(SESSION, casework_acts.UPDATE_TASK_TOOL, {})
    CASEWORK_ACTS.on_post_tool(
        casework_acts.UPDATE_TASK_TOOL, SESSION, {"result": json.dumps({"error": error})}
    )
    [row] = rows
    assert row["event"] == "write_failed" and row.get("landed", "unsaid") == (
        False if known else "unsaid"
    )


def test_an_outcome_that_never_arrived_is_not_a_success(rows):
    CASEWORK_ACTS.load(SESSION, [_write("t-1", K1), _write("t-2", K2)])
    CASEWORK_ACTS.replay(SESSION, casework_acts.UPDATE_TASK_TOOL, {})
    CASEWORK_ACTS.replay(SESSION, casework_acts.UPDATE_TASK_TOOL, {})
    assert [(r["item_key"], r["event"]) for r in rows] == [(K1, "write_failed")]
    assert "landed" not in rows[0]


def test_a_malformed_write_is_never_queued(rows):
    bad = TaskWrite(
        task_id="t-1",
        staff_id="s",
        item_key="k",
        matter_id=None,
        skill="x",
        is_completed=True,
        assignee_ids=("s2",),
    )
    assert CASEWORK_ACTS.load(SESSION, [bad]) == 0


# ---------------------------------------------------------------------------
# Through the trust gate
# ---------------------------------------------------------------------------


trust = load_plugin("hermes-smd-trust")
enforce = trust.enforce


def test_the_gate_replays_and_a_refused_ceiling_is_write_failed(rows, monkeypatch):
    CASEWORK_ACTS.load(SESSION, [_write()])
    monkeypatch.setattr(
        enforce,
        "_evaluate_tool_call",
        lambda *a, **k: {"action": "block", "message": "Refused: internal_write is refused"},
    )
    args = {"task_id": "model-chosen"}
    verdict = enforce.evaluate_tool_call(
        casework_acts.UPDATE_TASK_TOOL, args, "pilot", session_id=SESSION
    )
    assert verdict["action"] == "block"
    assert args["task_id"] == "t-1"
    assert [(r["event"], r["landed"]) for r in rows] == [("write_failed", False)]


def test_the_gate_refuses_beyond_the_queue(rows, monkeypatch):
    CASEWORK_ACTS.load(SESSION, [_write()])
    monkeypatch.setattr(enforce, "_evaluate_tool_call", lambda *a, **k: None)
    assert (
        enforce.evaluate_tool_call(casework_acts.UPDATE_TASK_TOOL, {}, "p", session_id=SESSION)
        is None
    )
    trust.on_post_tool_call(
        tool_name=casework_acts.UPDATE_TASK_TOOL,
        session_id=SESSION,
        tool_call_id="tc-7",
        result="{}",
    )
    verdict = enforce.evaluate_tool_call(
        casework_acts.UPDATE_TASK_TOOL, {"task_id": "t-9"}, "p", session_id=SESSION
    )
    assert verdict["action"] == "block"
    assert "no task update waiting" in verdict["message"]
    assert [r["event"] for r in rows] == ["completed"]


def test_other_tools_are_untouched_by_a_queue(rows, monkeypatch):
    CASEWORK_ACTS.load(SESSION, [_write()])
    seen = {}
    monkeypatch.setattr(
        enforce, "_evaluate_tool_call", lambda name, args, *a, **k: seen.update(args)
    )
    enforce.evaluate_tool_call("mcp_smokeball_create_task", {"subject": "x"}, "p", SESSION)
    assert seen == {"subject": "x"}
    assert CASEWORK_ACTS.pending(SESSION) == 1


# ---------------------------------------------------------------------------
# reply_verdicts
# ---------------------------------------------------------------------------


class _Config:
    def sender_on_roster(self, address):
        return address == ATTORNEY


def _raise_row(n, key, task, action="close", *, event="proposed", thread=THREAD, ref=REF, **p):
    payload = {"action": action, "staff_id": "staff-atty", "class": "done", **p}
    return {
        "ts": "2026-09-28T15:07:00Z",
        "skill": "task-list-keeper",
        "matter_id": "m-104",
        "item_key": key,
        "event": event,
        "n": n,
        "kind": "task" if task else "date",
        "source_id": task or "ev-1",
        "dispatch_ref": ref,
        "thread_ref": thread,
        "payload": payload,
    }


def _ledger(tmp_path, rows_):
    path = tmp_path / "casework-ledger.jsonl"
    path.write_text("".join(json.dumps(r) + "\n" for r in rows_), encoding="utf-8")
    return str(path)


@pytest.fixture
def says(reader):
    """Record a reply whose reading is ``answers`` (see ``conftest.StubReader``)."""

    def reply(answers, *, address=ATTORNEY):
        reader.says = answers
        _reply_origin(address=address)

    return reply


def _reply_origin(*, address=ATTORNEY):
    inbound.SESSION_INBOUND_ORIGIN.record(
        REPLY_SESSION,
        inbound.InboundOrigin(
            sender_address=address,
            message_id="msg-r",
            conversation_id=THREAD,
            reply_text="their words",
        ),
    )


def _answer(path, broker, fallthrough=lambda: json.dumps({"status": "digest"})):
    return json.loads(
        casework.reply_verdicts(
            session_id=REPLY_SESSION,
            load_config=_Config,
            verified_acker=lambda _s: {"name": "Dana Whitfield", "key": "k" * 64},
            append=lambda event: broker.append(event) or {"ok": True},
            fallthrough=fallthrough,
            casework_ledger_path=path,
        )
    )


def _three(tmp_path):
    return _ledger(
        tmp_path,
        [
            _raise_row(1, K1, "t-1"),
            _raise_row(2, K2, "t-2"),
            _raise_row(3, K3, "t-3", "reassign", to_staff_id="staff-para"),
        ],
    )


def test_two_approved_and_one_held_changes_exactly_the_approved_tasks(tmp_path, rows, says):
    path = _three(tmp_path)
    says({1: "approve", 2: "hold", 3: "approve"})
    broker: list = []
    out = _answer(path, broker)
    assert out["status"] == "writes_queued" and out["writes"] == 2
    assert [(e["event"], e.get("n"), e["item_key"]) for e in broker] == [
        ("approved", 1, K1),
        ("held", 2, K2),
        ("kept", None, K2),
        ("approved", 3, K3),
    ]
    verdicts = [e for e in broker if e["event"] in ("approved", "held")]
    assert all(e["decided_by"]["name"] == "Dana Whitfield" for e in verdicts)
    assert all(e["thread_ref"] == THREAD for e in verdicts)
    assert all("dispatch_ref" not in e and "step" not in e for e in verdicts)
    executed = []
    for _ in range(2):
        args = {"task_id": "model-chosen"}
        CASEWORK_ACTS.replay(REPLY_SESSION, casework_acts.UPDATE_TASK_TOOL, args)
        executed.append(args)
        CASEWORK_ACTS.on_post_tool(
            casework_acts.UPDATE_TASK_TOOL, REPLY_SESSION, {"tool_call_id": "tc"}
        )
    assert executed == [
        {"task_id": "t-1", "staff_id": "staff-atty", "is_completed": True},
        {"task_id": "t-3", "staff_id": "staff-atty", "assignee_ids": ["staff-para"]},
    ]
    assert (
        CASEWORK_ACTS.replay(REPLY_SESSION, casework_acts.UPDATE_TASK_TOOL, {}).refusal is not None
    )
    final = _answer(path, broker)
    assert final["status"] == "done"
    assert final["confirmation_text"] == "Got it. Closed 1. Reassigned 3. Leaving 2 as it is."


@pytest.mark.parametrize(
    ("line", "error", "text"),
    [
        (
            1,
            "Smokeball PUT /tasks/t-1 -> HTTP 400: bad",
            "I couldn't update 1 in Smokeball just now, so it is unchanged.",
        ),
        (
            1,
            "ReadTimeout: timed out",
            "Smokeball did not confirm the change to 1, so it may still be open.",
        ),
        (
            3,
            "ReadTimeout: timed out",
            "Smokeball did not confirm the change to 3, so it may not have been reassigned.",
        ),
    ],
    ids=["refused", "close-unknown", "reassign-unknown"],
)
def test_a_failed_write_is_named_in_the_confirmation(tmp_path, rows, says, line, error, text):
    path = _three(tmp_path)
    says({line: "approve"})
    broker: list = []
    _answer(path, broker)
    CASEWORK_ACTS.replay(REPLY_SESSION, casework_acts.UPDATE_TASK_TOOL, {})
    CASEWORK_ACTS.on_post_tool(
        casework_acts.UPDATE_TASK_TOOL, REPLY_SESSION, {"result": json.dumps({"error": error})}
    )
    assert _answer(path, broker)["confirmation_text"] == f"Got it. {text}"


@pytest.mark.parametrize(
    ("answers", "status", "text"),
    [
        (
            {2: "unclear"},
            "done",
            "I couldn't tell whether to go ahead with 2, so it is unchanged.",
        ),
        ({}, "not_an_answer", ""),
        (
            None,
            "unread",
            "I couldn't read your answer, so nothing has changed and the list is still open.",
        ),
    ],
)
def test_no_clear_answer_writes_nothing(tmp_path, rows, says, answers, status, text):
    path = _three(tmp_path)
    says(answers)
    broker: list = []
    out = _answer(path, broker)
    assert (out["status"], out["confirmation_text"]) == (status, text)
    assert broker == [] and CASEWORK_ACTS.pending(REPLY_SESSION) == 0


@pytest.mark.parametrize(
    ("before", "again", "text"),
    [
        (
            ["approved"],
            "approve",
            "Smokeball did not confirm the change to 1, so it may still be open.",
        ),
        (
            ["approved", "write_failed"],
            "approve",
            "Smokeball did not confirm the change to 1, so it may still be open.",
        ),
        (["approved", "completed"], "approve", "I already had your answer on 1."),
        (["held"], "hold", "I already had your answer on 1."),
    ],
    ids=["no-outcome", "unknown", "made", "held"],
)
def test_a_second_answer_writes_nothing_and_says_what_is_known(
    tmp_path, rows, says, before, again, text
):
    raised = _raise_row(1, K1, "t-1")
    path = _ledger(tmp_path, [raised, *({**raised, "event": event} for event in before)])
    says({1: again})
    broker: list = []
    out = _answer(path, broker)
    assert (out["status"], out["confirmation_text"]) == ("done", f"Got it. {text}")
    assert broker == [] and CASEWORK_ACTS.pending(REPLY_SESSION) == 0


def test_an_unclear_line_does_not_stop_the_clear_one(tmp_path, rows, says):
    path, broker = _three(tmp_path), []
    says({1: "approve", 2: "unclear"})
    assert _answer(path, broker)["writes"] == 1
    assert [e["item_key"] for e in broker] == [K1]
    assert _close_one(path, broker)["confirmation_text"] == (
        "Got it. Closed 1. I couldn't tell whether to go ahead with 2, so it is unchanged."
    )


def test_the_reader_is_told_what_a_yes_to_each_line_does(tmp_path, rows, says, reader):
    """FALSIFIER: ask about the line alone and a yes to a hand-off reads as a yes to a close."""
    sent_lines.record(REF, {1: "matter 2026-PI-104: Memo to file", 3: "2026-PI-104: Call"})
    says({})
    _answer(_three(tmp_path), [])
    [asked] = reader.asked
    assert [(a["text"], a["does"]) for a in asked] == [
        ("1. matter 2026-PI-104: Memo to file", "Close the task"),
        ("2. line 2 of the list", "Close the task"),
        ("3. 2026-PI-104: Call", "Reassign the task"),
    ]
    assert asked[0]["allowed"] == ["approve", "hold", "unclear", "not_an_answer"]


def test_a_thread_with_two_lists_acts_only_on_the_one_answered(tmp_path, rows, says):
    broker: list = []
    both = _ledger(tmp_path, [_raise_row(1, K1, "t-1"), _raise_row(1, K9, "t-9", ref="f" * 32)])
    says({1: "approve"})
    assert _answer(both, broker)["status"] == "ambiguous_thread"
    says({})
    assert _answer(both, broker)["confirmation_text"] == ""
    assert broker == []
    path = _ledger(tmp_path, [_raise_row(1, K1, "t-1"), _raise_row(2, K9, "t-9", ref="f" * 32)])
    says({2: "approve"})
    assert _answer(path, broker)["writes"] == 1
    assert [e["item_key"] for e in broker] == [K9]


def test_a_thread_with_no_casework_rows_falls_through(tmp_path, rows, says):
    path = _ledger(tmp_path, [_raise_row(1, K1, "t-1", thread="another-thread")])
    says({})
    assert _answer(path, [])["status"] == "digest"


def test_an_off_roster_sender_gets_nothing(tmp_path, rows, says):
    path = _three(tmp_path)
    says({1: "approve"}, address="stranger@elsewhere.example")
    broker: list = []
    out = _answer(path, broker)
    assert out["status"] == "not_rostered" and out["confirmation_text"] == ""
    assert broker == []


def test_an_answered_line_is_not_acted_on_twice(tmp_path, rows, says):
    rows_ = [_raise_row(1, K1, "t-1"), _raise_row(2, K2, "t-2")]
    rows_.append(
        {
            "ts": "2026-09-28T16:00:00Z",
            "event": "approved",
            "item_key": K1,
            "n": 1,
            "thread_ref": THREAD,
            "skill": "x",
        }
    )
    path = _ledger(tmp_path, rows_)
    says({1: "approve", 2: "approve"})
    broker: list = []
    out = _answer(path, broker)
    assert out["writes"] == 1
    assert [e["item_key"] for e in broker] == [K2]


def test_an_approved_step_is_returned_for_the_router(tmp_path, rows, says):
    step = {
        "catalog_id": "witness_list_finalize",
        "skill": "trial-binder-assembler",
        "level": "prepares",
        "params": {"document": "witness list"},
    }
    path = _ledger(
        tmp_path,
        [
            _raise_row(1, K_DATE, None, "step", event="briefed", step=step),
            _raise_row(2, K_DATE, None, "step", event="briefed", step={**step, "level": "handles"}),
        ],
    )
    says({1: "approve", 2: "hold"})
    broker: list = []
    out = _answer(path, broker)
    assert out["status"] == "done"
    assert out["steps_to_run"] == [
        {
            "n": 1,
            "catalog_id": "witness_list_finalize",
            "skill": "trial-binder-assembler",
            "level": "prepares",
            "matter_id": "m-104",
            "params": {"document": "witness list"},
        }
    ]
    assert out["confirmation_text"] == (
        "Got it. I'll prepare 1 and send it to you for review. Leaving 2 as it is."
    )
    approved = next(e for e in broker if e["event"] == "approved")
    assert approved["n"] == 1 and approved["kind"] == "date" and "step" not in approved


def test_the_tool_schemas_take_no_ids():
    assert casework.EMPTY_SCHEMA["properties"] == {}


# ---------------------------------------------------------------------------
# A reply's confirmation names what it closed or started (shared/sent_lines.py)
# ---------------------------------------------------------------------------


def _close_one(path, broker):
    CASEWORK_ACTS.replay(REPLY_SESSION, casework_acts.UPDATE_TASK_TOOL, {})
    CASEWORK_ACTS.on_post_tool(casework_acts.UPDATE_TASK_TOOL, REPLY_SESSION, {"tool_call_id": "t"})
    return _answer(path, broker)


def test_a_legacy_list_with_no_kept_labels_confirms_by_number(tmp_path, rows, says):
    # Rows written before labels were kept: nothing under their dispatch_ref.
    path = _three(tmp_path)
    says({1: "approve"})
    broker: list = []
    _answer(path, broker)
    assert _close_one(path, broker)["confirmation_text"] == "Got it. Closed 1."
