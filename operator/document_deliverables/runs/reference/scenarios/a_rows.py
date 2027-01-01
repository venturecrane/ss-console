"""Rows builder A makes pass: the memo, spend, outside acts and read-back."""

from __future__ import annotations

from .schema import (
    STANDIN_CALL_MICROS,
    Act,
    AnswerClient,
    Calls,
    Expect,
    KillAt,
    Obstacle,
    Rerun,
    Said,
    Scenario,
    SourceChanged,
    World,
)

_C = STANDIN_CALL_MICROS
_TOPIC = {"topic": "quarterly summary", "length": "full"}
_START = ("submitted", "response_sent", "claimed")
_PAPER_STEPS = (
    "step_committed",  # survey
    "step_committed",  # find_example
    "step_committed",  # gather
    "step_committed",  # write
    "step_committed",  # file
)
_SEND_AND_FINISH = ("effect_staged", "effect_sent", "effect_confirmed", "response_sent", "finished")
_PAPER_EVENTS = _START + _PAPER_STEPS + _SEND_AND_FINISH
_SCRIPTED_STEPS = ("step_committed",) * 3  # prepare, work, send
_DONE = (Said("got_it"), Said("here_it_is"))
_NO_LOOKUP = World(receiver_lookup=False)


def _paper_finished(**kw) -> Expect:
    base = {
        "state": "finished",
        "events": _PAPER_EVENTS,
        "responses": _DONE,
        "acts": (Act("file_note", 1, "confirmed"),),
        "paid_calls": (Calls("gather", 1), Calls("write", 1)),
        "spend_min": 2 * _C,
        "spend_max": 2 * _C,
    }
    base.update(kw)
    return Expect(**base)


_GEN2_REFINE = (
    "rerun_started",
    "response_sent",
    "claimed",
    "step_committed",  # survey (fresh, runs every generation)
    "step_reused",  # find_example
    "step_reused",  # gather
    "step_committed",  # write
    "step_committed",  # file
) + _SEND_AND_FINISH
_GEN2_NEW_RECORD = (
    "rerun_started",
    "response_sent",
    "claimed",
    "step_committed",  # survey sees the new record
    "step_reused",  # find_example
    "step_committed",  # gather
    "step_committed",  # write
    "step_committed",  # file
) + _SEND_AND_FINISH

ROWS: tuple[Scenario, ...] = (
    Scenario(
        id="a_paper_files_and_reads_back",
        title="Example 2's filing path: the library holds an example, one note is filed, read back, then 'Here it is.'",
        kind="paper",
        inputs=_TOPIC,
        expect=_paper_finished(),
    ),
    Scenario(
        id="a_posting_handles",
        title="At the 'handles' level the posting goes out at once, is read back, and the task finishes",
        kind="posting",
        inputs={"entry": "spring notice"},
        expect=Expect(
            state="finished",
            events=_START + ("step_committed", "step_committed") + _SEND_AND_FINISH,
            responses=_DONE,
            acts=(Act("post_entry", 1, "confirmed"),),
        ),
    ),
    Scenario(
        id="a_allowance_limit",
        title="The client's allowance, not the task's cap, is the limit hit; yes grants an override for this task only",
        kind="paper",
        inputs=_TOPIC,
        allowance_micros=150_000,
        script=(AnswerClient(code="cost_limit", value="yes"),),
        kill_skip=("call_reserved", "call_returned"),  # a kill there is our crash: help, not the client
        expect=_paper_finished(
            events=_START
            + ("step_committed",) * 3
            + ("cost_limit_reached", "question_asked", "response_sent", "cost_yes", "claimed")
            + ("step_committed",) * 2
            + _SEND_AND_FINISH,
            responses=(Said("got_it"), Said("need_something", "cost_limit"), Said("here_it_is")),
            cost_limit_hit="allowance",
        ),
    ),
    Scenario(
        id="a_cap_with_presumed_spend",
        title="A kill after a call was reserved leaves presumed spend; the cap is then reached and help is asked, not the client",
        kind="paper",
        inputs=_TOPIC,
        cost_cap_micros=250_000,
        script=(KillAt(point="call_reserved", ordinal=2),),
        kill_matrix=False,
        expect=Expect(
            state="waiting_help",
            events=_START + ("step_committed",) * 3 + ("recovered", "claimed", "cost_limit_reached", "help_requested"),
            responses=(Said("got_it"),),
            paid_calls=(Calls("gather", 1),),
            obstacles=(Obstacle("write", "presumed_spend_at_cap"),),
            spend_min=2 * _C,
            spend_max=2 * _C,
            cost_limit_hit="cap",
        ),
    ),
    Scenario(
        id="a_readback_mismatch",
        title="The filed note reads back different from what was sent: help is asked and 'Here it is.' never goes out",
        kind="paper",
        inputs=_TOPIC,
        world=World(receiver_fault="readback_mismatch"),
        expect=_paper_finished(
            state="waiting_help",
            events=_START + _PAPER_STEPS + ("effect_staged", "effect_sent", "readback_mismatch", "help_requested"),
            responses=(Said("got_it"),),
            acts=(Act("file_note", 1, "failed"),),
            obstacles=(Obstacle("file", "readback_mismatch"),),
        ),
    ),
    Scenario(
        id="a_no_lookup_send_finishes",
        title="A message to a receiver with no lookup goes out once and is confirmed at send",
        kind="scripted",
        inputs={"label": "note-1"},
        world=_NO_LOOKUP,
        expect=Expect(
            state="finished",
            events=_START + _SCRIPTED_STEPS + _SEND_AND_FINISH,
            responses=_DONE,
            acts=(Act("send_message", 1, "confirmed"),),
            paid_calls=(Calls("work", 1),),
            spend_min=_C,
            spend_max=_C,
        ),
    ),
    Scenario(
        id="a_unknown_after_kill_no_lookup",
        title="Killed after the message was sent but before it was marked: no lookup, so unknown and help, never resent",
        kind="scripted",
        inputs={"label": "note-1"},
        world=_NO_LOOKUP,
        script=(KillAt(point="effect_performed", ordinal=2),),  # 1 is the "Got it." tell
        kill_matrix=False,
        expect=Expect(
            state="waiting_help",
            events=_START + _SCRIPTED_STEPS + ("effect_staged", "recovered", "effect_unknown", "help_requested"),
            responses=(Said("got_it"),),
            acts=(Act("send_message", 1, "unknown"),),
            paid_calls=(Calls("work", 1),),
            obstacles=(Obstacle("send", "effect_unknown"),),
            spend_min=_C,
            spend_max=_C,
        ),
    ),
    Scenario(
        id="a_applied_then_raised_lookup",
        title="The receiver applies the message then raises; the lookup finds it, so it is confirmed and never sent twice",
        kind="scripted",
        inputs={"label": "note-1"},
        world=World(receiver_fault="applied_then_raised"),
        expect=Expect(
            state="finished",
            events=_START
            + _SCRIPTED_STEPS
            + ("effect_staged", "effect_raised", "requeued", "effect_sent", "effect_confirmed", "response_sent")
            + ("claimed", "finished"),
            responses=_DONE,
            acts=(Act("send_message", 1, "confirmed"),),
            paid_calls=(Calls("work", 1),),
            spend_min=_C,
            spend_max=_C,
        ),
    ),
    Scenario(
        id="a_applied_then_raised_no_lookup",
        title="The receiver applies the message then raises and has no lookup: unknown and help, never a second send",
        kind="scripted",
        inputs={"label": "note-1"},
        world=World(receiver_lookup=False, receiver_fault="applied_then_raised"),
        expect=Expect(
            state="waiting_help",
            events=_START + _SCRIPTED_STEPS + ("effect_staged", "effect_raised", "effect_unknown", "help_requested"),
            responses=(Said("got_it"),),
            acts=(Act("send_message", 1, "unknown"),),
            paid_calls=(Calls("work", 1),),
            obstacles=(Obstacle("send", "effect_unknown"),),
            spend_min=_C,
            spend_max=_C,
        ),
    ),
    Scenario(
        id="a_vary_calls_second_attempt",
        title="An agent step asks a different call on its second attempt: the settled first call is not replayed; both are paid",
        kind="scripted",
        inputs={"label": "note-1", "vary_calls": True},
        script=(KillAt(point="call_settled", ordinal=1),),
        kill_matrix=False,
        expect=Expect(
            state="finished",
            events=_START
            + ("step_committed", "recovered", "claimed", "step_committed", "step_committed")
            + _SEND_AND_FINISH,
            responses=_DONE,
            acts=(Act("send_message", 1, "confirmed"),),
            paid_calls=(Calls("work", 2),),
            spend_min=2 * _C,
            spend_max=2 * _C,
        ),
    ),
    Scenario(
        id="a_retry_once",
        title="A step returns Retry once before calling the model: the attempt is counted and the next one finishes",
        kind="scripted",
        inputs={"label": "note-1", "retry_times": 1},
        expect=Expect(
            state="finished",
            events=_START + ("step_committed", "step_retry", "step_committed", "step_committed") + _SEND_AND_FINISH,
            responses=_DONE,
            acts=(Act("send_message", 1, "confirmed"),),
            paid_calls=(Calls("work", 1),),
            spend_min=_C,
            spend_max=_C,
        ),
    ),
    Scenario(
        id="a_rerun_shorter",
        title="Example 7: a finished report re-run with 'make it shorter': gathering makes no new paid call, the note is replaced once",
        kind="paper",
        inputs=_TOPIC,
        script=(Rerun(inputs={"length": "short"}),),
        expect=_paper_finished(
            events=_PAPER_EVENTS + _GEN2_REFINE,
            responses=_DONE + _DONE,
            acts=(Act("file_note", 2, "confirmed"),),
            paid_calls=(
                Calls("gather", 1),
                Calls("write", 1),
                Calls("gather", 0, generation=2),
                Calls("write", 1, generation=2),
            ),
            spend_min=3 * _C,
            spend_max=3 * _C,
            final_inputs={"topic": "quarterly summary", "length": "short"},
            generation=2,
        ),
    ),
    Scenario(
        id="a_rerun_after_new_record",
        title="Example 7: re-run after the client's system gained a record: the survey sees it and gathering runs again",
        kind="paper",
        inputs=_TOPIC,
        script=(SourceChanged(add_records=("rec-3",)), Rerun(inputs={})),
        expect=_paper_finished(
            events=_PAPER_EVENTS + _GEN2_NEW_RECORD,
            responses=_DONE + _DONE,
            acts=(Act("file_note", 2, "confirmed"),),
            paid_calls=(
                Calls("gather", 1),
                Calls("write", 1),
                Calls("gather", 1, generation=2),
                Calls("write", 1, generation=2),
            ),
            spend_min=4 * _C,
            spend_max=4 * _C,
            generation=2,
        ),
    ),
)
