"""The four responses: their words, once each across a kill, and "Here it is." after the act it reports."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from document_deliverables.runs.core import declaration, effects, intake, responses, store
from document_deliverables.runs.core.runtime import Runtime
from document_deliverables.runs.reference.scenarios.schema import Said
from document_deliverables.runs.standins.doorway import StandinDoorway
from document_deliverables.runs.standins.responder import FileResponder
from document_deliverables.runs.tests._support import make_runtime

NOW = 1_800_000_000.0


def _submit(rt: Runtime, reply_to: str | None = "someone") -> int:
    return intake.submit(
        rt.store, rt.registry, kind="quick_answer", inputs={"question": "q"}, routine_id="r", reply_to=reply_to, now=NOW
    )


def _sent(rt: Runtime) -> list[str]:
    responder = rt.ports.responder
    assert isinstance(responder, FileResponder)
    return [s["idem_key"] for s in responder.sent()]


def test_the_words() -> None:
    raw = {
        "kind": "k",
        "version": 1,
        "cost": {"cap_micros": 1},
        "step": [{"id": "s", "mode": "code"}],
        "questions": {"example_needed": {"text": "an example of a report."}},
        "reasons": {"not_approved": {"text": "the posting was not approved."}},
    }
    decl = declaration.parse(raw)
    assert responses.question_text(decl, "example_needed") == "an example of a report."
    assert responses.reason_text(decl, "not_approved") == "the posting was not approved."
    assert responses.reason_text(decl, "cost_declined") == responses.DEFAULT_REASON_TEXT["cost_declined"]
    assert not any(c.isdigit() for c in responses.question_text(decl, responses.COST_QUESTION))
    with pytest.raises(responses.UnknownQuestion):
        responses.question_text(decl, "favourite_colour")
    assert Said("got_it").response in responses.RESPONSES


def test_a_scheduled_task_is_told_nothing(rt: Runtime) -> None:
    task_id = _submit(rt, reply_to=None)
    assert rt.store.conn.execute("SELECT COUNT(*) FROM effects WHERE job_id = ?", (task_id,)).fetchone()[0] == 0
    task_id = _submit(rt)  # Falsifier: with someone to reply to, "Got it." is staged.
    assert rt.store.conn.execute("SELECT COUNT(*) FROM effects WHERE job_id = ?", (task_id,)).fetchone()[0] == 1


def test_staging_one_response_twice_keeps_one(rt: Runtime) -> None:
    task_id = _submit(rt)
    with rt.store.tx() as conn:
        again = responses.stage_got_it(conn, task_id, now=NOW)
    first = rt.store.conn.execute("SELECT id FROM effects WHERE job_id = ?", (task_id,)).fetchall()
    assert [r[0] for r in first] == [again]


@pytest.mark.parametrize("attempted", [1, 0])
def test_a_response_performed_before_a_kill_is_not_sent_again(tmp_path: Path, attempted: int) -> None:
    """The kill lands after the responder delivered and before the runner marked it. With the
    ``attempted`` mark the runner looks it up and confirms; without it (the falsifier) it sends twice."""
    rt = make_runtime(tmp_path)
    task_id = _submit(rt)
    key = responses.idem_key(task_id, 1, "got_it")
    rt.ports.responder.send(key, "someone", {"which": "got_it", "code": None, "text": responses.GOT_IT})
    with rt.store.tx() as conn:
        conn.execute("UPDATE effects SET attempted = ? WHERE idem_key = ?", (attempted, key))
    effects.send_outbox(rt)
    assert _sent(rt).count(key) == (1 if attempted else 2)
    assert rt.store.conn.execute("SELECT state FROM effects WHERE idem_key = ?", (key,)).fetchone()[0] == "confirmed"


def _stage_act(rt: Runtime, task_id: int, state: str) -> int:
    with rt.store.tx() as conn:
        cur = conn.execute(
            "INSERT INTO effects (job_id, generation, step, idem_key, act, verb, target, payload_json, state, "
            "staged_at, updated_at) VALUES (?, 1, 'post', ?, 'act', 'post_entry', 'board', ?, ?, ?, ?)",
            (task_id, f"{task_id}:1:post:post_entry", json.dumps({"entry": "e"}), state, NOW, NOW),
        )
    return int(cur.lastrowid or 0)


@pytest.mark.parametrize("wait_for_act", [True, False])
def test_here_it_is_waits_for_the_act_it_reports(rt: Runtime, wait_for_act: bool) -> None:
    task_id = _submit(rt)
    effects.send_outbox(rt)
    act = _stage_act(rt, task_id, "held")
    with rt.store.tx() as conn:
        responses.stage_here_it_is(conn, task_id, (act,) if wait_for_act else (), now=NOW)
    effects.send_outbox(rt)
    here = responses.idem_key(task_id, 1, "here_it_is")
    # Falsifier: with no ``needs`` the same "Here it is." goes out while the act is still held.
    assert (here in _sent(rt)) is (not wait_for_act)
    if wait_for_act:
        with rt.store.tx() as conn:
            conn.execute("UPDATE effects SET state = 'pending' WHERE id = ?", (act,))
        effects.send_outbox(rt)
        doorway = rt.ports.doorway
        assert isinstance(doorway, StandinDoorway)
        assert doorway.applied_count(f"{task_id}:1:post:post_entry") == 1
        assert _sent(rt).count(here) == 1


def test_nothing_is_told_while_the_task_is_in_help(rt: Runtime) -> None:
    task_id = _submit(rt)
    with rt.store.tx() as conn:
        store.transition(conn, task_id, "running", "claimed", now=NOW, bump_epoch=True)
        store.transition(conn, task_id, "waiting_help", "help_requested", now=NOW)
    effects.send_outbox(rt)
    assert _sent(rt) == []
    with rt.store.tx() as conn:  # Falsifier: once help hands the task back, it is sent.
        store.transition(conn, task_id, "queued", "help_cleared", now=NOW)
    effects.send_outbox(rt)
    assert _sent(rt) == [responses.idem_key(task_id, 1, "got_it")]
