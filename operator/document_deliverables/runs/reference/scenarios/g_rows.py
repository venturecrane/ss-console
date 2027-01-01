"""Rows for the second agent: before a step that asked for help goes to a person, the runner may consult a
second agent, which sends the step back to run with a note or answers cannot (core/second.py).

Vocabulary and decisions D44 to D46: schema_second.py. Every value is made up.
"""

from __future__ import annotations

from .schema import Act, AdvanceClock, HelperClear, Obstacle, Said, Scenario
from .schema_batch import DEFER_USAGE_LIMIT_S, DrainInCall
from .schema_second import DRAFT_COST_MICROS, SECOND_COST_MICROS, SecondExpect

_D, _S = DRAFT_COST_MICROS, SECOND_COST_MICROS
_START = ("submitted", "response_sent", "claimed")
_DRAFT_TO_DELIVER = ("step_committed", "step_committed")
_SEND_AND_FINISH = ("effect_staged", "effect_sent", "effect_confirmed", "response_sent", "finished")
_DONE = (Said("got_it"), Said("here_it_is"))
_ASKED = (Said("got_it"),)
_FILED = (Act("file_note", 1, "confirmed"),)
_HELP = (Obstacle("draft", "work_failed"),)
_RERUN_A = {
    "decision": "rerun",
    "note": "Write the summary section before the exhibits.",
    "cause": "unknown",
    "seen": "x",
}
_RERUN_B = {"decision": "rerun", "note": "Keep each exhibit to one page.", "cause": "unknown", "seen": "y"}
# A row that ends in help fails every draft run: a run made again after a kill fails as well.
_ALWAYS = 9
_CANNOT = {"decision": "cannot", "note": "", "cause": "input_missing", "seen": "the matter has no records"}


def _inputs(fails: int, answers: list, *, code: str = "bad_exit", second_codes: list | None = None) -> dict:
    return {"fails": fails, "code": code, "answers": answers, "second_codes": second_codes or []}


def _finished(events: tuple[str, ...], spend: int, **kw) -> SecondExpect:
    return SecondExpect(
        state="finished",
        events=events,
        responses=_DONE,
        acts=_FILED,
        spend_min=spend,
        spend_max=spend,
        **kw,
    )


def _in_help(events: tuple[str, ...], spend: int, **kw) -> SecondExpect:
    return SecondExpect(
        state="waiting_help",
        events=events,
        responses=_ASKED,
        obstacles=_HELP,
        spend_min=spend,
        spend_max=spend,
        **kw,
    )


ROWS: tuple[Scenario, ...] = (
    Scenario(
        id="g_second_rerun_finishes",
        title="The draft run fails; the second agent sends it back with a note, the rerun reads the note and the "
        "task finishes with nobody asked",
        kind="advised",
        inputs=_inputs(1, [_RERUN_A]),
        expect=_finished(
            _START + ("second_cleared", "claimed") + _DRAFT_TO_DELIVER + _SEND_AND_FINISH,
            2 * _D + _S,
            draft_runs=2,
            second_runs=1,
            second_rounds=1,
            note_reached=True,
        ),
    ),
    Scenario(
        id="g_second_cannot_then_person",
        title="The second agent answers cannot: help opens as before; the person's clearance reruns the draft and "
        "never reaches its brief",
        kind="advised",
        inputs=_inputs(1, [_CANNOT]),
        script=(HelperClear(clearance="a person's words"),),
        expect=_finished(
            _START
            + ("second_declined", "help_requested", "help_cleared", "claimed")
            + _DRAFT_TO_DELIVER
            + _SEND_AND_FINISH,
            2 * _D + _S,
            obstacles=_HELP,
            draft_runs=2,
            second_runs=1,
            second_rounds=0,
            note_reached=False,
        ),
    ),
    Scenario(
        id="g_second_unusable_answer",
        title="The second agent writes something that is not JSON: taken as cannot, help opens",
        kind="advised",
        inputs=_inputs(_ALWAYS, ["this is not json"]),
        expect=_in_help(_START + ("second_declined", "help_requested"), _D + _S, draft_runs=1, second_runs=1),
    ),
    Scenario(
        id="g_second_note_too_long",
        title="A rerun whose note is longer than the runner takes is cannot: help opens",
        kind="advised",
        inputs=_inputs(_ALWAYS, [{**_RERUN_A, "note": "x" * 1201}]),
        expect=_in_help(_START + ("second_declined", "help_requested"), _D + _S, draft_runs=1, second_runs=1),
    ),
    Scenario(
        id="g_second_same_note_twice",
        title="The rerun fails again and the second agent gives the same note: cannot, help opens",
        kind="advised",
        inputs=_inputs(3, [_RERUN_A, {**_RERUN_A, "seen": "again"}]),
        expect=_in_help(
            _START + ("second_cleared", "claimed", "second_declined", "help_requested"),
            2 * _D + 2 * _S,
            draft_runs=2,
            second_runs=2,
            second_rounds=1,
        ),
    ),
    Scenario(
        id="g_second_rounds_used_then_person",
        title="Two rounds used: the third failure goes to a person with no consult, as a first round trip, and the "
        "person's clearance finishes it",
        kind="advised",
        inputs=_inputs(3, [_RERUN_A, _RERUN_B]),
        script=(HelperClear(clearance="cleared by a person"),),
        expect=_finished(
            _START
            + ("second_cleared", "claimed") * 2
            + ("help_requested", "help_cleared", "claimed")
            + _DRAFT_TO_DELIVER
            + _SEND_AND_FINISH,
            4 * _D + 2 * _S,
            obstacles=_HELP,
            draft_runs=4,
            second_runs=2,
            second_rounds=2,
            note_reached=False,
        ),
    ),
    Scenario(
        id="g_second_not_marked",
        title="A stop the kind does not mark goes to a person with no consult",
        kind="advised",
        inputs=_inputs(_ALWAYS, [_RERUN_A], code="blocked"),
        expect=SecondExpect(
            state="waiting_help",
            events=_START + ("help_requested",),
            responses=_ASKED,
            obstacles=(Obstacle("draft", "blocked"),),
            spend_min=_D,
            spend_max=_D,
            draft_runs=1,
            second_runs=0,
        ),
    ),
    Scenario(
        id="g_second_not_fixable",
        title="A run whose files the runner refused to keep is made, and refused, the same again: no consult",
        kind="advised",
        inputs=_inputs(_ALWAYS, [_RERUN_A], code="output_not_stored"),
        expect=_in_help(_START + ("help_requested",), _D, draft_runs=1, second_runs=0),
    ),
    Scenario(
        id="g_second_not_while_draining",
        title="A drain asked while the draft run is with the worker: its failure goes to a person, no consult is "
        "started on a runner that is stopping",
        kind="advised",
        inputs=_inputs(_ALWAYS, [_RERUN_A]),
        script=(DrainInCall(call=1, when="during:draft"),),
        kill_matrix=False,
        expect=_in_help(_START + ("help_requested",), _D, draft_runs=1, second_runs=0),
    ),
    Scenario(
        id="g_second_no_room",
        title="The task's room cannot cover the consult and the run it would set aside: no consult, no cost "
        "question, help opens",
        kind="advised",
        inputs=_inputs(_ALWAYS, [_RERUN_A]),
        cost_cap_micros=_D + 100_000 + _D - 1,
        expect=_in_help(_START + ("help_requested",), _D, draft_runs=1, second_runs=0),
    ),
    Scenario(
        id="g_second_room_just_enough",
        title="The task's room covers the consult and the run it sets aside exactly: the consult is made",
        kind="advised",
        inputs=_inputs(_ALWAYS, [_CANNOT]),
        cost_cap_micros=_D + 100_000 + _D,
        expect=_in_help(_START + ("second_declined", "help_requested"), _D + _S, draft_runs=1, second_runs=1),
    ),
    Scenario(
        id="g_second_usage_limit_waits",
        title="The consult meets a usage limit: the task waits, nobody is asked, and after the wait the consult "
        "is made again and its rerun finishes the task",
        kind="advised",
        inputs=_inputs(1, [_RERUN_A], second_codes=["usage_limit"]),
        script=(AdvanceClock(seconds=DEFER_USAGE_LIMIT_S),),
        expect=_finished(
            _START + ("step_deferred", "claimed", "second_cleared", "claimed") + _DRAFT_TO_DELIVER + _SEND_AND_FINISH,
            2 * _D + _S,
            draft_runs=2,
            second_runs=2,
            second_rounds=1,
            note_reached=True,
        ),
    ),
)
