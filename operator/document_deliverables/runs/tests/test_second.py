"""The second agent's code decisions (core/second.py), each against the input that decides it: what makes an
answer usable, where the cause on the fix list comes from, when a step that came back the same goes to a person,
and the key space a plug-in may not use."""

from __future__ import annotations

import json
import sqlite3
from types import SimpleNamespace
from typing import Any

import pytest

from document_deliverables.runs.core import schema, second, work
from document_deliverables.runs.core.runtime import CtxRefused

RERUN = {"decision": "rerun", "note": "Write result.json last.", "cause": "brief_unclear", "seen": "s"}


def test_a_rerun_with_a_usable_note_is_a_rerun() -> None:
    got = second.check_answer(RERUN, [], "bad_exit")
    assert (got["decision"], got["note"], got["cause"]) == ("rerun", RERUN["note"], "brief_unclear")


@pytest.mark.parametrize(
    "answer",
    [
        None,
        "rerun",
        {**RERUN, "note": ""},
        {**RERUN, "note": "   "},
        {**RERUN, "note": 7},
        {**RERUN, "note": "x" * (second.NOTE_MAX + 1)},
        {**RERUN, "decision": "ask"},
    ],
    ids=["none", "not_an_object", "empty", "blank", "not_text", "too_long", "ask"],
)
def test_anything_but_a_rerun_with_a_note_of_its_own_is_cannot(answer: Any) -> None:
    assert second.check_answer(answer, [], "bad_exit")["decision"] == "cannot"


def test_the_same_note_again_in_other_spacing_is_cannot() -> None:
    earlier = [second._hash(RERUN["note"])]
    again = {**RERUN, "note": "Write  result.json\nlast."}
    assert second.check_answer(again, earlier, "bad_exit")["decision"] == "cannot"
    assert second.check_answer({**RERUN, "note": "Another note."}, earlier, "bad_exit")["decision"] == "rerun"


@pytest.mark.parametrize(
    ("tried", "want"),
    [
        ("timeout", "ran_out_of_time"),
        ("no result.json", "output_shape"),
        ("listed_not_made", "output_shape"),
        ("no_request_list", "output_shape"),
        ("bad_exit", "brief_unclear"),
        ("no_output", "brief_unclear"),
        ("failed", "unknown"),
    ],
)
def test_the_cause_is_codes_where_code_knows_it_and_the_agents_label_only_for_a_failed_run(
    tried: str, want: str
) -> None:
    assert second.check_answer(RERUN, [], tried)["cause"] == want


def test_a_label_outside_the_list_is_unknown() -> None:
    assert second.check_answer({**RERUN, "cause": "the moon"}, [], "bad_exit")["cause"] == "unknown"


def test_the_seen_line_is_cut_to_its_length() -> None:
    assert len(second.check_answer({**RERUN, "seen": "y" * 999}, [], "bad_exit")["seen"]) == second.SEEN_MAX


def _db() -> sqlite3.Connection:
    conn = sqlite3.connect(":memory:", isolation_level=None)
    conn.row_factory = sqlite3.Row
    schema.migrate(conn)
    return conn


def _call(conn: sqlite3.Connection, call_id: int, *, consult: bool) -> None:
    usage = {work.SECOND_RUN: True} if consult else {work.WORK_RUN: True}
    reply = {"content": {}, "cost_micros": 1, "usage": usage}
    conn.execute(
        "INSERT INTO calls (id, job_id, generation, step, step_input_hash, call_key, request_hash, price, reserved, "
        "settled, reply_json, created_at) VALUES (?, 1, 1, 'draft', 'h', 'k', ?, 1, 1, 1, ?, 0)",
        (call_id, f"r{call_id}", json.dumps(reply)),
    )


def test_a_step_that_ran_nothing_since_the_last_consult_is_not_consulted_again() -> None:
    conn = _db()
    _call(conn, 1, consult=False)
    _call(conn, 2, consult=True)
    row = {"second_json": json.dumps({"call": 2})}
    run = SimpleNamespace(task_id=1, step=SimpleNamespace(id="draft"))
    assert not second._ran_since(conn, run, row)  # type: ignore[arg-type]
    _call(conn, 3, consult=True)  # another consult is not the step's own run
    assert not second._ran_since(conn, run, row)  # type: ignore[arg-type]
    _call(conn, 4, consult=False)
    assert second._ran_since(conn, run, row)  # type: ignore[arg-type]


def test_a_tried_line_a_run_again_cannot_change_is_never_consulted() -> None:
    decl = SimpleNamespace(second_stops=("work_failed",))
    run = SimpleNamespace(claim=SimpleNamespace(decl=decl))
    rt = SimpleNamespace(store=SimpleNamespace(conn=None))
    assert second.why_not(rt, run, "work_failed", "output_not_stored") == "not_fixable"  # type: ignore[arg-type]
    assert second.why_not(rt, run, "blocked", "bad_exit") == "not_marked"  # type: ignore[arg-type]


def test_a_plug_in_may_not_ask_a_work_run_in_the_second_agents_key_space() -> None:
    with pytest.raises(CtxRefused, match="second-"):
        work.ctx_work(None, None, "second-1", "brief", [], 30)  # type: ignore[arg-type]
