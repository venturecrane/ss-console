"""What still takes a task queued on a seat, by its kind key, computed from the two places that decide it.

* The firm's workspace takes a waiting task of a kind in a workspace's ``workrunner.enabled_kinds``
  (``ops-machine/workspaces.json``), read off the seat by ``document_deliverables/pickup/candidates.py``: its
  ``LANE_KINDS`` maps a kind's keys to its kind, and a drafting key's kind is its class.
* The seat runs a task itself when the ``jobs`` command its kind's child starts is one the build still has
  (``tasks/seat_verbs.VERBS``; on a seat, ``tasks/work_kind_proof.runs_on_seat``).

A key neither covers is taken by nothing: a task of it waits for good and needs a hand finish. What SMD reads
about a waiting task (the seat's page, the request card, the hourly reading) says which, and none of the three
can read these files where it runs, so ``operator/bin/gen-work-kinds.py`` writes each a copy, with the kinds' own, and the same check holds them in sync. Switching a kind on or off changes the words with it.
"""

from __future__ import annotations

import ast
import importlib.util
import json
import sys
from pathlib import Path
from types import ModuleType

from bin.lib import work_kinds, work_kinds_gen, work_kind_fingerprints

OPERATOR = Path(__file__).resolve().parents[2]
SOURCES = "operator/ops-machine/workspaces.json and the seat's own commands (operator/bin/lib/work_kind_takers_gen.py)"
PYTHON_RELS = ("operator/runners/tasks/tasks/work_kind_takers.py", "operator/bin/lib/work_kind_takers.py")
TS_REL = "src/lib/operator/work-kind-takers.generated.ts"
_WORKSPACE = ("WORKSPACE_KEYS", "Kind of work keys whose waiting task a firm's workspace takes off the seat.")
_SEAT = ("SEAT_RUN_KEYS", "Kind of work keys whose tasks the seat still runs itself, each with every class under it.")


def _module(name: str, path: Path) -> ModuleType:
    spec = importlib.util.spec_from_file_location(name, path)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module  # before it runs: a dataclass looks its module up by name
    spec.loader.exec_module(module)
    return module


def workspace_keys(enabled: set[str], task_kinds: dict[str, str]) -> tuple[str, ...]:
    """The kind keys of the enabled kinds: a kind's own by ``LANE_KINDS``, any other a drafting class."""
    keys = {key for key, kind in task_kinds.items() if kind in enabled}
    drafting = enabled - set(task_kinds.values())
    return tuple(sorted(keys | {f"{work_kinds.KIND_SKILL['drafting']}.{kind}" for kind in drafting}))


def _setup_command(pkg: Path) -> str:
    """The command a library setup task runs on the drafting kind (``library_setup_work_kind.CHILD``), read without
    importing it: its module needs the runner's own libraries."""
    for node in ast.parse((pkg / "library_setup_work_kind.py").read_text(encoding="utf-8")).body:
        if isinstance(node, ast.Assign) and [getattr(t, "id", "") for t in node.targets] == ["CHILD"]:
            return str(ast.literal_eval(node.value))
    raise ValueError("library_setup_work_kind.py names no CHILD")


def seat_run_keys() -> tuple[str, ...]:
    """The kind keys the seat's build still has a run for."""
    runner = OPERATOR / "runners" / "tasks"
    sys.path.insert(0, str(runner))
    try:
        from tasks import work_kind_proof
    finally:
        sys.path.remove(str(runner))
    pkg, verbs = runner / "tasks", work_kind_proof.seat_verbs()
    index = work_kind_fingerprints.module_index(pkg)
    commands = {
        work_kind: work_kind_fingerprints._subcommand(index[work_kind_fingerprints.work_kind_root(work_kind, index)])
        for work_kind in work_kinds.QUEUED_KINDS
    }
    keys = {work_kinds.KIND_SKILL[work_kind] for work_kind, command in commands.items() if command in verbs}
    if _setup_command(pkg) in verbs:
        setup = {"kind": work_kind_proof.LIBRARY_SETUP_CLASS}
        keys |= {work_kind_proof.work_kind_key("drafting", e) for e in (setup, {**setup, "mode": "accept"})}
    return tuple(sorted(keys))


def constants() -> list[tuple[str, str, tuple[str, ...]]]:
    machine = OPERATOR / "ops-machine"
    spaces = json.loads((machine / "workspaces.json").read_text(encoding="utf-8"))["workspaces"].values()
    enabled = {k for ws in spaces for k in ((ws.get("workrunner") or {}).get("enabled_kinds") or [])}
    kinds = _module(
        "_candidates_for_work_kind_takers", OPERATOR / "document_deliverables" / "pickup" / "candidates.py"
    ).TASK_KINDS
    return [(*_WORKSPACE, workspace_keys(enabled, dict(kinds))), (*_SEAT, seat_run_keys())]


_PY_RULE = '''

def nothing_takes(key: str) -> bool:
    """Whether a task of this kind key, queued on a seat, is taken by nothing: no workspace takes it off the
    seat and the seat has no run for it. It never starts, whatever is repaired, and needs a hand finish."""
    return key not in WORKSPACE_KEYS and not any(key == k or key.startswith(f"{k}.") for k in SEAT_RUN_KEYS)
'''
_TS_RULE = """
/**
 * Whether a task of this kind key, queued on a seat, is taken by nothing: no workspace takes it off the seat
 * and the seat has no run for it. It never starts, whatever is repaired, and needs a hand finish.
 */
export function nothingTakes(key: string): boolean {
  return (
    !WORKSPACE_KEYS.includes(key) &&
    !SEAT_RUN_KEYS.some((k) => key === k || key.startsWith(`${k}.`))
  )
}
"""


def outputs(root: Path) -> dict[Path, str]:
    """Every generated copy and the text it must hold."""
    found = constants()
    py = [work_kinds_gen.header("#", SOURCES), '"""What still takes a task queued on a seat. Stdlib only."""', ""]
    py += ["from __future__ import annotations", ""]
    ts = [work_kinds_gen.header("//", SOURCES), "/** What still takes a task queued on a seat. */\n"]
    for name, comment, value in found:
        py += [f"#: {comment}", f"{name}: tuple[str, ...] = {work_kinds_gen._py_value(value)}", ""]
        ts.append(f"\n/** {comment} */\nconst {name}: readonly string[] = {work_kinds_gen._ts_value(value)}\n")
    out = {root / rel: "\n".join(py) + _PY_RULE for rel in PYTHON_RELS}
    return {**out, root / TS_REL: "".join(ts) + _TS_RULE}
