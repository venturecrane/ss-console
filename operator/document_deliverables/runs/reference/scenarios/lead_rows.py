"""Rows the lead builder makes pass: the quick request, the scheduled task, store
faults, and the two rows that cross builders (examples 4 and 5)."""

from __future__ import annotations

from .schema import (
    STANDIN_CALL_MICROS,
    Act,
    AnswerClient,
    Calls,
    Companion,
    Expect,
    InjectStoreFault,
    Refuse,
    Said,
    Scenario,
)

_C = STANDIN_CALL_MICROS
_QUICK_EVENTS = (
    "submitted",
    "response_sent",
    "claimed",
    "step_committed",
    "response_sent",
    "finished",
)
_QUICK_EXPECT = Expect(
    state="finished",
    events=_QUICK_EVENTS,
    responses=(Said("got_it"), Said("here_it_is")),
)
_PAPER_TO_GATHER = (
    "submitted",
    "response_sent",
    "claimed",
    "step_committed",  # survey
    "step_committed",  # find_example
    "step_committed",  # gather
    "cost_limit_reached",
    "question_asked",
    "response_sent",
)
_PAPER_FILE_AND_FINISH = (
    "step_committed",  # file
    "effect_staged",
    "effect_sent",
    "effect_confirmed",
    "response_sent",
    "finished",
)

ROWS: tuple[Scenario, ...] = (
    Scenario(
        id="lead_quick_answer",
        title="Example 1: a question about opening hours gets 'Got it.' then 'Here it is.', once each, at no cost",
        kind="quick_answer",
        inputs={"question": "opening hours on a weekday"},
        expect=_QUICK_EXPECT,
    ),
    Scenario(
        id="lead_quick_answer_beside_long_step",
        title="Example 1: the quick request is answered while another task's long step is still running",
        kind="quick_answer",
        inputs={"question": "opening hours on a holiday"},
        companions=(
            Companion(kind="scripted", inputs={"label": "long-1", "hold": True}, state_at_primary_end="running"),
        ),
        expect=_QUICK_EXPECT,
    ),
    Scenario(
        id="lead_scheduled_no_reply",
        title="A scheduled task with no one to reply to does its work and sends no response at all",
        kind="scripted",
        inputs={"label": "weekly-1"},
        reply_to=None,
        expect=Expect(
            state="finished",
            events=(
                "submitted",
                "claimed",
                "step_committed",  # prepare
                "step_committed",  # work
                "step_committed",  # send
                "effect_staged",
                "effect_sent",
                "effect_confirmed",
                "finished",
            ),
            acts=(Act("send_message", 1, "confirmed"),),
            paid_calls=(Calls("work", 1),),
            spend_min=_C,
            spend_max=_C,
        ),
    ),
    Scenario(
        id="lead_store_busy_once",
        title="The store stays busy past five seconds at one commit: nothing changes, the tick is retried, same ending",
        kind="quick_answer",
        inputs={"question": "opening hours on a weekday"},
        script=(InjectStoreFault(fault="busy", when="before_claim"),),
        expect=_QUICK_EXPECT,
    ),
    Scenario(
        id="lead_store_disk_full_once",
        title="The disk is full at one commit: nothing changes, the tick is retried, same ending",
        kind="quick_answer",
        inputs={"question": "opening hours on a weekday"},
        script=(InjectStoreFault(fault="disk_full", when="before_claim"),),
        expect=_QUICK_EXPECT,
    ),
    Scenario(
        id="lead_posting_refused",
        title="Example 4: the level only allows preparing, the posting is held, the approver refuses, nothing goes out",
        kind="posting",
        inputs={"entry": "spring notice"},
        level="prepares",
        script=(Refuse(),),
        expect=Expect(
            state="could_not",
            reason="not_approved",
            events=(
                "submitted",
                "response_sent",
                "claimed",
                "step_committed",  # prepare_entry
                "step_committed",  # post
                "effect_held",
                "approval_requested",
                "refused",
                "effect_cancelled",
                "could_not",
                "response_sent",
            ),
            responses=(Said("got_it"), Said("could_not", "not_approved")),
            acts=(Act("post_entry", 0, "cancelled"),),
        ),
    ),
    Scenario(
        id="lead_cost_limit_yes",
        title="Example 5: the cap is reached, the client is asked with no figure, says yes, the task resumes at the same step",
        kind="paper",
        inputs={"topic": "quarterly summary", "length": "full"},
        cost_cap_micros=150_000,
        script=(AnswerClient(code="cost_limit", value="yes"),),
        kill_skip=("call_reserved", "call_returned"),  # a kill there is our crash: help, not the client
        expect=Expect(
            state="finished",
            events=_PAPER_TO_GATHER
            + (
                "cost_yes",
                "claimed",
                "step_committed",  # write
            )
            + _PAPER_FILE_AND_FINISH,
            responses=(Said("got_it"), Said("need_something", "cost_limit"), Said("here_it_is")),
            acts=(Act("file_note", 1, "confirmed"),),
            paid_calls=(Calls("gather", 1), Calls("write", 1)),
            spend_min=2 * _C,
            spend_max=2 * _C,
            cost_limit_hit="cap",
        ),
    ),
    Scenario(
        id="lead_cost_limit_no",
        title="Example 5: the cap is reached and the client says no: 'I could not: you chose not to go over the limit.'",
        kind="paper",
        inputs={"topic": "quarterly summary", "length": "full"},
        cost_cap_micros=150_000,
        script=(AnswerClient(code="cost_limit", value="no"),),
        kill_skip=("call_reserved", "call_returned"),  # a kill there is our crash: help, not the client
        expect=Expect(
            state="could_not",
            reason="cost_declined",
            events=_PAPER_TO_GATHER + ("cost_no", "could_not", "response_sent"),
            responses=(
                Said("got_it"),
                Said("need_something", "cost_limit"),
                Said("could_not", "cost_declined"),
            ),
            paid_calls=(Calls("gather", 1), Calls("write", 0)),
            spend_min=_C,
            spend_max=_C,
            cost_limit_hit="cap",
        ),
    ),
)
