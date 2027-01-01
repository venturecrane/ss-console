"""Rows builder C makes pass: the declaration, kind versions, re-runs and drain."""

from __future__ import annotations

from .schema import (
    DECLARATION_DEFECTS,
    STANDIN_CALL_MICROS,
    STEP_IN_LIMIT_S,
    Act,
    AdvanceClock,
    AnswerClient,
    Calls,
    Drain,
    Expect,
    HelperClear,
    HelperSilent,
    Obstacle,
    RemoveKind,
    Rerun,
    RestartWithKindVersion,
    Said,
    Scenario,
    Stop,
    World,
)

_C = STANDIN_CALL_MICROS
_START = ("submitted", "response_sent", "claimed")
_SEND_AND_FINISH = ("effect_staged", "effect_sent", "effect_confirmed", "response_sent", "finished")
_DONE = (Said("got_it"), Said("here_it_is"))
_SENT = (Act("send_message", 1, "confirmed"),)
_PAUSED = _START + ("step_committed", "paused_for_release")  # prepare saved, work paused by the drain
_REDO_WORK = ("step_reused", "step_committed", "step_committed") + _SEND_AND_FINISH  # prepare, work, send


def _drain_then(restart: RestartWithKindVersion) -> tuple:
    return (Drain(when="during:work"), restart)


def _incompatible(row_id: str, title: str, restart: RestartWithKindVersion) -> Scenario:
    return Scenario(
        id=row_id,
        title=title,
        kind="scripted",
        inputs={"label": "note-1"},
        script=_drain_then(restart),
        expect=Expect(
            state="waiting_help",
            events=_PAUSED + ("claimed", "help_requested"),
            responses=(Said("got_it"),),
            paid_calls=(Calls("work", 0),),
            obstacles=(Obstacle("work", "kind_version_incompatible"),),
        ),
    )


def _refused(defect: str) -> Scenario:
    return Scenario(
        id=f"c_declaration_refused_{defect}",
        title=f"A declaration with this defect is refused at load ({defect}); a task for it opens help at claim",
        kind="scripted",
        inputs={"label": "note-1"},
        plant_defect=defect,
        expect=Expect(
            state="waiting_help",
            events=_START + ("help_requested",),
            responses=(Said("got_it"),),
            obstacles=(Obstacle(None, "kind_missing"),),
            kind_refused=defect,
        ),
    )


ROWS: tuple[Scenario, ...] = (
    Scenario(
        id="c_drain_compatible",
        title="A release drains the runner mid-step; it restarts on a version that resumes from the old one and finishes",
        kind="scripted",
        inputs={"label": "note-1"},
        script=_drain_then(RestartWithKindVersion(version=2, resumes_from=(1,))),
        expect=Expect(
            state="finished",
            events=_PAUSED + ("claimed", "kind_version_moved", "step_committed", "step_committed") + _SEND_AND_FINISH,
            responses=_DONE,
            acts=_SENT,
            paid_calls=(Calls("work", 1),),
            spend_min=_C,
            spend_max=_C,
        ),
    ),
    _incompatible(
        "c_drain_incompatible",
        "A release drains the runner mid-step; the new version does not resume from the old one, so help is asked",
        RestartWithKindVersion(version=2, resumes_from=()),
    ),
    _incompatible(
        "c_drain_step_removed",
        "The new version lists the old one but drops a step that has a saved result: incompatible, help is asked",
        RestartWithKindVersion(version=2, resumes_from=(1,), drops_steps=("prepare",)),
    ),
    Scenario(
        id="c_kind_removed_while_waiting",
        title="The kind's declaration is removed while a task waits on the client; it keeps waiting and opens help at claim",
        kind="paper",
        inputs={"topic": "quarterly summary", "length": "full"},
        world=World(library_examples=()),
        script=(RemoveKind(), AnswerClient(code="example_needed", value="example-sent-1")),
        expect=Expect(
            state="waiting_help",
            events=_START
            + ("step_committed", "question_asked", "response_sent", "answered", "claimed", "help_requested"),
            responses=(Said("got_it"), Said("need_something", "example_needed")),
            obstacles=(Obstacle("find_example", "kind_missing"),),
        ),
    ),
    Scenario(
        id="c_rerun_while_queued",
        title="A re-run before the task is claimed merges its inputs into the same generation; one 'Got it.'",
        kind="quick_answer",
        inputs={"question": "opening hours on a weekday"},
        script=(Rerun(inputs={"question": "opening hours on a holiday"}, when="before_claim"),),
        expect=Expect(
            state="finished",
            events=(
                "submitted",
                "rerun_applied",
                "response_sent",
                "claimed",
                "step_committed",
                "response_sent",
                "finished",
            ),
            responses=_DONE,
            final_inputs={"question": "opening hours on a holiday"},
        ),
    ),
    Scenario(
        id="c_rerun_while_running",
        title="Two re-runs arrive while a step runs: both held, applied at the step boundary, the later value wins",
        kind="scripted",
        inputs={"label": "note-1", "note": "a"},
        script=(
            Rerun(inputs={"note": "b"}, when="during:work"),
            Rerun(inputs={"note": "c"}, when="with_previous"),
        ),
        expect=Expect(
            state="finished",
            events=_START
            + ("step_committed", "rerun_held", "rerun_held", "step_committed", "rerun_applied")
            + _REDO_WORK,
            responses=_DONE,
            acts=_SENT,
            paid_calls=(Calls("work", 2),),
            spend_min=2 * _C,
            spend_max=2 * _C,
            final_inputs={"label": "note-1", "note": "c"},
        ),
    ),
    Scenario(
        id="c_rerun_of_stopped",
        title="A stopped task can be re-run: a new generation, a new 'Got it.', and it finishes",
        kind="scripted",
        inputs={"label": "note-1", "note": "first"},
        script=(Stop(when="during:work"), Rerun(inputs={"note": "again"})),
        expect=Expect(
            state="finished",
            events=_START
            + ("step_committed", "stop_requested", "stopped", "rerun_started", "response_sent", "claimed")
            + _REDO_WORK,
            responses=(Said("got_it"), Said("got_it"), Said("here_it_is")),
            acts=_SENT,
            paid_calls=(Calls("work", 0), Calls("work", 1, generation=2)),
            spend_min=_C,
            spend_max=_C,
            final_inputs={"label": "note-1", "note": "again"},
            generation=2,
        ),
    ),
    Scenario(
        id="c_rerun_held_through_help",
        title="A re-run held during help is applied when help ends, even when help ends in 'could not'",
        kind="scripted",
        inputs={"label": "note-1", "note": "first", "block_times": 3},
        script=(
            HelperClear(clearance="cleared-1"),
            HelperClear(clearance="cleared-2"),
            Rerun(inputs={"note": "second", "block_times": 0}),
            HelperSilent(),
            AdvanceClock(seconds=STEP_IN_LIMIT_S + 1),
        ),
        expect=Expect(
            state="finished",
            events=_START
            + ("step_committed", "help_requested")
            + ("help_cleared", "claimed", "help_requested") * 2
            + ("step_in_started", "rerun_held", "help_expired", "could_not", "rerun_started")
            + ("response_sent", "response_sent", "claimed")
            + _REDO_WORK,
            responses=(
                Said("got_it"),
                Said("could_not", "step_in_unanswered"),
                Said("got_it"),
                Said("here_it_is"),
            ),
            acts=_SENT,
            paid_calls=(Calls("work", 0), Calls("work", 1, generation=2)),
            obstacles=tuple(Obstacle("work", "scripted_block") for _ in range(3)),
            step_in=True,
            spend_min=_C,
            spend_max=_C,
            final_inputs={"label": "note-1", "note": "second", "block_times": 0},
            generation=2,
        ),
    ),
    Scenario(
        id="c_act_at_surfaces_is_defect",
        title="An act staged where the level only surfaces is a kind defect: nothing goes out and help is asked",
        kind="posting",
        inputs={"entry": "spring notice"},
        level="surfaces",
        expect=Expect(
            state="waiting_help",
            events=_START + ("step_committed", "help_requested"),
            responses=(Said("got_it"),),
            obstacles=(Obstacle("post", "kind_defect"),),
        ),
    ),
) + tuple(_refused(code) for code in DECLARATION_DEFECTS)
