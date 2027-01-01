"""Project every kind of work output from operator/contracts/work-kinds.yaml.

The yaml is the one place a kind of work is declared, with each way the old hand
lists legitimately differed as a named column. This module shape-checks it and
renders the committed outputs: one Python module per install tree that cannot
import another tree's code (the tasks bundle, the workspace broker, the
overlay's shared package, the adapter, the laptop fleet tools), a TypeScript module for the
console, and a bash-3.2-safe shell file. Every sequence keeps the yaml's order.

operator/bin/gen-work-kinds.py writes the outputs; --check fails when one
differs, and operator/bin/tests/test_task_work_kinds_generation.py runs it in CI.

It is also the home of the rule for the Record's action names, which said JOB
for one task until the Product Definition (current_action below). Entries already
written keep the name they were written under, so every reader needs both names:
the rule is rendered into each output as two functions, and the names it changes
are printed into the vocabulary contract as ``renamed``.
"""

from __future__ import annotations

import inspect
import json
import re
from dataclasses import dataclass
from pathlib import Path

import yaml

GENERATOR = "operator/bin/gen-work-kinds.py"
CONTRACT_REL = "operator/contracts/work-kinds.yaml"
TEST_REL = "operator/bin/tests/test_task_work_kinds_generation.py"

SHELL_REL = "operator/templates/_work-kinds.generated.sh"
TS_REL = "src/lib/operator/work-kinds.generated.ts"
#: The constants the console reads. The dead-export gate (knip --production)
#: refuses an export nothing in production imports, so the TypeScript output
#: carries only these; add a name here when a console module needs another.
TS_CONSTANTS = (
    "KIND_SKILL",
    "KIND_EMAIL_LABEL",
    "FIRM_INPUT_KINDS",
    "FIRM_INPUT_FILE_KINDS",
    "KIND_FIRM_MODULE",
    "FIRM_INPUT_EXTRAS",
)
PYTHON_RELS = (
    "operator/adapter/work_kinds.py",
    "operator/runners/tasks/tasks/work_kinds.py",
    "operator/workspace_broker/work_kinds.py",
    "operator/hermes-smd-overlay/shared/work_kinds.py",
    "operator/bin/lib/work_kinds.py",
)

VOCABULARY_REL = "operator/contracts/audit-action-vocabulary.json"

_WORK_KIND = re.compile(r"\A[a-z][a-z0-9_]*\Z")
_SKILL = re.compile(r"\A[a-z0-9][a-z0-9-]*\Z")
_DIRNAME = re.compile(r"\A[a-z][a-z0-9._-]*\Z")
_WORD = re.compile(r"\A[a-z]+\Z")
_LABEL = re.compile(r"\A[a-z][a-z ]*[a-z]\Z")
_PREFIX = re.compile(r"\A[A-Z][A-Z0-9_]*\Z")
_MODULE = re.compile(r"\Atasks(\.[a-z_][a-z0-9_]*)+\Z")
_FLAGS = ("queued", "scheduled", "request_card", "broker_firm_copy", "silent_stops", "reply_to_asker_only")
_FIELDS = {
    "skill",
    "queued",
    "queue_dir",
    "tasks_dir",
    "child_pid",
    "wake_word",
    "scheduled",
    "request_card",
    "email_label",
    "audit_prefix",
    "firm_inputs",
    "firm_module",
    "broker_firm_copy",
    "waits_for",
    "revise_max_units",
    "silent_stops",
    "reply_to_asker_only",
}
_QUEUE_DIRS = ("queue_dir", "tasks_dir", "child_pid")
_TS_KEY = re.compile(r"\A[A-Za-z_$][A-Za-z0-9_$]*\Z")


@dataclass(frozen=True)
class WorkKind:
    name: str
    skill: str
    queued: bool = False
    queue_dir: str | None = None
    tasks_dir: str | None = None
    child_pid: str | None = None
    wake_word: str | None = None
    scheduled: bool = False
    request_card: bool = False
    email_label: str | None = None
    audit_prefix: str | None = None
    firm_inputs: str | None = None
    firm_module: str | None = None
    broker_firm_copy: bool = False
    waits_for: tuple[str, ...] = ()
    revise_max_units: int | None = None
    silent_stops: bool = False
    reply_to_asker_only: bool = False


@dataclass(frozen=True)
class Declaration:
    work_kinds: tuple[WorkKind, ...]
    firm_input_extras: tuple[str, ...]


def repo_root() -> Path:
    return Path(__file__).resolve().parents[3]


def _str(name: str, spec: dict, key: str, pattern: re.Pattern[str]) -> str | None:
    value = spec.get(key)
    if value is None:
        return None
    if not isinstance(value, str) or not pattern.match(value):
        raise ValueError(f"kinds of work: {name}.{key} = {value!r} is not a valid value")
    return value


def _work_kind(name: object, spec: object) -> WorkKind:
    if not isinstance(name, str) or not _WORK_KIND.match(name):
        raise ValueError(f"kinds of work: kind name {name!r} is not lower_snake_case")
    if not isinstance(spec, dict):
        raise ValueError(f"kinds of work: {name} must map its columns")
    if not set(spec) <= _FIELDS:
        raise ValueError(f"kinds of work: {name} has unknown fields {sorted(set(spec) - _FIELDS)}")
    for flag in _FLAGS:
        if flag in spec and spec[flag] is not True:
            raise ValueError(f"kinds of work: {name}.{flag} is a flag: write `true` or leave it out")
    skill = _str(name, spec, "skill", _SKILL)
    if skill is None:
        raise ValueError(f"kinds of work: {name} needs a skill")
    queued = spec.get("queued") is True
    dirs = {k: _str(name, spec, k, _DIRNAME) for k in _QUEUE_DIRS}
    if queued != all(dirs.values()) or (not queued and any(dirs.values())):
        raise ValueError(
            f"kinds of work: {name}: a queued kind names queue_dir, tasks_dir and child_pid; no other kind of work does"
        )
    firm_inputs = spec.get("firm_inputs")
    if firm_inputs not in (None, "file", "dir"):
        raise ValueError(f"kinds of work: {name}.firm_inputs must be file or dir")
    firm_module = _str(name, spec, "firm_module", _MODULE)
    if (firm_inputs is None) != (firm_module is None):
        raise ValueError(f"kinds of work: {name}: firm_inputs and firm_module come together")
    if spec.get("broker_firm_copy") and firm_inputs is None:
        raise ValueError(f"kinds of work: {name}: broker_firm_copy needs firm_inputs")
    waits_for = spec.get("waits_for") or []
    if not isinstance(waits_for, list) or not all(isinstance(w, str) and _WORK_KIND.match(w) for w in waits_for):
        raise ValueError(f"kinds of work: {name}.waits_for must be a list of kind names")
    if waits_for and not queued:
        raise ValueError(f"kinds of work: {name}: only a queued kind of work waits for another kind's child")
    revise_max_units = spec.get("revise_max_units")
    if revise_max_units is not None and (
        not isinstance(revise_max_units, int) or isinstance(revise_max_units, bool) or not 1 <= revise_max_units <= 100
    ):
        raise ValueError(f"kinds of work: {name}.revise_max_units must be a whole number from 1 to 100")
    wake_word = _str(name, spec, "wake_word", _WORD)
    if spec.get("scheduled") and wake_word is None:
        raise ValueError(f"kinds of work: {name}: a scheduled kind of work wakes a turn, so it needs a wake_word")
    return WorkKind(
        name=name,
        skill=skill,
        queued=queued,
        queue_dir=dirs["queue_dir"],
        tasks_dir=dirs["tasks_dir"],
        child_pid=dirs["child_pid"],
        wake_word=wake_word,
        scheduled=spec.get("scheduled") is True,
        request_card=spec.get("request_card") is True,
        email_label=_str(name, spec, "email_label", _LABEL),
        audit_prefix=_str(name, spec, "audit_prefix", _PREFIX),
        firm_inputs=firm_inputs,
        firm_module=firm_module,
        broker_firm_copy=spec.get("broker_firm_copy") is True,
        waits_for=tuple(waits_for),
        revise_max_units=revise_max_units,
        silent_stops=spec.get("silent_stops") is True,
        reply_to_asker_only=spec.get("reply_to_asker_only") is True,
    )


def load(path: Path) -> Declaration:
    """Parse and shape-check the yaml. Raises ValueError naming the first fault."""
    raw = yaml.safe_load(path.read_text(encoding="utf-8"))
    if not isinstance(raw, dict) or set(raw) != {"work_kinds", "firm_input_extras"}:
        raise ValueError(f"{path}: expected exactly the keys lanes and firm_input_extras")
    if not isinstance(raw["work_kinds"], dict) or len(raw["work_kinds"]) < 2:
        raise ValueError(f"{path}: lanes must map at least two lanes")
    work_kinds = tuple(_work_kind(name, spec) for name, spec in raw["work_kinds"].items())
    extras = raw["firm_input_extras"]
    if not isinstance(extras, list) or not all(isinstance(e, str) and _WORK_KIND.match(e) for e in extras):
        raise ValueError(f"{path}: firm_input_extras must be a list of names")
    names = [work_kind.name for work_kind in work_kinds]
    for column in ("skill", "wake_word", "audit_prefix", "queue_dir", "tasks_dir", "child_pid"):
        values = [getattr(work_kind, column) for work_kind in work_kinds if getattr(work_kind, column) is not None]
        if len(values) != len(set(values)) and column != "skill":
            raise ValueError(f"{path}: two kinds of work share a {column}")
    queued = {work_kind.name for work_kind in work_kinds if work_kind.queued}
    for work_kind in work_kinds:
        wrong = [w for w in work_kind.waits_for if w not in queued or w == work_kind.name]
        if wrong or len(set(work_kind.waits_for)) != len(work_kind.waits_for):
            raise ValueError(f"{path}: {work_kind.name}.waits_for must name other queued kinds of work, once each")
    if set(extras) & set(names):
        raise ValueError(f"{path}: a firm_input_extras name is a kind of work")
    return Declaration(work_kinds=work_kinds, firm_input_extras=tuple(extras))


# ---- the constants, computed once and rendered three ways ----------------------


def constants(decl: Declaration) -> list[tuple[str, str, object]]:
    """(name, comment, value) for every generated constant; a value is a tuple or a dict."""
    return [*_run_constants(decl.work_kinds), *_input_constants(decl)]


def _run_constants(work_kinds: tuple[WorkKind, ...]) -> list[tuple[str, str, object]]:
    """The kinds of work, their skills and kinds, their run-dir names and their wakes."""
    return [
        ("WORK_KINDS", "Every kind of work, in declared order.", tuple(work_kind.name for work_kind in work_kinds)),
        (
            "KIND_SKILL",
            "Kind -> the skill whose being enabled authors it.",
            {work_kind.name: work_kind.skill for work_kind in work_kinds},
        ),
        (
            "KIND_TASK_KIND",
            "Task kind of work -> its job kind (the broker's reply kind).",
            {work_kind.name: f"{work_kind.name}_task" for work_kind in work_kinds},
        ),
        (
            "QUEUED_KINDS",
            "Kinds of work whose tasks the runner takes from a queue under the run dir.",
            tuple(work_kind.name for work_kind in work_kinds if work_kind.queued),
        ),
        (
            "KIND_QUEUE_DIR",
            "Queued kind of work -> its queue under the run dir.",
            {work_kind.name: work_kind.queue_dir for work_kind in work_kinds if work_kind.queued},
        ),
        (
            "KIND_TASKS_DIR",
            "Queued kind of work -> its job dirs under the run dir.",
            {work_kind.name: work_kind.tasks_dir for work_kind in work_kinds if work_kind.queued},
        ),
        (
            "KIND_CHILD_PID",
            "Queued kind of work -> its child pid file under the run dir.",
            {work_kind.name: work_kind.child_pid for work_kind in work_kinds if work_kind.queued},
        ),
        (
            "WAKE_WORD_TASK_KIND",
            "The word a completion wake uses -> the task kind it names.",
            {work_kind.wake_word: f"{work_kind.name}_task" for work_kind in work_kinds if work_kind.wake_word},
        ),
        (
            "KIND_WAITS_FOR",
            "Queued kind of work -> the kinds of work whose running child keeps its next task from starting.",
            {work_kind.name: work_kind.waits_for for work_kind in work_kinds if work_kind.waits_for},
        ),
        (
            "KIND_REVISE_MAX_UNITS",
            "Kind of work -> the most filed documents one revision of its job takes (the broker refuses more; the task checks).",
            {
                work_kind.name: work_kind.revise_max_units
                for work_kind in work_kinds
                if work_kind.revise_max_units is not None
            },
        ),
        (
            "SILENT_STOP_TASK_KINDS",
            "Task kinds whose held, failed or waiting task tells the requester nothing (SMD is paged; the broker refuses the reply).",
            tuple(f"{work_kind.name}_task" for work_kind in work_kinds if work_kind.silent_stops),
        ),
        (
            "REPLY_TO_ASKER_ONLY_KINDS",
            "The kinds of work whose reply goes to the person who asked alone: each email of one is its own request.",
            tuple(work_kind.name for work_kind in work_kinds if work_kind.reply_to_asker_only),
        ),
        (
            "SCHEDULED_TASK_KINDS",
            "Task kinds whose wake may be a scheduled run's (no request email).",
            tuple(f"{work_kind.name}_task" for work_kind in work_kinds if work_kind.scheduled),
        ),
    ]


def _input_constants(decl: Declaration) -> list[tuple[str, str, object]]:
    """Request cards, email labels, audit prefixes and firm inputs."""
    work_kinds = decl.work_kinds
    firm = [work_kind for work_kind in work_kinds if work_kind.firm_inputs]
    return [
        (
            "REQUEST_CARD_KINDS",
            "Kinds of work that write a request card row.",
            tuple(work_kind.name for work_kind in work_kinds if work_kind.request_card),
        ),
        (
            "KIND_EMAIL_LABEL",
            "Kind of work -> what a person calls its work in a card email.",
            {work_kind.name: work_kind.email_label for work_kind in work_kinds if work_kind.email_label},
        ),
        (
            "AUDIT_PREFIX_KIND",
            "Audit action_type prefix the broker writes -> its kind of work.",
            {work_kind.audit_prefix: work_kind.name for work_kind in work_kinds if work_kind.audit_prefix},
        ),
        (
            "FIRM_INPUT_KINDS",
            "Kinds of work with firm inputs in the vault.",
            tuple(work_kind.name for work_kind in firm),
        ),
        (
            "FIRM_INPUT_FILE_KINDS",
            "Firm-input kinds of work whose inputs are one file, <kind>-firm.yaml.",
            tuple(work_kind.name for work_kind in firm if work_kind.firm_inputs == "file"),
        ),
        (
            "FIRM_INPUT_DIR_KINDS",
            "Firm-input kinds of work whose inputs are a directory, <kind>/.",
            tuple(work_kind.name for work_kind in firm if work_kind.firm_inputs == "dir"),
        ),
        (
            "KIND_FIRM_MODULE",
            "Firm-input kind of work -> the runner module whose validate() judges its inputs.",
            {work_kind.name: work_kind.firm_module for work_kind in firm},
        ),
        (
            "BROKER_FIRM_COPY_KINDS",
            "Kinds of work whose firm inputs the applier also copies for the broker.",
            tuple(work_kind.name for work_kind in work_kinds if work_kind.broker_firm_copy),
        ),
        ("FIRM_INPUT_EXTRAS", "Firm inputs that are not kinds of work.", decl.firm_input_extras),
    ]


# ---- the Record's action names --------------------------------------------------
#
# A rule and not a list, because names nothing writes any more are still on past
# entries and must read the same way. The two functions are rendered as they
# stand into every Python output; the TypeScript below reads the same patterns.

OLD_ACTION = r"^([A-Z0-9_]+?)_JOB_([A-Z0-9_]+)$"
NEW_ACTION = r"^([A-Z0-9_]+?)_TASK_([A-Z0-9_]+)$"


def current_action(name: str) -> str:
    """The name an action has now. A name the rule does not cover comes back unchanged."""
    if name.startswith("ENTITLEMENT_"):
        return name.replace("ENTITLEMENT_", "PERMISSION_", 1)
    old = re.fullmatch(OLD_ACTION, name)
    if old is None:
        return name
    kind, rest = old.groups()
    return f"{kind}_TASK_{'KIND_HELD' if rest == 'LANE_HELD' else rest}"


def both_actions(name: str) -> tuple[str, ...]:
    """Every name an entry of this action may be stored under: the older one first, the current one last."""
    now = current_action(name)
    if now.startswith("PERMISSION_"):
        return (now.replace("PERMISSION_", "ENTITLEMENT_", 1), now)
    new = re.fullmatch(NEW_ACTION, now)
    if new is None:
        return (now,)
    kind, rest = new.groups()
    return (f"{kind}_JOB_{'LANE_HELD' if rest == 'KIND_HELD' else rest}", now)


def _actions_python() -> str:
    why = "#: A Record action that says TASK for one task, and the same action's name today."
    patterns = f'{why}\nOLD_ACTION = r"{OLD_ACTION}"\nNEW_ACTION = r"{NEW_ACTION}"\n'
    return "\n\n".join((patterns, inspect.getsource(current_action), inspect.getsource(both_actions)))


_ACTIONS_TS = f"""
/** The name an action has now. A name the rule does not cover comes back unchanged. */
export function currentAction(name: string): string {{
  if (name.startsWith('ENTITLEMENT_')) return name.replace('ENTITLEMENT_', 'PERMISSION_')
  const old = /{OLD_ACTION}/.exec(name)
  if (old === null) return name
  const [, kind, rest] = old
  return `${{kind}}_TASK_${{rest === 'LANE_HELD' ? 'KIND_HELD' : rest}}`
}}

/** Every name an entry of this action may be stored under: the older one first, the current one last. */
export function bothActions(name: string): readonly string[] {{
  const now = currentAction(name)
  if (now.startsWith('PERMISSION_')) return [now.replace('PERMISSION_', 'ENTITLEMENT_'), now]
  const parts = /{NEW_ACTION}/.exec(now)
  if (parts === null) return [now]
  const [, kind, rest] = parts
  return [`${{kind}}_JOB_${{rest === 'KIND_HELD' ? 'LANE_HELD' : rest}}`, now]
}}
"""


def render_vocabulary(text: str) -> str:
    """The vocabulary contract with ``renamed`` (older name -> declared name) set by the rule."""
    vocab = json.loads(text)
    names = [*vocab["overlayTypes"], *vocab["consoleOnly"]]
    both = [both_actions(n) for n in sorted(names)]
    vocab["renamed"] = {pair[0]: pair[1] for pair in both if len(pair) == 2}
    return json.dumps(vocab, indent=2, ensure_ascii=False) + "\n"


def header(comment: str, source: str = CONTRACT_REL) -> str:
    return (
        f"{comment} GENERATED by {GENERATOR} from {source}.\n"
        f"{comment} DO NOT EDIT BY HAND. Regenerate: python3 {GENERATOR}\n"
        f"{comment} CI checks it is in sync ({TEST_REL}).\n"
    )


def _py_item(value: object) -> str:
    """One dict value: a string, a number (``KIND_REVISE_MAX_UNITS``), or a tuple of strings (``KIND_WAITS_FOR``)."""
    if isinstance(value, int):
        return str(value)
    if isinstance(value, tuple):
        return "(" + ", ".join(f'"{v}"' for v in value) + ("," if len(value) == 1 else "") + ")"
    return f'"{value}"'


def _py_value(value: object) -> str:
    if isinstance(value, dict):
        if not value:
            return "{}"
        body = "".join(f'    "{k}": {_py_item(v)},\n' for k, v in value.items())
        return "{\n" + body + "}"
    items = list(value)  # type: ignore[arg-type]
    if not items:
        return "()"
    if len(items) == 1:
        return f'("{items[0]}",)'  # ruff format keeps a one-item tuple on one line
    return "(\n" + "".join(f'    "{v}",\n' for v in items) + ")"


def render_python(decl: Declaration) -> str:
    lines = [
        header("#"),
        f'"""The kinds of work, generated from {CONTRACT_REL}. Stdlib only."""',
        "",
        "from __future__ import annotations",
        "",
        "import re",
        "",
    ]
    for name, comment, value in constants(decl):
        if isinstance(value, dict):
            nested = any(isinstance(v, tuple) for v in value.values())
            numbers = bool(value) and all(isinstance(v, int) for v in value.values())
            kind = "dict[str, tuple[str, ...]]" if nested else "dict[str, int]" if numbers else "dict[str, str]"
        else:
            kind = "tuple[str, ...]"
        lines += [f"#: {comment}", f"{name}: {kind} = {_py_value(value)}", ""]
    return "\n".join(lines) + "\n" + _actions_python()


def _ts_value(value: object) -> str:
    if isinstance(value, dict):
        if not value:
            return "{}"
        body = "".join(f"  {k if _TS_KEY.match(k) else repr(k)}: '{v}',\n" for k, v in value.items())
        return "{\n" + body + "}"
    items = list(value)  # type: ignore[arg-type]
    if not items:
        return "[]"
    return "[\n" + "".join(f"  '{v}',\n" for v in items) + "]"


def render_ts(decl: Declaration) -> str:
    """The console's copy (src/), prettier-stable."""
    parts = [header("//"), f"/** The kinds of work, generated from {CONTRACT_REL}. */\n"]
    for name, comment, value in constants(decl):
        if name not in TS_CONSTANTS:
            continue
        if isinstance(value, dict):
            # `as const` keeps the literal keys, so `keyof typeof` names the kinds of work.
            parts.append(f"\n/** {comment} */\nexport const {name} = {_ts_value(value)} as const\n")
            continue
        decl_line = f"export const {name}: readonly string[] = "
        inline = "[" + ", ".join(f"'{v}'" for v in value) + "]"  # type: ignore[union-attr]
        # Prettier collapses an array that fits the print width (100).
        rendered = inline if len(decl_line) + len(inline) <= 100 else _ts_value(value)
        parts.append(f"\n/** {comment} */\n{decl_line}{rendered}\n")
    parts.append(_ACTIONS_TS)
    return "".join(parts)


def render_shell(decl: Declaration) -> str:
    """Space-separated lists and lookup functions: no arrays, so bash 3.2 (macOS) reads it."""
    head = header("#") + "# Assignments and functions only: sourcing this file exports nothing.\n"
    lines = [head + "# shellcheck shell=bash disable=SC2034 # read by the scripts that source this file"]
    for name, comment, value in constants(decl):
        lines.append(f"# {comment}")
        if isinstance(value, dict):
            fn = f"smd_{name.lower()}"
            arms = " ".join(f"{k}) echo '{' '.join(v) if isinstance(v, tuple) else v}' ;;" for k, v in value.items())
            lines.append(f'{fn}() {{ case "$1" in {arms} *) return 1 ;; esac; }}')
            lines.append(f"SMD_{name}_KEYS='{' '.join(value)}'")
        else:
            lines.append(f"SMD_{name}='{' '.join(value)}'")  # type: ignore[arg-type]
    return "\n".join(lines) + "\n"


def outputs(root: Path) -> dict[Path, str]:
    """Every generated file and the text it must hold."""
    decl = load(root / CONTRACT_REL)
    py = render_python(decl)
    vocabulary = root / VOCABULARY_REL
    out = {
        root / SHELL_REL: render_shell(decl),
        root / TS_REL: render_ts(decl),
        vocabulary: render_vocabulary(vocabulary.read_text(encoding="utf-8")),
    }
    out.update({root / rel: py for rel in PYTHON_RELS})
    return out
