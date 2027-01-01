"""Rows builder B makes pass: waits, signals and help."""

from __future__ import annotations

from .schema import (
    HELP_TIME_LIMIT_S,
    STANDIN_CALL_MICROS,
    STEP_IN_LIMIT_S,
    WAIT_S,
    Act,
    AdvanceClock,
    AnswerClient,
    Approve,
    Calls,
    Expect,
    HelperClear,
    HelperSilent,
    HelperStepIn,
    Obstacle,
    Rerun,
    Said,
    Scenario,
    Signal,
    Stop,
    World,
)

_C = STANDIN_CALL_MICROS
_START = ("submitted", "response_sent", "claimed")
_SEND_AND_FINISH = ("effect_staged", "effect_sent", "effect_confirmed", "response_sent", "finished")
_DONE = (Said("got_it"), Said("here_it_is"))
_TOPIC = {"topic": "quarterly summary", "length": "full"}
_NO_EXAMPLE = World(library_examples=())
_ASK_EXAMPLE = _START + ("step_committed", "question_asked", "response_sent")  # survey, then the question
_ASKED = (Said("got_it"), Said("need_something", "example_needed"))
_PAPER_AFTER_ANSWER = ("answered", "claimed") + ("step_committed",) * 4 + _SEND_AND_FINISH
_BLOCK = ("help_requested",)
_CLEAR_AND_BLOCK = ("help_cleared", "claimed", "help_requested")
_BLOCKED_3 = _START + ("step_committed",) + _BLOCK + _CLEAR_AND_BLOCK * 2 + ("step_in_started",)
_STEPPED_IN = ("step_in_result", "step_committed", "claimed", "step_committed") + _SEND_AND_FINISH
_THREE = tuple(Obstacle("work", "scripted_block") for _ in range(3))
_SENT = (Act("send_message", 1, "confirmed"),)
_FILED = (Act("file_note", 1, "confirmed"),)
_PAPER_CALLS = (Calls("gather", 1), Calls("write", 1))
_ANSWER = {"type": "answer", "code": "example_needed"}
_YES = {"type": "answer", "code": "cost_limit", "value": "yes"}

ROWS: tuple[Scenario, ...] = (
    Scenario(
        id="b_paper_asks_for_example",
        title="Example 2: no library example, so the client is asked for one; they send it; 'Here it is.' after the read-back",
        kind="paper",
        inputs=_TOPIC,
        world=_NO_EXAMPLE,
        script=(AnswerClient(code="example_needed", value="example-sent-1"),),
        expect=Expect(
            state="finished",
            events=_ASK_EXAMPLE + _PAPER_AFTER_ANSWER,
            responses=_ASKED + (Said("here_it_is"),),
            acts=_FILED,
            paid_calls=_PAPER_CALLS,
            spend_min=2 * _C,
            spend_max=2 * _C,
        ),
    ),
    Scenario(
        id="b_paper_example_never_sent",
        title="Example 3: the example never comes before the deadline: 'I could not finish this', nothing filed",
        kind="paper",
        inputs=_TOPIC,
        world=_NO_EXAMPLE,
        script=(AdvanceClock(seconds=WAIT_S + 1),),
        expect=Expect(
            state="could_not",
            reason="question_unanswered",
            events=_ASK_EXAMPLE + ("wait_expired", "could_not", "response_sent"),
            responses=_ASKED + (Said("could_not", "question_unanswered"),),
        ),
    ),
    Scenario(
        id="b_blocked_three_times_step_in",
        title="Example 6: blocked three times at one step (cap two): silence during help, the helper hands back the result",
        kind="scripted",
        inputs={"label": "note-1", "block_times": 3},
        script=(
            HelperClear(clearance="cleared-1"),
            HelperClear(clearance="cleared-2"),
            HelperStepIn(result="result-from-helper"),
        ),
        expect=Expect(
            state="finished",
            events=_BLOCKED_3 + _STEPPED_IN,
            responses=_DONE,
            acts=_SENT,
            paid_calls=(Calls("work", 0),),
            obstacles=_THREE,
            step_in=True,
        ),
    ),
    Scenario(
        id="b_posting_approved",
        title="The approver approves the held posting and it goes out exactly once",
        kind="posting",
        inputs={"entry": "spring notice"},
        level="prepares",
        script=(Approve(),),
        expect=Expect(
            state="finished",
            events=_START
            + ("step_committed", "step_committed", "effect_held", "approval_requested", "approved", "effect_released")
            + ("effect_sent", "effect_confirmed", "response_sent", "claimed", "finished"),
            responses=_DONE,
            acts=(Act("post_entry", 1, "confirmed"),),
        ),
    ),
    Scenario(
        id="b_approval_after_expiry",
        title="An approval that arrives after the wait expired is ignored and recorded; the task stays 'could not'",
        kind="posting",
        inputs={"entry": "spring notice"},
        level="prepares",
        script=(AdvanceClock(seconds=WAIT_S + 1), Approve()),
        expect=Expect(
            state="could_not",
            reason="approval_expired",
            events=_START
            + ("step_committed", "step_committed", "effect_held", "approval_requested", "wait_expired")
            + ("effect_cancelled", "could_not", "response_sent", "signal_ignored"),
            responses=(Said("got_it"), Said("could_not", "approval_expired")),
            acts=(Act("post_entry", 0, "cancelled"),),
        ),
    ),
    Scenario(
        id="b_help_cleared_once",
        title="Blocked once: the helper clears it, the task is handed back at the same step and the Operator finishes",
        kind="scripted",
        inputs={"label": "note-1", "block_times": 1},
        script=(HelperClear(clearance="cleared-1"),),
        expect=Expect(
            state="finished",
            events=_START
            + ("step_committed", "help_requested", "help_cleared", "claimed", "step_committed", "step_committed")
            + _SEND_AND_FINISH,
            responses=_DONE,
            acts=_SENT,
            paid_calls=(Calls("work", 1),),
            obstacles=(Obstacle("work", "scripted_block"),),
            spend_min=_C,
            spend_max=_C,
        ),
    ),
    Scenario(
        id="b_help_time_limit_step_in",
        title="Help not cleared within the time limit becomes a step-in; the helper hands back the result",
        kind="scripted",
        inputs={"label": "note-1", "block_times": 1},
        script=(AdvanceClock(seconds=HELP_TIME_LIMIT_S + 1), HelperStepIn(result="result-from-helper")),
        expect=Expect(
            state="finished",
            events=_START + ("step_committed", "help_requested", "step_in_started") + _STEPPED_IN,
            responses=_DONE,
            acts=_SENT,
            paid_calls=(Calls("work", 0),),
            obstacles=(Obstacle("work", "scripted_block"),),
            step_in=True,
        ),
    ),
    Scenario(
        id="b_step_in_unanswered",
        title="The step-in is never answered: 'I could not' at its deadline, nothing sent",
        kind="scripted",
        inputs={"label": "note-1", "block_times": 3},
        script=(
            HelperClear(clearance="cleared-1"),
            HelperClear(clearance="cleared-2"),
            HelperSilent(),
            AdvanceClock(seconds=STEP_IN_LIMIT_S + 1),
        ),
        expect=Expect(
            state="could_not",
            reason="step_in_unanswered",
            events=_BLOCKED_3 + ("help_expired", "could_not", "response_sent"),
            responses=(Said("got_it"), Said("could_not", "step_in_unanswered")),
            obstacles=_THREE,
            step_in=True,
        ),
    ),
    Scenario(
        id="b_stop_mid_step",
        title="A stop during a running step ends the task stopped; nothing is sent after it",
        kind="scripted",
        inputs={"label": "note-1"},
        script=(Stop(when="during:work"),),
        expect=Expect(
            state="stopped",
            reason="stop_requested",
            events=_START + ("step_committed", "stop_requested", "stopped"),
            responses=(Said("got_it"),),
            paid_calls=(Calls("work", 0),),
        ),
    ),
    Scenario(
        id="b_stop_during_wait",
        title="A stop while waiting on the client cancels the wait and ends the task stopped",
        kind="paper",
        inputs=_TOPIC,
        world=_NO_EXAMPLE,
        script=(Stop(),),
        expect=Expect(
            state="stopped",
            reason="stop_requested",
            events=_ASK_EXAMPLE + ("stop_requested", "wait_cancelled", "stopped"),
            responses=_ASKED,
        ),
    ),
    Scenario(
        id="b_answer_during_help",
        title="A client answer that arrives during help is stored and used when the task next asks that question",
        kind="scripted",
        inputs={"label": "note-1", "block_times": 1, "ask": "detail_needed"},
        script=(AnswerClient(code="detail_needed", value="blue"), HelperClear(clearance="cleared-1")),
        expect=Expect(
            state="finished",
            events=_START
            + ("step_committed", "help_requested", "signal_stored", "help_cleared", "claimed", "answered")
            + ("step_committed", "step_committed")
            + _SEND_AND_FINISH,
            responses=_DONE,
            acts=_SENT,
            paid_calls=(Calls("work", 1),),
            obstacles=(Obstacle("work", "scripted_block"),),
            spend_min=_C,
            spend_max=_C,
        ),
    ),
    Scenario(
        id="b_cost_yes_twice",
        title="The client's yes arrives twice with one idem key: one grant, the second is a recorded no-op",
        kind="paper",
        inputs=_TOPIC,
        cost_cap_micros=150_000,
        script=(Signal(idem_key="yes-1", payload=_YES), Signal(idem_key="yes-1", payload=_YES, when="with_previous")),
        kill_skip=("call_reserved", "call_returned"),  # a kill there is our crash: help, not the client
        expect=Expect(
            state="finished",
            events=_START
            + ("step_committed",) * 3
            + ("cost_limit_reached", "question_asked", "response_sent", "cost_yes", "signal_duplicate", "claimed")
            + ("step_committed",) * 2
            + _SEND_AND_FINISH,
            responses=(Said("got_it"), Said("need_something", "cost_limit"), Said("here_it_is")),
            acts=_FILED,
            paid_calls=_PAPER_CALLS,
            spend_min=2 * _C,
            spend_max=2 * _C,
            cost_limit_hit="cap",
        ),
    ),
    Scenario(
        id="b_signal_conflict",
        title="Two signals with one idem key and different payloads: the first wins, the second is recorded as a conflict",
        kind="paper",
        inputs=_TOPIC,
        world=_NO_EXAMPLE,
        script=(
            Signal(idem_key="ans-1", payload={**_ANSWER, "value": "example-a"}),
            Signal(idem_key="ans-1", payload={**_ANSWER, "value": "example-b"}, when="with_previous"),
        ),
        expect=Expect(
            state="finished",
            events=_ASK_EXAMPLE + ("answered", "signal_conflict") + _PAPER_AFTER_ANSWER[1:],
            responses=_ASKED + (Said("here_it_is"),),
            acts=_FILED,
            paid_calls=_PAPER_CALLS,
            spend_min=2 * _C,
            spend_max=2 * _C,
        ),
    ),
    Scenario(
        id="b_check_fails_planted",
        title="The check catches a planted wrong result twice (one retry), and help is asked",
        kind="scripted",
        inputs={"label": "note-1", "plant_wrong": True},
        expect=Expect(
            state="waiting_help",
            events=_START + ("step_committed", "check_failed", "check_failed", "help_requested"),
            responses=(Said("got_it"),),
            paid_calls=(Calls("work", 2),),
            obstacles=(Obstacle("work", "check_failed"),),
            spend_min=2 * _C,
            spend_max=2 * _C,
        ),
    ),
    Scenario(
        id="b_child_never_returns",
        title="A step that never returns is killed at its timeout, each time counted as an attempt, then help is asked",
        kind="scripted",
        inputs={"label": "note-1", "hang": True},
        expect=Expect(
            state="waiting_help",
            events=_START + ("step_committed", "step_timed_out", "step_timed_out", "help_requested"),
            responses=(Said("got_it"),),
            paid_calls=(Calls("work", 0),),
            obstacles=(Obstacle("work", "attempts_exhausted"),),
        ),
    ),
    Scenario(
        id="b_rerun_pending_at_handback",
        title="A re-run arrives during help; when the helper hands back, the re-run applies first, then the step runs",
        kind="scripted",
        inputs={"label": "note-1", "note": "first", "block_times": 1},
        script=(Rerun(inputs={"note": "second", "block_times": 0}), HelperClear(clearance="cleared-1")),
        expect=Expect(
            state="finished",
            events=_START
            + ("step_committed", "help_requested", "rerun_held", "help_cleared", "rerun_applied", "claimed")
            + ("step_reused", "step_committed", "step_committed")
            + _SEND_AND_FINISH,
            responses=_DONE,
            acts=_SENT,
            paid_calls=(Calls("work", 1),),
            obstacles=(Obstacle("work", "scripted_block"),),
            spend_min=_C,
            spend_max=_C,
            final_inputs={"label": "note-1", "note": "second", "block_times": 0},
        ),
    ),
)
