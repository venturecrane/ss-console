"""A kind of work's kind.toml: a closed key set, checked before anything runs.

A key outside the set refuses the whole kind, so nothing is accepted by
accident. The checks run in order from CHECKS; each raises DeclarationError
with a defect code. Hardening adds a check to CHECKS rather than editing the
parser.
"""

from __future__ import annotations

import tomllib
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import document_deliverables.coordinator.limit as limit
from document_deliverables.runs.core import states

TOP_KEYS = frozenset(
    {
        "kind",
        "version",
        "resumes_from",
        "plugin",
        "max_attempts",
        "retry_backoff_s",
        "inputs",
        "cost",
        "help",
        "questions",
        "reasons",
        "stops",
        "effects",
        "step",
        "limits",
    }
)
#: ``[limits] wall_s``: this kind's wall clock on the workspace, read by bin/ops-coordinator-run in place of
#: its one global figure (the design for handed requests, section 3). Absent: the global figure.
LIMIT_KEYS = frozenset({"wall_s"})
COST_KEYS = frozenset({"cap_micros"})
HELP_KEYS = frozenset(
    {"max_round_trips", "time_limit_s", "step_in_limit_s", "second_rounds", "second_cost_micros", "second_timeout_s"}
)
TEXT_KEYS = frozenset({"text"})
# A kind's stop may say ``second = true``: before it goes to help, the runner consults the second agent
# (core/second.py), which may send the step back to run again with a note.
STOP_KEYS = TEXT_KEYS | {"second", "owner"}
# Who finishes a task that ends on the stop (``owner``): ``workspace`` ONLY when the workspace's own checks cover
# what the stop checks, so the firm's workspace may redo it through its general kind; ``smd`` for a stop the
# workspace cannot re-check (an accuracy check of the kind's own, a safeguard, an ask only SMD decides, a question
# for the firm, machinery). Read by the one rule for handed requests (workspace_broker/stop_owners.py); every
# kind of a pack declares it on every stop (document_deliverables/support/tests/test_stop_owners.py). Absent: ``smd``.
STOP_OWNERS = ("workspace", "smd")
# A question may say what its answer is: ``answer`` is one of ANSWER_SHAPES, and a ``choice`` names its
# ``choices`` and whether one or ``some`` may be picked (``pick``). It is the declaration alone: which reply
# answers it is the caller's to judge, and a question that declares none waits for SMD.
QUESTION_KEYS = TEXT_KEYS | {"answer", "choices", "pick"}
#: library: the firm's Document Library holding it; text: the reply's own words; choice: one (or some) of
#: ``choices`` named in the reply; attachment_or_text: a file attached to the reply, or words saying where.
ANSWER_SHAPES = ("library", "text", "choice", "attachment_or_text")
PICKS = ("one", "some")
INPUT_KEYS = frozenset({"type", "required"})
# "list": a JSON array; inputs travel as JSON, so a kind that takes several values says so here.
INPUT_TYPES = {"str": str, "int": int, "bool": bool, "list": list}
# "model": the model a paid step runs on: Ctx.model fills it into a request that names none, and Ctx.work hands it
# to a run that names none. One setting per step, so a comparison of tiers changes one line of a kind's
# declaration; a paid step without one is refused (check_paid_steps_name_a_model).
# "since": the kind version a step was added in (default 1). A task saved on an earlier version, resuming at a
# cursor past it, never ran it and never will: its steps read no result of it (versions._unrun_before_cursor).
STEP_KEYS = frozenset(
    {"id", "rev", "mode", "paid", "fresh", "reads", "after", "timeout_s", "check", "effects", "asks", "model",
     "since"}
)  # fmt: skip
TABLES_OF_TEXT = ("questions", "reasons", "stops", "effects")

DEFAULT_RETRY_BACKOFF_S = 30
DEFAULT_HELP = {"max_round_trips": 2, "time_limit_s": 86_400, "step_in_limit_s": 172_800}
# The second agent's defaults: rounds per step and generation, one consult's ceiling and its time limit.
DEFAULT_SECOND = {
    "second_rounds": 2,
    "second_cost_micros": limit.micros(limit.SECOND_AGENT_LIMIT_USD),
    "second_timeout_s": 900,
}


class DeclarationError(ValueError):
    def __init__(self, code: str, detail: str) -> None:
        super().__init__(f"{code}: {detail}")
        self.code = code
        self.detail = detail


@dataclass(frozen=True)
class InputSpec:
    type: str
    required: bool


@dataclass(frozen=True)
class StepDecl:
    id: str
    rev: int
    mode: str
    paid: bool
    fresh: bool
    reads: tuple[str, ...]
    after: tuple[str, ...]
    timeout_s: int
    check: bool
    effects: tuple[str, ...]
    asks: tuple[str, ...]
    model: str | None = None
    since: int = 1


@dataclass(frozen=True)
class AnswerSpec:
    """What a question's answer is (``shape``, one of ANSWER_SHAPES), and for a choice what may be picked."""

    shape: str
    choices: tuple[str, ...] = ()
    pick: str = "one"


@dataclass(frozen=True)
class KindDecl:
    kind: str
    version: int
    resumes_from: tuple[int, ...]
    plugin: str
    max_attempts: int
    retry_backoff_s: int
    inputs: dict[str, InputSpec]
    cap_micros: int
    max_round_trips: int
    time_limit_s: int
    step_in_limit_s: int
    questions: dict[str, str]
    reasons: dict[str, str]
    stops: dict[str, str]
    effects: dict[str, str]
    steps: tuple[StepDecl, ...]
    order: tuple[str, ...]
    second_stops: tuple[str, ...] = ()
    second_rounds: int = DEFAULT_SECOND["second_rounds"]
    second_cost_micros: int = DEFAULT_SECOND["second_cost_micros"]
    second_timeout_s: int = DEFAULT_SECOND["second_timeout_s"]
    #: This kind's wall clock in seconds on the workspace; 0: the runner's global figure.
    wall_s: int = 0
    #: Who finishes a task that ends on each stop (STOP_OWNERS); a stop that declares none is ``smd``.
    stop_owners: dict[str, str] = field(default_factory=dict)
    #: Each question that declares its answer: what the firm's reply must be to be used.
    answers: dict[str, AnswerSpec] = field(default_factory=dict)

    def step(self, step_id: str) -> StepDecl:
        for s in self.steps:
            if s.id == step_id:
                return s
        raise KeyError(step_id)

    def first_step(self) -> str:
        return self.order[0]

    def next_after(self, step_id: str) -> str | None:
        i = self.order.index(step_id)
        return self.order[i + 1] if i + 1 < len(self.order) else None

    def validate_inputs(self, inputs: dict[str, Any]) -> None:
        """Refuse inputs the kind does not declare, a missing required one, or a wrong type."""
        extra = set(inputs) - set(self.inputs)
        if extra:
            raise ValueError(f"{self.kind} declares no input {sorted(extra)}")
        for name, spec in self.inputs.items():
            if name not in inputs:
                if spec.required:
                    raise ValueError(f"{self.kind} needs input {name!r}")
                continue
            if type(inputs[name]) is not INPUT_TYPES[spec.type]:
                raise ValueError(f"{self.kind} input {name!r} must be {spec.type}")


Check = Callable[[dict[str, Any]], None]


def _unknown(where: str, keys: Any, allowed: frozenset[str]) -> None:
    extra = sorted(set(keys) - allowed)
    if extra:
        raise DeclarationError("unknown_key", f"{where}: {extra}")


def check_closed_keys(raw: dict[str, Any]) -> None:
    _unknown("top level", raw, TOP_KEYS)
    _unknown("[cost]", _table(raw, "cost"), COST_KEYS)
    _unknown("[help]", _table(raw, "help"), HELP_KEYS)
    _unknown("[limits]", _table(raw, "limits"), LIMIT_KEYS)
    for table in TABLES_OF_TEXT:
        for code, entry in _table(raw, table).items():
            allowed = {"stops": STOP_KEYS, "questions": QUESTION_KEYS}.get(table, TEXT_KEYS)
            _unknown(f"[{table}.{code}]", _require_table(entry, f"[{table}.{code}]"), allowed)
    for name, entry in _table(raw, "inputs").items():
        _unknown(f"[inputs.{name}]", _require_table(entry, f"[inputs.{name}]"), INPUT_KEYS)
    for i, step in enumerate(_steps(raw)):
        _unknown(f"[[step]] #{i + 1}", _require_table(step, f"[[step]] #{i + 1}"), STEP_KEYS)


def check_codes(raw: dict[str, Any]) -> None:
    for code in _table(raw, "reasons"):
        if code not in states.REASON_CODES:
            raise DeclarationError("undeclared_reason_code", f"[reasons.{code}] is not a runner reason code")
    for code in _table(raw, "stops"):
        if code in states.RUNNER_STOP_CODES:
            raise DeclarationError("runner_stop_code", f"[stops.{code}] is the runner's own stop code")
    questions, verbs = set(_table(raw, "questions")), set(_table(raw, "effects"))
    for step in _steps(raw):
        for verb in step.get("effects", []):
            if verb not in verbs:
                raise DeclarationError("undeclared_effect_verb", f"step {step.get('id')!r} lists effect {verb!r}")
        for code in step.get("asks", []):
            if code not in questions:
                raise DeclarationError("undeclared_question_code", f"step {step.get('id')!r} asks {code!r}")


def check_agent_steps(raw: dict[str, Any]) -> None:
    for step in _steps(raw):
        if step.get("mode") == "agent" and not step.get("check", False):
            raise DeclarationError("agent_step_without_check", f"step {step.get('id')!r} is an agent step")


def check_paid_steps_name_a_model(raw: dict[str, Any]) -> None:
    """Every paid step names the model it runs on (``model``). A paid step that named none ran on the agent
    program's own choice for whatever credential it had, never a tier anyone chose (2026-12-13: six kinds had
    such steps). A run that names its own model (``Ctx.work(model=...)``, ``Ctx.model`` with one in the
    request) still wins."""
    for step in _steps(raw):
        model = step.get("model")
        if step.get("paid", False) and (not isinstance(model, str) or not model.strip()):
            raise DeclarationError("paid_step_without_model", f"step {step.get('id')!r} is paid and names no model")


def check_steps_order(raw: dict[str, Any]) -> None:
    _topo_order(_steps(raw))


def check_steps_since(raw: dict[str, Any]) -> None:
    """A step's ``since`` is a version of this kind: at least 1 and no later than the kind's own version."""
    version = raw.get("version")
    for step in _steps(raw):
        since = step.get("since", 1)
        if type(since) is not int or since < 1 or (type(version) is int and since > version):
            raise DeclarationError("step_since_invalid", f"step {step.get('id')!r} since {since!r}")


def check_versions(raw: dict[str, Any]) -> None:
    """A kind resumes only from versions before its own: a task is never carried onto older code by a declaration."""
    version, earlier = raw.get("version"), raw.get("resumes_from", [])
    if not isinstance(version, int) or isinstance(version, bool) or version < 1:
        raise DeclarationError("invalid_version", f"version {version!r} must be an integer of 1 or more")
    if not isinstance(earlier, list) or any(not isinstance(v, int) or isinstance(v, bool) for v in earlier):
        raise DeclarationError("invalid_version", f"resumes_from {earlier!r} must be a list of integers")
    later = [v for v in earlier if not 1 <= v < version]
    if later:
        raise DeclarationError("invalid_version", f"version {version} cannot resume from {later}")


CHECKS: tuple[Check, ...] = (
    check_closed_keys,
    check_codes,
    check_agent_steps,
    check_paid_steps_name_a_model,
    check_steps_order,
    check_steps_since,
    check_versions,
)


def load(path: Path) -> KindDecl:
    with path.open("rb") as fh:
        try:
            raw = tomllib.load(fh)
        except tomllib.TOMLDecodeError as exc:
            raise DeclarationError("invalid_toml", str(exc)) from exc
    return parse(raw)


def parse(raw: dict[str, Any]) -> KindDecl:
    for check in CHECKS:
        check(raw)
    try:
        return _build(raw)
    except (KeyError, TypeError, ValueError) as exc:
        if isinstance(exc, DeclarationError):
            raise
        raise DeclarationError("invalid_value", repr(exc)) from exc


def _build(raw: dict[str, Any]) -> KindDecl:
    steps = tuple(_step(s) for s in _steps(raw))
    if not steps:
        raise DeclarationError("invalid_value", "a kind needs at least one [[step]]")
    help_ = {**DEFAULT_HELP, **DEFAULT_SECOND, **_table(raw, "help")}
    stops = _table(raw, "stops")
    for code, entry in stops.items():
        for flag in ("second",):
            if not isinstance(entry.get(flag, False), bool):
                raise DeclarationError("invalid_value", f"[stops.{code}] {flag} must be true or false")
        if entry.get("owner", "smd") not in STOP_OWNERS:
            raise DeclarationError("invalid_value", f"[stops.{code}] owner must be one of {STOP_OWNERS}")
    wall = _table(raw, "limits").get("wall_s", 0)
    if not isinstance(wall, int) or isinstance(wall, bool) or wall < 0:
        raise DeclarationError("invalid_value", "[limits] wall_s must be a whole number of seconds")
    inputs = {n: InputSpec(str(e["type"]), bool(e.get("required", True))) for n, e in _table(raw, "inputs").items()}
    for name, spec in inputs.items():
        if spec.type not in INPUT_TYPES:
            raise DeclarationError("invalid_value", f"[inputs.{name}] type {spec.type!r}")
    for s in steps:
        if s.mode not in ("code", "agent") or set(s.reads) - set(inputs):
            raise DeclarationError("invalid_value", f"step {s.id!r}: mode {s.mode!r} or reads {s.reads}")
    return KindDecl(
        kind=_str(raw["kind"]),
        version=_int(raw["version"]),
        resumes_from=tuple(_int(v) for v in raw.get("resumes_from", [])),
        plugin=_str(raw.get("plugin", "plugin.py")),
        max_attempts=_int(raw.get("max_attempts", 2)),
        retry_backoff_s=_int(raw.get("retry_backoff_s", DEFAULT_RETRY_BACKOFF_S)),
        inputs=inputs,
        cap_micros=_int(_table(raw, "cost")["cap_micros"]),
        max_round_trips=_int(help_["max_round_trips"]),
        time_limit_s=_int(help_["time_limit_s"]),
        step_in_limit_s=_int(help_["step_in_limit_s"]),
        questions={c: _str(e["text"]) for c, e in _table(raw, "questions").items()},
        reasons={c: _str(e["text"]) for c, e in _table(raw, "reasons").items()},
        stops={c: _str(e["text"]) for c, e in _table(raw, "stops").items()},
        effects={c: _str(e["text"]) for c, e in _table(raw, "effects").items()},
        steps=steps,
        order=_topo_order(_steps(raw)),
        second_stops=tuple(c for c, e in stops.items() if e.get("second") is True),
        stop_owners={c: str(e.get("owner", "smd")) for c, e in stops.items()},
        second_rounds=_int(help_["second_rounds"]),
        second_cost_micros=_int(help_["second_cost_micros"]),
        second_timeout_s=_int(help_["second_timeout_s"]),
        wall_s=wall,
        answers=_answers(_table(raw, "questions")),
    )


def _answers(questions: dict[str, Any]) -> dict[str, AnswerSpec]:
    """Each question's declared answer, checked: a known shape, and choices only for a choice."""
    out: dict[str, AnswerSpec] = {}
    for code, entry in questions.items():
        shape, choices, pick = entry.get("answer"), entry.get("choices"), entry.get("pick", "one")
        if shape not in (None, *ANSWER_SHAPES):
            raise DeclarationError("invalid_value", f"[questions.{code}] answer {shape!r}")
        if shape != "choice" and ("choices" in entry or "pick" in entry):
            raise DeclarationError("invalid_value", f'[questions.{code}] choices belong to answer = "choice"')
        if shape == "choice" and (
            not isinstance(choices, list) or not choices or any(not isinstance(c, str) or not c for c in choices)
        ):
            raise DeclarationError("invalid_value", f"[questions.{code}] a choice names its choices")
        if pick not in PICKS:
            raise DeclarationError("invalid_value", f"[questions.{code}] pick {pick!r}")
        if shape is not None:
            out[code] = AnswerSpec(str(shape), tuple(choices or ()), str(pick))
    return out


def _step(raw: dict[str, Any]) -> StepDecl:
    return StepDecl(
        id=_str(raw["id"]),
        rev=_int(raw.get("rev", 1)),
        mode=_str(raw["mode"]),
        paid=bool(raw.get("paid", False)),
        fresh=bool(raw.get("fresh", False)),
        reads=tuple(_str(v) for v in raw.get("reads", [])),
        after=tuple(_str(v) for v in raw.get("after", [])),
        timeout_s=_int(raw.get("timeout_s", 30)),
        check=bool(raw.get("check", False)),
        effects=tuple(_str(v) for v in raw.get("effects", [])),
        asks=tuple(_str(v) for v in raw.get("asks", [])),
        model=None if raw.get("model") is None else _str(raw["model"]),
        since=_int(raw.get("since", 1)),
    )


def _topo_order(steps: list[dict[str, Any]]) -> tuple[str, ...]:
    """Declared order, except that a step waits for every step in its ``after``. A cycle refuses the kind."""
    ids = [str(s.get("id")) for s in steps]
    if len(set(ids)) != len(ids):
        raise DeclarationError("invalid_value", f"step ids repeat: {ids}")
    after = {str(s.get("id")): [str(a) for a in s.get("after", [])] for s in steps}
    for sid, deps in after.items():
        missing = [d for d in deps if d not in after]
        if missing:
            raise DeclarationError("unknown_step", f"step {sid!r} comes after {missing}")
    order: list[str] = []
    while len(order) < len(ids):
        ready = [s for s in ids if s not in order and all(d in order for d in after[s])]
        if not ready:
            raise DeclarationError("step_cycle", f"the after lists of {sorted(set(ids) - set(order))} form a cycle")
        order.append(ready[0])
    return tuple(order)


def _table(raw: dict[str, Any], key: str) -> dict[str, Any]:
    value = raw.get(key, {})
    return _require_table(value, f"[{key}]")


def _require_table(value: Any, where: str) -> dict[str, Any]:
    if not isinstance(value, dict):
        raise DeclarationError("invalid_value", f"{where} must be a table")
    return value


def _steps(raw: dict[str, Any]) -> list[dict[str, Any]]:
    value = raw.get("step", [])
    if not isinstance(value, list):
        raise DeclarationError("invalid_value", "[[step]] must be an array of tables")
    return value


def _str(value: Any) -> str:
    if not isinstance(value, str):
        raise DeclarationError("invalid_value", f"{value!r} is not a string")
    return value


def _int(value: Any) -> int:
    if not isinstance(value, int) or isinstance(value, bool):
        raise DeclarationError("invalid_value", f"{value!r} is not an integer")
    return value
