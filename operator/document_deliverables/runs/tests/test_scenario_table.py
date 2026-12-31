"""Tests of the scenario TABLE itself. They need no runner and pass before one exists."""

from __future__ import annotations

from dataclasses import replace

import pytest

from document_deliverables.runs.reference import scenarios
from document_deliverables.runs.reference.scenarios import schema, schema_agent
from document_deliverables.runs.reference.scenarios.schema import (
    Act,
    AnswerClient,
    Calls,
    Expect,
    KillAt,
    Obstacle,
    Said,
    Scenario,
    Signal,
)

ROWS = scenarios.ALL

# Every requirement of the plan (docs/plans/document-deliverables/piece-1-frame.md) -> the rows that cover it.
COVERAGE: dict[str, tuple[str, ...]] = {
    "batches: six batches settle, each reserving its own ceiling": ("f_batches_all_settle",),
    "batches: kill mid-batch, settled batches replay free": ("f_batches_kill_during_batch_4",),
    "batches: drain at a batch boundary and during a run": (
        "f_batches_drain_after_batch_2",
        "f_batches_drain_during_batch_2",
    ),
    "batches: usage limit and no time left are not settled": (
        "f_batches_usage_limit_waits",
        "f_batches_usage_limit_then_runs",
        "f_batches_no_time_left_then_runs",
    ),
    "batches: an ordinary bad run goes to help; a clearance re-runs only it": (
        "f_batches_bad_result_twice_help",
        "f_batches_bad_result_cleared",
    ),
    "batches: cap below one ceiling, yes, earlier batches replay free": ("f_batches_cap_before_batch_5",),
    "kept: a code step keeps a 40 MiB file; over 256 MiB is refused": (
        "f_batches_keeps_40_mib_exhibit",
        "f_batches_exhibit_over_ceiling_refused",
    ),
    "example 1: quick request answered once each": ("lead_quick_answer",),
    "example 1: answered while another job's long step runs": ("lead_quick_answer_beside_long_step",),
    "example 2: no library example, asked, filed and read back": ("b_paper_asks_for_example",),
    "example 3: never answered past the deadline": ("b_paper_example_never_sent",),
    "example 4: held act refused by the approver": ("lead_posting_refused",),
    "example 5: cost limit, yes": ("lead_cost_limit_yes",),
    "example 5: cost limit, no": ("lead_cost_limit_no",),
    "example 6: blocked three times, step-in": ("b_blocked_three_times_step_in",),
    "example 7: re-run with a refinement": ("a_rerun_shorter",),
    "example 7: re-run after the client's system gained a record": ("a_rerun_after_new_record",),
    "also: approver approves, held act goes out once": ("b_posting_approved",),
    "also: help cleared once and handed back": ("b_help_cleared_once",),
    "also: step-in never answered": ("b_step_in_unanswered",),
    "also: stop mid-step": ("b_stop_mid_step",),
    "also: stop during a wait": ("b_stop_during_wait",),
    "also: drain mid-step, restart compatible": ("c_drain_compatible",),
    "also: drain mid-step, restart incompatible": ("c_drain_incompatible", "c_drain_step_removed"),
    "also: the allowance, not the cap, is the limit": ("a_allowance_limit",),
    "also: cap reached with presumed spend": ("a_cap_with_presumed_spend",),
    "also: a filing whose read-back does not match": ("a_readback_mismatch",),
    "also: a scheduled job with no one to reply to": ("lead_scheduled_no_reply",),
    "also: every row re-run with a kill at each crash point": ("lead_quick_answer", "a_paper_files_and_reads_back"),
    "risk 1: client answer during waiting_help": ("b_answer_during_help",),
    "risk 2: approval after the wait expired": ("b_approval_after_expiry",),
    "risk 3: cost yes arriving twice": ("b_cost_yes_twice",),
    "risk 4: helper hands back with a re-run pending": ("b_rerun_pending_at_handback",),
    "risk 5: re-run while running": ("c_rerun_while_running",),
    "risk 6: kind removed while jobs wait": ("c_kind_removed_while_waiting",),
    "risk 7: two signals, one idem key, different payloads": ("b_signal_conflict",),
    "risk 8: store busy or disk full at commit": ("lead_store_busy_once", "lead_store_disk_full_once"),
    "risk 9: no-lookup and applied-then-raised receivers": (
        "a_no_lookup_send_finishes",
        "a_unknown_after_kill_no_lookup",
        "a_applied_then_raised_lookup",
        "a_applied_then_raised_no_lookup",
    ),
    "risk 10: different calls on the second attempt": ("a_vary_calls_second_attempt",),
    "risk 11: a check that fails on a planted wrong result": ("b_check_fails_planted",),
    "risk 12: a child that never returns": ("b_child_never_returns",),
    "design: re-run while queued": ("c_rerun_while_queued",),
    "design: re-run of a stopped job": ("c_rerun_of_stopped",),
    "design: re-run held during waiting_help": ("c_rerun_held_through_help",),
    "design: act staged at surfaces is a kind defect": ("c_act_at_surfaces_is_defect",),
    "design: declaration refused, unknown key": ("c_declaration_refused_unknown_key",),
    "design: declaration refused, undeclared effect verb": ("c_declaration_refused_undeclared_effect_verb",),
    "design: declaration refused, undeclared question code": ("c_declaration_refused_undeclared_question_code",),
    "design: declaration refused, a cycle": ("c_declaration_refused_step_cycle",),
    "design: declaration refused, agent step with no check": ("c_declaration_refused_agent_step_without_check",),
    "design: a step returns Retry": ("a_retry_once",),
    "design: help past its time limit becomes a step-in": ("b_help_time_limit_step_in",),
    "design: an act at the handles level goes out at once": ("a_posting_handles",),
    # Piece 2, step 1b (docs/plans/document-deliverables/piece-2-discovery-responses.md): the agent loop and kept files.
    "agent: finds the item in three turns and the job finishes": ("e_lookup_three_turns",),
    "agent: kill after turn 2 settled, turns 1 and 2 replay free": ("e_lookup_kill_after_second_turn_settled",),
    "agent: kill at call_returned mid-loop": ("e_lookup_kill_at_call_returned",),
    "agent: a tool not offered is an error result, not a crash": ("e_lookup_unknown_tool",),
    "agent: max_turns reached, retry, then help attempts_exhausted": ("e_lookup_max_turns",),
    "agent: drain between turns pauses at the turn boundary": ("e_lookup_drain_between_turns",),
    "agent: cost cap at a turn, yes, earlier turns replay free": ("e_lookup_cost_limit_at_turn",),
    "kept: a later generation reuses the step and reads its kept file": ("e_lookup_rerun_reads_kept_file",),
    "kept: a kept file whose source changed runs the step again": ("e_lookup_source_changed",),
}


def test_ids_unique() -> None:
    ids = [r.id for r in ROWS]
    assert len(ids) == len(set(ids)), sorted(i for i in ids if ids.count(i) > 1)


@pytest.mark.parametrize("row", ROWS, ids=lambda r: r.id)
def test_row_is_well_formed(row: Scenario) -> None:
    assert scenarios.problems(row) == []


def test_table_has_no_problems() -> None:
    assert scenarios.table_problems() == []


def test_vocabularies_are_closed_and_described() -> None:
    assert len(schema.STATES) == 8
    assert set(schema.TERMINAL_STATES) <= set(schema.STATES)
    assert schema.RESPONSES == ("got_it", "need_something", "here_it_is", "could_not")
    assert len(schema.CRASH_POINTS) == 10
    assert set(schema.REFERENCE_KINDS) == set(schema.KIND_SKETCHES)
    for table in (schema.EVENTS, schema.STOP_CODES, schema.REASON_CODES, schema.DECLARATION_DEFECTS):
        assert all(text.strip() for text in table.values())


def test_every_event_is_used_by_some_row() -> None:
    used = {ev for r in ROWS for ev in r.expect.events}
    assert set(schema.EVENTS) - used == set()


def test_most_rows_run_the_kill_matrix() -> None:
    rest = [r for r in ROWS if r.id not in scenarios.FRAME_BATCH_ROWS]
    assert sum(r.kill_matrix for r in rest) >= len(rest) - 6
    # The batch rows leave out two, each saying why: a kill with a batch in flight is the row itself,
    # and a 256 MiB file per crash point ends in help either way.
    batches = [r for r in ROWS if r.id in scenarios.FRAME_BATCH_ROWS]
    assert sum(not r.kill_matrix for r in batches) <= 2


@pytest.mark.parametrize("requirement", sorted(COVERAGE))
def test_requirement_is_covered(requirement: str) -> None:
    ids = COVERAGE[requirement]
    assert ids
    for row_id in ids:
        scenarios.by_id(row_id)


def test_kill_matrix_requirement_rows_run_the_matrix() -> None:
    for row_id in COVERAGE["also: every row re-run with a kill at each crash point"]:
        assert scenarios.by_id(row_id).kill_matrix


def test_frame_addition_rows_are_the_lookup_kind_and_named() -> None:
    rows = [r for r in ROWS if r.id in scenarios.FRAME_ADDITION_ROWS]
    assert len(rows) == 9 and {r.kind for r in rows} == {"lookup"}
    for requirement, ids in COVERAGE.items():
        if requirement.startswith(("agent:", "kept:")):
            assert set(ids) <= scenarios.FRAME_ADDITION_ROWS | scenarios.FRAME_BATCH_ROWS, requirement


def test_frame_batch_rows_are_the_batches_kind_and_named() -> None:
    rows = [r for r in ROWS if r.id in scenarios.FRAME_BATCH_ROWS]
    assert len(rows) == 12 and {r.kind for r in rows} == {"batches"}
    for requirement, ids in COVERAGE.items():
        if requirement.startswith("batches:"):
            assert set(ids) <= scenarios.FRAME_BATCH_ROWS, requirement


def test_turn_moment_round_trips_and_refuses_junk() -> None:
    assert schema_agent.parse_turn_moment(schema_agent.turn_moment("find", 2)) == ("find", 2)
    for junk in ("after_turn:find", "after_turn:find:0", "after_turn::2", "during:find", "after_turn:find:x"):
        assert schema_agent.parse_turn_moment(junk) is None, junk


def test_by_id_refuses_unknown() -> None:
    with pytest.raises(KeyError):
        scenarios.by_id("no_such_row")


def test_table_imports_nothing_from_the_runner() -> None:
    import ast
    from pathlib import Path

    here = Path(scenarios.__file__).parent
    for path in here.glob("*.py"):
        for node in ast.walk(ast.parse(path.read_text())):
            if isinstance(node, ast.ImportFrom) and node.level == 0:
                assert node.module in ("__future__", "dataclasses", "typing"), (path.name, node.module)
            if isinstance(node, ast.Import):
                pytest.fail(f"{path.name} imports {[a.name for a in node.names]}")


# Falsifiers: each takes a good row, breaks one thing, and asserts the validator names it.
_GOOD = scenarios.by_id("a_paper_files_and_reads_back")
_E = _GOOD.expect
_FALSIFIERS: dict[str, tuple[str, Scenario]] = {
    "unknown kind": ("kind:", replace(_GOOD, kind="mystery")),
    "unknown level": ("level:", replace(_GOOD, level="sometimes")),
    "ending not a state": ("state:", replace(_GOOD, expect=replace(_E, state="done"))),
    "could_not with no reason": (
        "reason:",
        replace(_GOOD, expect=replace(_E, state="could_not", events=_E.events[:-1] + ("could_not",))),
    ),
    "unknown event": ("event:", replace(_GOOD, expect=replace(_E, events=_E.events + ("vanished",)))),
    "unknown response": ("response:", replace(_GOOD, expect=replace(_E, responses=(Said("got_it"), Said("hi"))))),
    "question not declared": (
        "response:",
        replace(_GOOD, expect=replace(_E, responses=(Said("got_it"), Said("need_something", "favourite_colour")))),
    ),
    "here it is before the read-back": (
        "readback_order:",
        replace(
            _GOOD,
            expect=replace(
                _E,
                events=_E.events[:-5]
                + ("effect_staged", "response_sent", "effect_sent", "effect_confirmed", "finished"),
            ),
        ),
    ),
    "no reply_to but responses": ("reply_to:", replace(_GOOD, reply_to=None)),
    "sends do not match responses": (
        "response_count:",
        replace(_GOOD, expect=replace(_E, responses=(Said("got_it"),))),
    ),
    "scripted input outside the set": ("script:", replace(_GOOD, script=(object(),))),
    "answer to an undeclared question": ("script:", replace(_GOOD, script=(AnswerClient(code="nope", value="x"),))),
    "unknown crash point": ("script:", replace(_GOOD, kill_matrix=False, script=(KillAt(point="lunch"),))),
    "unknown moment": (
        "script:",
        replace(_GOOD, script=(AnswerClient(code="example_needed", value="x", when="later"),)),
    ),
    "unknown signal type": ("script:", replace(_GOOD, script=(Signal(idem_key="k", payload={"type": "wave"}),))),
    "scripted kill with the matrix on": ("kill_matrix:", replace(_GOOD, script=(KillAt(point="after_claim"),))),
    "unknown stop code": ("obstacle:", replace(_GOOD, expect=replace(_E, obstacles=(Obstacle("file", "tired"),)))),
    "act verb not declared": ("act:", replace(_GOOD, expect=replace(_E, acts=(Act("launch", 1, "confirmed"),)))),
    "paid calls on an unpaid step": ("calls:", replace(_GOOD, expect=replace(_E, paid_calls=(Calls("file", 1),)))),
    "spend bounds inverted": ("spend:", replace(_GOOD, expect=replace(_E, spend_min=5, spend_max=1))),
    "generation disagrees": ("generation:", replace(_GOOD, expect=replace(_E, generation=2))),
    "step-in flag disagrees": ("step_in:", replace(_GOOD, expect=replace(_E, step_in=True))),
    "terminal event missing": ("terminal:", replace(_GOOD, expect=replace(_E, events=_E.events[:-1]))),
    "input no step reads": ("inputs:", replace(_GOOD, inputs={**_GOOD.inputs, "colour": "red"})),
    "defect planted but not expected": ("defect:", replace(_GOOD, plant_defect="step_cycle")),
    "turn moment on a step the kind lacks": (
        "script:",
        replace(_GOOD, script=(AnswerClient(code="example_needed", value="x", when="after_turn:nowhere:2"),)),
    ),
    "lookup row expecting an undeclared verb": (
        "act:",
        replace(
            scenarios.by_id("e_lookup_three_turns"),
            expect=replace(scenarios.by_id("e_lookup_three_turns").expect, acts=(Act("file_note", 1, "confirmed"),)),
        ),
    ),
}


@pytest.mark.parametrize("case", sorted(_FALSIFIERS))
def test_validator_rejects_bad_row(case: str) -> None:
    prefix, bad = _FALSIFIERS[case]
    found = scenarios.problems(bad)
    assert any(p.startswith(prefix) for p in found), (case, found)


def test_validator_rejects_duplicate_ids() -> None:
    found = scenarios.table_problems((_GOOD, _GOOD))
    assert any(p.startswith("id:") for p in found)


def test_scheduled_row_expects_zero_responses() -> None:
    for row in ROWS:
        if row.reply_to is None:
            assert row.expect.responses == ()
            assert "response_sent" not in row.expect.events


def test_unused_expect_default_is_valid_shape() -> None:
    bare = Scenario(
        id="x",
        title="x",
        kind="quick_answer",
        inputs={"question": "q"},
        expect=Expect(state="queued", events=("submitted",)),
        reply_to=None,
    )
    assert scenarios.problems(bare) == []
