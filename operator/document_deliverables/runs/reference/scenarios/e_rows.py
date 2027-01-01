"""Rows for the frame additions of piece 2, step 1b: the agent loop and kept files.

Builder A makes them pass. Until the runner has run_agent and Ctx.keep/kept they
are checked as data only (tests/test_scenario_table.py); no runner test runs them.
The kind is the made-up "lookup" (schema_agent.py), its decisions D25 onward.
"""

from __future__ import annotations

from .schema import (
    STANDIN_CALL_MICROS,
    Act,
    AnswerClient,
    Calls,
    Drain,
    Expect,
    KillAt,
    Obstacle,
    RestartWithKindVersion,
    Rerun,
    Said,
    Scenario,
)
from .schema_agent import LOOKUP_MAX_TURNS, ItemChanged, LookupWorld, turn_moment

_C = STANDIN_CALL_MICROS
_START = ("submitted", "response_sent", "claimed")
_SURVEY = ("step_committed",)
_FIND_AND_SEND = ("step_committed", "step_committed")  # find, send
_SEND_AND_FINISH = ("effect_staged", "effect_sent", "effect_confirmed", "response_sent", "finished")
_DONE = (Said("got_it"), Said("here_it_is"))
_SENT = (Act("send_note", 1, "confirmed"),)
_THREE = ["list_items", "open_item:item-2", "finish"]  # a list: inputs travel as JSON
_INPUTS = {"wanted": "red kettle", "turns": _THREE, "note": "found it"}
_WORLD = LookupWorld()
_FINISHED_EVENTS = _START + _SURVEY + _FIND_AND_SEND + _SEND_AND_FINISH
_GEN2_START = ("rerun_started", "response_sent", "claimed", "step_committed")  # survey is fresh: runs again


def _finished(find_calls: int, **kw) -> Expect:
    base = {
        "state": "finished",
        "events": _FINISHED_EVENTS,
        "responses": _DONE,
        "acts": _SENT,
        "paid_calls": (Calls("find", find_calls),),
        "spend_min": find_calls * _C,
        "spend_max": find_calls * _C,
    }
    base.update(kw)
    return Expect(**base)


ROWS: tuple[Scenario, ...] = (
    Scenario(
        id="e_lookup_three_turns",
        title="The agent lists the items, opens the second, finishes with its kept file in three turns; one note is sent",
        kind="lookup",
        inputs=_INPUTS,
        world=_WORLD,
        expect=_finished(3),
    ),
    Scenario(
        id="e_lookup_kill_after_second_turn_settled",
        title="Killed after turn 2's call settled: on resume turns 1 and 2 replay at no cost, turn 3 is paid once",
        kind="lookup",
        inputs=_INPUTS,
        world=_WORLD,
        script=(KillAt(point="call_settled", ordinal=2),),
        kill_matrix=False,
        expect=_finished(
            3,
            events=_START + _SURVEY + ("recovered", "claimed") + _FIND_AND_SEND + _SEND_AND_FINISH,
        ),
    ),
    Scenario(
        id="e_lookup_kill_at_call_returned",
        title="Killed after turn 2 returned but before it settled: turn 2 is presumed paid and asked once more",
        kind="lookup",
        inputs=_INPUTS,
        world=_WORLD,
        script=(KillAt(point="call_returned", ordinal=2),),
        kill_matrix=False,
        # t1, t2 (lost to the kill, presumed), t2 again, t3: four calls reach the stand-in, all counted.
        expect=_finished(
            4,
            events=_START + _SURVEY + ("recovered", "claimed") + _FIND_AND_SEND + _SEND_AND_FINISH,
        ),
    ),
    Scenario(
        id="e_lookup_unknown_tool",
        title="The model asks for a tool the kind did not offer: the turn gets an error result and the loop goes on",
        kind="lookup",
        inputs={**_INPUTS, "turns": ["list_items", "fetch_everything", "open_item:item-2", "finish"]},
        world=_WORLD,
        expect=_finished(4),
    ),
    Scenario(
        id="e_lookup_max_turns",
        title="The loop never finishes: past max_turns the attempt fails, the retry replays every turn free, help is asked",
        kind="lookup",
        inputs={**_INPUTS, "turns": ["list_items"]},
        world=_WORLD,
        expect=Expect(
            state="waiting_help",
            events=_START + _SURVEY + ("step_retry", "step_retry", "help_requested"),
            responses=(Said("got_it"),),
            paid_calls=(Calls("find", LOOKUP_MAX_TURNS),),
            obstacles=(Obstacle("find", "attempts_exhausted"),),
            spend_min=LOOKUP_MAX_TURNS * _C,
            spend_max=LOOKUP_MAX_TURNS * _C,
        ),
    ),
    Scenario(
        id="e_lookup_drain_between_turns",
        title="A release drains the runner after turn 2: the task pauses at the turn boundary and resumes there after restart",
        kind="lookup",
        inputs=_INPUTS,
        world=_WORLD,
        script=(Drain(when=turn_moment("find", 2)), RestartWithKindVersion(version=1)),
        expect=_finished(
            3,
            events=_START + _SURVEY + ("paused_for_release", "claimed") + _FIND_AND_SEND + _SEND_AND_FINISH,
        ),
    ),
    Scenario(
        id="e_lookup_cost_limit_at_turn",
        title="The cap is reached at turn 3; the client says yes and the loop resumes there, turns 1 and 2 replayed free",
        kind="lookup",
        inputs=_INPUTS,
        world=_WORLD,
        cost_cap_micros=250_000,
        script=(AnswerClient(code="cost_limit", value="yes"),),
        kill_skip=("call_reserved", "call_returned"),  # a kill there is our crash: help, not the client
        expect=_finished(
            3,
            events=_START
            + _SURVEY
            + ("cost_limit_reached", "question_asked", "response_sent", "cost_yes", "claimed")
            + _FIND_AND_SEND
            + _SEND_AND_FINISH,
            responses=(Said("got_it"), Said("need_something", "cost_limit"), Said("here_it_is")),
            cost_limit_hit="cap",
        ),
    ),
    Scenario(
        id="e_lookup_rerun_reads_kept_file",
        title="Re-run with a new note and nothing the agent read changed: find is reused, and send reads its kept file",
        kind="lookup",
        inputs=_INPUTS,
        world=_WORLD,
        script=(Rerun(inputs={"note": "found it, second note"}),),
        expect=_finished(
            3,
            events=_FINISHED_EVENTS + _GEN2_START + ("step_reused", "step_committed") + _SEND_AND_FINISH,
            responses=_DONE + _DONE,
            acts=(Act("send_note", 2, "confirmed"),),
            paid_calls=(Calls("find", 3), Calls("find", 0, generation=2)),
            final_inputs={**_INPUTS, "note": "found it, second note"},
            generation=2,
        ),
    ),
    Scenario(
        id="e_lookup_source_changed",
        title="The opened item's content changed before a re-run: find runs again; only the turn that sees the new file is paid",
        kind="lookup",
        inputs=_INPUTS,
        world=_WORLD,
        script=(ItemChanged(item="item-2", content="a red kettle with a whistle, dented"), Rerun(inputs={})),
        # Gen 2: t1 and t2 ask exactly what they asked before (the listing's kept file is unchanged), so
        # they replay; t3 carries the new kept-file sha256 for item-2, so it is a new request (D26).
        expect=_finished(
            3,
            events=_FINISHED_EVENTS + _GEN2_START + _FIND_AND_SEND + _SEND_AND_FINISH,
            responses=_DONE + _DONE,
            acts=(Act("send_note", 2, "confirmed"),),
            paid_calls=(Calls("find", 3), Calls("find", 1, generation=2)),
            spend_min=4 * _C,
            spend_max=4 * _C,
            generation=2,
        ),
    ),
)
