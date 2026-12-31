"""The scenario table: every made-up task and the ending it must reach, as data.

ALL is every row; by_id() finds one. problems() checks one row against the
closed vocabularies in schema.py and schema_agent.py and returns what is wrong with it, so the
table can be checked with no runner (tests/test_scenario_table.py, and the
selfcheck that runs the same table without pytest).
"""

from __future__ import annotations

from . import a_rows, b_rows, c_rows, e_rows, f_rows, g_rows, lead_rows
from .schema import (
    COST_QUESTION,
    DECLARATION_DEFECTS,
    EFFECT_STATES,
    LEVELS,
    REASON_CODES,
    RESPONSES,
    SCRIPTED_INPUTS,
    SIGNAL_TYPES,
    STATES,
    STOP_CODES,
    TERMINAL_STATES,
    AnswerClient,
    InjectStoreFault,
    KillAt,
    RestartWithKindVersion,
    Rerun,
    Scenario,
    Signal,
)
from .schema_agent import parse_turn_moment
from .schema_second import SECOND_STOP_CODES
from .schema_second import SECOND_TABLE_ACTIONS as ACTIONS
from .schema_second import SECOND_TABLE_CRASH_POINTS as TABLE_CRASH_POINTS
from .schema_second import SECOND_TABLE_EVENTS as TABLE_EVENTS
from .schema_second import SECOND_TABLE_KIND_SKETCHES as KIND_SKETCHES
from .schema_second import SECOND_TABLE_REFERENCE_KINDS as REFERENCE_KINDS

# e_rows (the agent loop and kept files, piece 2 step 1b) are checked here as data; no runner test runs
# them until run_agent and Ctx.keep exist. FRAME_ADDITION_ROWS names them for a runner that must skip them.
ALL: tuple[Scenario, ...] = (
    lead_rows.ROWS + a_rows.ROWS + b_rows.ROWS + c_rows.ROWS + e_rows.ROWS + f_rows.ROWS + g_rows.ROWS
)
FRAME_ADDITION_ROWS: frozenset[str] = frozenset(r.id for r in e_rows.ROWS)
# f_rows: a step of many paid work runs, each under its own ceiling (schema_batch.py, BATCHES.md).
FRAME_BATCH_ROWS: frozenset[str] = f_rows.FRAME_BATCH_ROWS

_STOP_REASONS = ("stop_requested",)


def by_id(row_id: str) -> Scenario:
    for row in ALL:
        if row.id == row_id:
            return row
    raise KeyError(row_id)


def input_names(kind: str) -> tuple[str, ...]:
    if kind == "scripted":
        return SCRIPTED_INPUTS
    return tuple(name for step in KIND_SKETCHES[kind].steps for name in step.reads)


def table_problems(rows: tuple[Scenario, ...] = ALL) -> list[str]:
    seen: set[str] = set()
    out: list[str] = []
    for row in rows:
        if row.id in seen:
            out.append(f"id: {row.id} appears twice")
        seen.add(row.id)
        out.extend(problems(row))
    return out


def problems(row: Scenario) -> list[str]:
    """Everything wrong with one row; empty when the row is well formed."""
    if row.kind not in REFERENCE_KINDS:
        return [f"kind: {row.id} has kind {row.kind!r}, not a reference kind"]
    out: list[str] = []
    out += _ending_problems(row)
    out += _response_problems(row)
    out += _script_problems(row)
    out += _record_problems(row)
    return out


def _ending_problems(row: Scenario) -> list[str]:
    e = row.expect
    out: list[str] = []
    if row.level not in LEVELS:
        out.append(f"level: {row.id} has level {row.level!r}")
    if e.state not in STATES:
        out.append(f"state: {row.id} ends in {e.state!r}, not one of the eight states")
    if e.state in ("could_not", "stopped"):
        allowed = _STOP_REASONS if e.state == "stopped" else tuple(c for c in REASON_CODES if c not in _STOP_REASONS)
        if e.reason not in allowed:
            out.append(f"reason: {row.id} ends {e.state} with reason {e.reason!r}")
    elif e.reason is not None:
        out.append(f"reason: {row.id} names a reason but ends {e.state}")
    for ev in e.events:
        if ev not in TABLE_EVENTS:
            out.append(f"event: {row.id} expects unknown event {ev!r}")
    if not e.events or e.events[0] != "submitted":
        out.append(f"event: {row.id} must start with 'submitted'")
    terminal = [ev for ev in e.events if ev in TERMINAL_STATES]
    if e.state in TERMINAL_STATES and (not terminal or terminal[-1] != e.state):
        out.append(f"terminal: {row.id} ends {e.state} but its last terminal event is {terminal[-1:]}")
    if e.state not in TERMINAL_STATES and terminal:
        out.append(f"terminal: {row.id} is still {e.state} but records {terminal}")
    if e.generation != 1 + e.events.count("rerun_started"):
        out.append(f"generation: {row.id} expects generation {e.generation}")
    return out


def _response_problems(row: Scenario) -> list[str]:
    e = row.expect
    questions = KIND_SKETCHES[row.kind].questions + (COST_QUESTION,)
    out: list[str] = []
    for said in e.responses:
        if said.response not in RESPONSES:
            out.append(f"response: {row.id} expects unknown response {said.response!r}")
        elif said.response == "need_something" and said.code not in questions:
            out.append(f"response: {row.id} asks {said.code!r}, not a question its kind declares")
        elif said.response == "could_not" and said.code not in REASON_CODES:
            out.append(f"response: {row.id} could_not names no reason code")
        elif said.response in ("got_it", "here_it_is") and said.code is not None:
            out.append(f"response: {row.id} {said.response} carries a code")
    if row.reply_to is None and e.responses:
        out.append(f"reply_to: {row.id} has no one to reply to but expects responses")
    if e.events.count("response_sent") != len(e.responses):
        out.append(f"response_count: {row.id} has {e.events.count('response_sent')} sends for {len(e.responses)}")
    out += _readback_order(row)
    return out


def _readback_order(row: Scenario) -> list[str]:
    """The i-th 'Here it is.' of a row that files or sends must follow at least i read-backs."""
    e = row.expect
    if not any(a.applied > 0 for a in e.acts):
        return []
    out: list[str] = []
    sends = [i for i, ev in enumerate(e.events) if ev == "response_sent"]
    here = 0
    for said, at in zip(e.responses, sends, strict=False):
        if said.response != "here_it_is":
            continue
        here += 1
        if e.events[:at].count("effect_confirmed") < here:
            out.append(f"readback_order: {row.id} sends 'Here it is.' #{here} before the act it reports is read back")
    return out


def _script_problems(row: Scenario) -> list[str]:
    out: list[str] = []
    steps = tuple(s.id for s in KIND_SKETCHES[row.kind].steps)
    questions = KIND_SKETCHES[row.kind].questions + (COST_QUESTION,)
    for act in row.script:
        name = type(act).__name__
        if type(act) not in ACTIONS:
            out.append(f"script: {row.id} uses {name}, not a scripted input")
            continue
        when = act.when
        turn = parse_turn_moment(when)
        named = when.removeprefix("during:") in steps or (turn is not None and turn[0] in steps)
        if not (when in ("quiet", "with_previous", "before_claim") or named):
            out.append(f"script: {row.id} {name} has moment {when!r}")
        if isinstance(act, AnswerClient) and act.code not in questions:
            out.append(f"script: {row.id} answers {act.code!r}, not a question its kind declares")
        if isinstance(act, KillAt) and act.point not in TABLE_CRASH_POINTS:
            out.append(f"script: {row.id} kills at {act.point!r}, not a crash point")
        if isinstance(act, Signal) and act.payload.get("type") not in SIGNAL_TYPES:
            out.append(f"script: {row.id} signal payload type {act.payload.get('type')!r}")
        if isinstance(act, InjectStoreFault) and act.fault not in ("busy", "disk_full"):
            out.append(f"script: {row.id} store fault {act.fault!r}")
        if isinstance(act, RestartWithKindVersion) and act.version < 1:
            out.append(f"script: {row.id} restarts on version {act.version}")
    has_kill = any(isinstance(a, KillAt) for a in row.script)
    if has_kill and row.kill_matrix:
        out.append(f"kill_matrix: {row.id} scripts a kill, so it must not also run the kill matrix")
    if any(p not in TABLE_CRASH_POINTS for p in row.kill_skip) or (row.kill_skip and not row.kill_matrix):
        out.append(f"kill_matrix: {row.id} kill_skip {row.kill_skip}")
    if row.plant_defect is not None and row.plant_defect not in DECLARATION_DEFECTS:
        out.append(f"defect: {row.id} plants {row.plant_defect!r}")
    if row.expect.kind_refused != row.plant_defect:
        out.append(f"defect: {row.id} plants {row.plant_defect!r} but expects {row.expect.kind_refused!r} refused")
    return out


def _record_problems(row: Scenario) -> list[str]:
    e = row.expect
    sketch = KIND_SKETCHES[row.kind]
    steps = {s.id: s for s in sketch.steps}
    verbs = {v for s in sketch.steps for v in s.effects}
    out: list[str] = []
    for ob in e.obstacles:
        if ob.stop_code not in {**STOP_CODES, **SECOND_STOP_CODES} or (ob.step is not None and ob.step not in steps):
            out.append(f"obstacle: {row.id} records ({ob.step}, {ob.stop_code})")
    if e.events.count("help_requested") != len(e.obstacles):
        out.append(f"obstacle: {row.id} opens {e.events.count('help_requested')} help rows for {len(e.obstacles)}")
    if e.step_in != ("step_in_started" in e.events):
        out.append(f"step_in: {row.id} step_in={e.step_in} disagrees with its events")
    for act in e.acts:
        if act.verb not in verbs or act.final not in EFFECT_STATES or act.applied < 0:
            out.append(f"act: {row.id} expects act {act}")
    if any(ev.startswith("effect_") for ev in e.events) and not e.acts:
        out.append(f"act: {row.id} records effect events but lists no act")
    for calls in e.paid_calls:
        if calls.step not in steps or not steps[calls.step].paid or calls.count < 0 or calls.generation < 1:
            out.append(f"calls: {row.id} expects paid calls {calls}")
    if not 0 <= e.spend_min <= e.spend_max:
        out.append(f"spend: {row.id} bounds {e.spend_min}..{e.spend_max}")
    if ("cost_limit_reached" in e.events) != (e.cost_limit_hit is not None):
        out.append(f"cost: {row.id} cost_limit_hit={e.cost_limit_hit} disagrees with its events")
    return out + _input_problems(row)


def _input_problems(row: Scenario) -> list[str]:
    out: list[str] = []
    for name, inputs in [("inputs", row.inputs)] + [("rerun", a.inputs) for a in row.script if isinstance(a, Rerun)]:
        extra = set(inputs) - set(input_names(row.kind))
        if extra:
            out.append(f"inputs: {row.id} {name} carries {sorted(extra)}, which no step of {row.kind} reads")
    for comp in row.companions:
        if comp.kind not in REFERENCE_KINDS or comp.state_at_primary_end not in STATES:
            out.append(f"companion: {row.id} companion {comp.kind}/{comp.state_at_primary_end}")
    return out
