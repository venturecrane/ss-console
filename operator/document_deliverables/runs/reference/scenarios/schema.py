"""The shape of one scenario row: a made-up task and the ending it must reach.

Standard library only, and nothing from the rest of workrunner, so the table can
be imported and checked before the runner exists. Builders code against the
names defined here; a name the runner emits that is not here is a defect.

DECISIONS THE TABLE MAKES (the plan was silent; the lead reviews these)

D1  Expected events are the primary task's own events only, in order, as types.
    A model call writes no event (it lives in the calls table).
D2  Each tick runs in this order: apply signals in arrival order, expire due
    waits and help, send the outbox in staging order, then claim and run.
    So "Got it." (staged at submit) is sent before the first `claimed`.
D3  While a task runs, any transaction that staged effects for it is followed at
    once by sending that task's outbox, before the runner goes on. After the last
    step, when every effect is confirmed, the task ends `finished` in the same claim.
D4  A step's effects are recorded after its `step_committed`, in staging order;
    a wait opened by them (approval) comes after the effects.
D5  Responses ("tell" effects) write only `response_sent`; acts write the
    `effect_*` events; requests to a helper or an approver write
    `help_requested` / `approval_requested` when staged and nothing when sent.
    The k-th `response_sent` is the k-th entry of `expect.responses`.
D6  The terminal transition (`could_not`, `stopped`) is recorded when decided,
    with its response staged in the same transaction and sent afterwards.
D7  A stopped task sends no response. Stop during a wait cancels the wait
    (`wait_cancelled`).
D8  A signal that resolves a wait (answer, cost yes or no, approval, help
    cleared, step-in result) moves the task to `queued`; it is claimed later.
D9  A cost yes or no is recorded as `cost_yes` / `cost_no`, not `answered`. The
    cost question's code is `cost_limit`. A cost-limit stop is not an attempt.
D10 A step that returns Ask(code) when an unused answer for that code is already
    stored (it arrived during help) records `answered` and runs again at once;
    no question goes out.
D11 Re-run: on a queued, running, waiting or helped task it merges into the same
    generation (later values win per key); on a running or helped task it is
    held (`rerun_held`) until the step boundary or the end of help. On a
    terminal task, or a held re-run whose help ended terminal, it starts a new
    generation (`rerun_started`) and sends a new "Got it.". Only a new
    generation sends "Got it.".
D12 Applying a re-run walks the steps from the first: a step whose input hash
    still matches records `step_reused`. Resuming at a cursor (after a wait,
    help, a kill or a release) records nothing for the steps before it.
D13 Help: the help row is an obstacle from the moment it opens. The block that
    exceeds `max_round_trips` opens its help row in step-in mode
    (`help_requested` then `step_in_started`). A help row not cleared within
    `time_limit_s` switches to step-in (`step_in_started`, no new obstacle).
    `step_in_result` saves the result and records `step_committed` for the
    blocked step in the same transaction.
D14 A no-lookup receiver confirms at send (its acknowledgement is its read-back).
    A raise from a lookup receiver records `effect_raised`, returns the task to
    `queued` (`requeued`), and the next send looks the effect up first. A raise
    from a no-lookup receiver is uncertain: `effect_unknown` and help at once.
D15 Effect state `cancelled` is added for a held act whose approval was refused
    or expired, and a read-back mismatch marks the act `failed`.
D16 A kind that cannot be loaded (refused declaration, removed) is found at
    claim: `claimed` then `help_requested` with `kind_missing`. The submit still
    records the task and "Got it.".
D17 An act staged where the level is `surfaces` is a kind defect: the step's
    commit is rolled back and help opens with `kind_defect` at that step.
D18 `step_retry`, `step_timed_out` and `check_failed` are retried at once in
    the same claim; there is no backoff in piece 1. Hitting `max_attempts`
    opens help with `attempts_exhausted`; a second failed check opens help with
    `check_failed`.
D19 Moments. A script action runs when the runner is quiet ("quiet", default),
    immediately after the action before it with no tick between
    ("with_previous"), after submit and before any tick ("before_claim"), or
    "during:<step>": at that step's first attempt's first Ctx call (every
    reference step calls should_pause() first), before the call returns.
D20 After a KillAt the harness starts a fresh runner on the same kind version
    and goes on; at start every running task is returned to queued (`recovered`).
    After a Drain the runner exits and stays down until RestartWithKindVersion.
D21 Spend bounds are the primary task's total across generations, presumed
    calls included. Every reference model call is priced at
    STANDIN_CALL_MICROS for both its reservation and its settlement.
D22 `paid_calls` lists exact counts for the (step, generation) pairs given;
    pairs not listed are not asserted. `acts` lists every act the run staged.
D23 Obstacles are listed as (step, stop code) for every help row opened, in
    order; step is None when the task never reached a step.
D24 The kill matrix asserts the row's ending state and reason, each response
    sent at most once, each act applied exactly once (or `unknown` and help
    where the row's receivers have no lookup), and spend within the row's max
    plus one call per kill. Points in `kill_skip` are left out of the matrix.
D25 onward (the agent loop and kept files, piece 2): schema_agent.py.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Literal, get_args

State = Literal[
    "queued", "running", "waiting_client", "waiting_approval", "waiting_help", "finished", "could_not", "stopped"
]
STATES: tuple[str, ...] = get_args(State)
TERMINAL_STATES = ("finished", "could_not", "stopped")

Level = Literal["surfaces", "prepares", "handles"]
LEVELS: tuple[str, ...] = get_args(Level)

Response = Literal["got_it", "need_something", "here_it_is", "could_not"]
RESPONSES: tuple[str, ...] = get_args(Response)

CrashPoint = Literal[
    "after_submit",
    "after_claim",
    "call_reserved",
    "call_returned",
    "call_settled",
    "step_committed",
    "effect_performed",
    "effect_sent",
    "effect_confirmed",
    "request_staged",
]
CRASH_POINTS: tuple[str, ...] = get_args(CrashPoint)

EffectState = Literal["held", "pending", "sent", "confirmed", "unknown", "failed", "cancelled"]
EFFECT_STATES: tuple[str, ...] = get_args(EffectState)

ReceiverFault = Literal["none", "applied_then_raised", "readback_mismatch"]
StoreFault = Literal["busy", "disk_full"]
SignalType = Literal["answer", "approval", "help_clear", "help_step_in", "stop", "rerun"]
SIGNAL_TYPES: tuple[str, ...] = get_args(SignalType)

EVENTS: dict[str, str] = {
    "submitted": "the task row is created; 'Got it.' is staged in the same transaction when reply_to is set",
    "recovered": "at runner start, a task left running is returned to queued with its lease epoch bumped",
    "claimed": "the runner takes a queued task to running",
    "requeued": "a running task with an effect to try again is returned to queued",
    "kind_version_moved": "a claimed task moves to a newer, compatible kind version",
    "step_committed": "a step's result is saved (by the step or from a helper's step-in)",
    "step_reused": "a re-run walk finds a step's saved result still valid and keeps it",
    "step_retry": "the step returned Retry; the attempt is counted and it runs again",
    "step_timed_out": "the step's child passed timeout_s and was killed; the attempt is counted",
    "check_failed": "the kind's check refused the step's result",
    "question_asked": "the task asks the client a declared question and waits (waiting_client)",
    "answered": "a client answer for the open question, or one stored earlier, is used",
    "cost_limit_reached": "a paid call could not be reserved under the cap or the allowance",
    "cost_yes": "the client agreed to go over the limit; one grant is recorded",
    "cost_no": "the client declined to go over the limit",
    "approval_requested": "a held act needs an approver; the request is staged (waiting_approval)",
    "approved": "the approver approved the held act",
    "refused": "the approver refused the held act",
    "wait_expired": "a client, cost or approval wait passed its deadline",
    "wait_cancelled": "an open wait was cancelled by a stop",
    "help_requested": "a help row opens and the request to the helper is staged (waiting_help)",
    "help_cleared": "the helper cleared the obstacle; the task goes back to the same step",
    "step_in_started": "the help row is now a step-in: the helper will hand back the step's result",
    "step_in_result": "the helper handed back the blocked step's result",
    "help_expired": "a step-in passed step_in_limit_s with no result",
    "effect_staged": "an act is written to the outbox as pending",
    "effect_held": "an act is written to the outbox as held, waiting for approval",
    "effect_released": "an approval moved a held act to pending",
    "effect_cancelled": "a held act was cancelled (approval refused or expired)",
    "effect_sent": "an act was performed (or found by lookup) and marked sent",
    "effect_raised": "the receiver raised while performing an act; its outcome is not yet known",
    "effect_confirmed": "an act's read-back matched (a no-lookup receiver confirms at send)",
    "effect_unknown": "an act's outcome cannot be known (no lookup); it is never sent again",
    "readback_mismatch": "an act's read-back did not match what was sent",
    "response_sent": "one of the four responses was delivered to reply_to",
    "stop_requested": "a stop was recorded for the task",
    "paused_for_release": "a drain paused the running step at should_pause(); the task is queued",
    "rerun_held": "a re-run arrived while running or in help and is held",
    "rerun_applied": "a re-run's inputs were merged into the current generation",
    "rerun_started": "a re-run of an ended task started a new generation",
    "signal_stored": "a signal with no open wait to apply to was stored for later",
    "signal_ignored": "a signal arrived for a wait that is no longer open and was recorded only",
    "signal_duplicate": "a signal repeated an idem key with the same payload; no-op",
    "signal_conflict": "a signal repeated an idem key with a different payload; the first wins",
    "finished": "the task ended finished: every step done and every effect confirmed",
    "could_not": "the task ended could_not with a reason code",
    "stopped": "the task ended stopped",
}

STOP_CODES: dict[str, str] = {
    "scripted_block": "the scripted kind's step returned NeedHelp on purpose",
    "check_failed": "a step's result failed its check twice",
    "attempts_exhausted": "a step used up max_attempts (timeouts or retries)",
    "kind_defect": "the kind did something its declaration or the level forbids",
    "kind_missing": "the task's kind has no loadable declaration at claim",
    "kind_version_incompatible": "the task's saved version is not resumable on the new declaration",
    "effect_unknown": "an act's outcome cannot be known",
    "readback_mismatch": "an act's read-back did not match",
    "presumed_spend_at_cap": "the cap was reached while presumed (crash) spend is above zero",
    "runner_defect": "the runner itself failed on this task (its transaction rolled back); never a kind's fault",
}

REASON_CODES: dict[str, str] = {
    "cost_declined": "could_not: the client chose not to go over the limit",
    "not_approved": "could_not: the approver refused the act",
    "approval_expired": "could_not: no approval before the deadline",
    "question_unanswered": "could_not: the client did not answer the question in time",
    "step_in_unanswered": "could_not: the helper's step-in did not come back in time",
    "stop_requested": "stopped: a person asked for the task to stop",
}

DECLARATION_DEFECTS: dict[str, str] = {
    "unknown_key": "kind.toml carries a key outside the closed key set",
    "undeclared_effect_verb": "a step lists an effect verb the kind does not declare",
    "undeclared_question_code": "a step asks a question code with no [questions.<code>]",
    "step_cycle": "the steps' after lists form a cycle",
    "agent_step_without_check": "an agent step has no check",
}

COST_QUESTION = "cost_limit"
STANDIN_CALL_MICROS = 100_000
WAIT_S = 604_800
HELP_TIME_LIMIT_S = 86_400
STEP_IN_LIMIT_S = 172_800


@dataclass(frozen=True)
class StepSketch:
    id: str
    mode: Literal["code", "agent"]
    paid: bool = False
    fresh: bool = False
    reads: tuple[str, ...] = ()
    after: tuple[str, ...] = ()
    effects: tuple[str, ...] = ()
    asks: tuple[str, ...] = ()
    check: bool = False
    timeout_s: int = 30


@dataclass(frozen=True)
class KindSketch:
    """What a reference kind's kind.toml must declare for the rows to hold."""

    steps: tuple[StepSketch, ...]
    questions: tuple[str, ...] = ()
    cap_micros: int = 1_000_000
    max_attempts: int = 2
    max_round_trips: int = 2


REFERENCE_KINDS: dict[str, str] = {
    "quick_answer": "a short question answered in one unpaid step, with no outside act",
    "paper": "a report: survey the client's system, find a library example, gather, write, file one note",
    "posting": "an entry prepared and posted to an outside board; the level decides if an approver holds it",
    "scripted": "a kind whose plug-in obeys its inputs (block, ask, hang, retry, vary calls, plant a wrong result)",
}

# The scripted plug-in reads these inputs. block_times: the work step returns
# NeedHelp(scripted_block) on its first N runs with the same inputs. ask: work asks
# that question once. plant_wrong: every result fails the check. hang: work never
# returns. vary_calls: the model request differs on each attempt. retry_times:
# work returns Retry on its first N runs, before any call. hold: work waits on a
# harness gate until the row's primary task has ended.
SCRIPTED_INPUTS = ("label", "note", "block_times", "ask", "plant_wrong", "hang", "vary_calls", "retry_times", "hold")

KIND_SKETCHES: dict[str, KindSketch] = {
    "quick_answer": KindSketch(steps=(StepSketch("answer", "code", reads=("question",)),)),
    "paper": KindSketch(
        steps=(
            StepSketch("survey", "code", fresh=True),
            StepSketch("find_example", "code", asks=("example_needed",)),
            StepSketch("gather", "agent", paid=True, reads=("topic",), after=("survey",), check=True),
            StepSketch("write", "agent", paid=True, reads=("length",), after=("gather", "find_example"), check=True),
            StepSketch("file", "code", after=("write",), effects=("file_note",)),
        ),
        questions=("example_needed",),
    ),
    "posting": KindSketch(
        steps=(
            StepSketch("prepare_entry", "code", reads=("entry",)),
            StepSketch("post", "code", after=("prepare_entry",), effects=("post_entry",)),
        )
    ),
    "scripted": KindSketch(
        steps=(
            StepSketch("prepare", "code", reads=("label",)),
            StepSketch(
                "work",
                "agent",
                paid=True,
                reads=SCRIPTED_INPUTS,
                after=("prepare",),
                asks=("detail_needed",),
                check=True,
                timeout_s=5,
            ),
            StepSketch("send", "code", after=("work",), effects=("send_message",)),
        ),
        questions=("detail_needed",),
    ),
}


def kind_effect_verbs(kind: str) -> tuple[str, ...]:
    return tuple(v for s in KIND_SKETCHES[kind].steps for v in s.effects)


@dataclass(frozen=True, kw_only=True)
class Action:
    """A thing the harness does to the world at a moment (see D19)."""

    when: str = "quiet"


@dataclass(frozen=True, kw_only=True)
class AnswerClient(Action):
    code: str
    value: str


@dataclass(frozen=True, kw_only=True)
class Approve(Action):
    pass


@dataclass(frozen=True, kw_only=True)
class Refuse(Action):
    pass


@dataclass(frozen=True, kw_only=True)
class HelperClear(Action):
    clearance: str


@dataclass(frozen=True, kw_only=True)
class HelperStepIn(Action):
    result: str


@dataclass(frozen=True, kw_only=True)
class HelperSilent(Action):
    """Documents that the helper does not answer; the harness does nothing."""


@dataclass(frozen=True, kw_only=True)
class AdvanceClock(Action):
    seconds: int


@dataclass(frozen=True, kw_only=True)
class KillAt(Action):
    """Arm a kill (os._exit(137)) at the ordinal-th time the primary task reaches the point.

    Armed before the first claim by default: a kill armed once the runner is quiet would never fire.
    """

    point: str
    ordinal: int = 1
    when: str = "before_claim"


@dataclass(frozen=True, kw_only=True)
class Stop(Action):
    pass


@dataclass(frozen=True, kw_only=True)
class Drain(Action):
    pass


@dataclass(frozen=True, kw_only=True)
class RestartWithKindVersion(Action):
    version: int
    resumes_from: tuple[int, ...] = ()
    drops_steps: tuple[str, ...] = ()


@dataclass(frozen=True, kw_only=True)
class RemoveKind(Action):
    pass


@dataclass(frozen=True, kw_only=True)
class Rerun(Action):
    inputs: dict = field(default_factory=dict)


@dataclass(frozen=True, kw_only=True)
class SourceChanged(Action):
    add_records: tuple[str, ...]


@dataclass(frozen=True, kw_only=True)
class Signal(Action):
    """A raw signal, for duplicate and conflict cases. payload["type"] is a SIGNAL_TYPE."""

    idem_key: str
    payload: dict


@dataclass(frozen=True, kw_only=True)
class InjectStoreFault(Action):
    """The next commit fails once with this fault."""

    fault: str


ACTIONS: tuple[type, ...] = (
    AnswerClient,
    Approve,
    Refuse,
    HelperClear,
    HelperStepIn,
    HelperSilent,
    AdvanceClock,
    KillAt,
    Stop,
    Drain,
    RestartWithKindVersion,
    RemoveKind,
    Rerun,
    SourceChanged,
    Signal,
    InjectStoreFault,
)


@dataclass(frozen=True)
class World:
    """The stand-ins' starting state."""

    library_examples: tuple[str, ...] = ("example-report-1",)
    source_records: tuple[str, ...] = ("rec-1", "rec-2")
    receiver_lookup: bool = True
    receiver_fault: ReceiverFault = "none"


@dataclass(frozen=True)
class Companion:
    """Another task submitted before the primary one; its state is read when the primary ends."""

    kind: str
    inputs: dict
    state_at_primary_end: str


@dataclass(frozen=True)
class Said:
    """One response: its kind and its code (question code or reason code), never words."""

    response: str
    code: str | None = None


@dataclass(frozen=True)
class Act:
    verb: str
    applied: int
    final: str


@dataclass(frozen=True)
class Calls:
    step: str
    count: int
    generation: int = 1


@dataclass(frozen=True)
class Obstacle:
    step: str | None
    stop_code: str


@dataclass(frozen=True)
class Expect:
    state: str
    events: tuple[str, ...]
    reason: str | None = None
    responses: tuple[Said, ...] = ()
    acts: tuple[Act, ...] = ()
    paid_calls: tuple[Calls, ...] = ()
    obstacles: tuple[Obstacle, ...] = ()
    step_in: bool = False
    spend_min: int = 0
    spend_max: int = 0
    kind_refused: str | None = None
    final_inputs: dict | None = None
    cost_limit_hit: Literal["cap", "allowance"] | None = None
    generation: int = 1


@dataclass(frozen=True)
class Scenario:
    id: str
    title: str
    kind: str
    inputs: dict
    expect: Expect
    level: str = "handles"
    reply_to: str | None = "requester-1"
    cost_cap_micros: int | None = None
    allowance_micros: int | None = None
    world: World = World()
    companions: tuple[Companion, ...] = ()
    script: tuple[Action, ...] = ()
    plant_defect: str | None = None  # a DECLARATION_DEFECTS code planted in a temp copy of the kind
    kill_matrix: bool = True
    kill_skip: tuple[str, ...] = ()
