"""Script actions builder C fills: drains, restarts on a new kind version, a removed kind, a planted defect.

``driver.kinds_dir`` is the row's private copy of the reference kinds, so a
change here never touches the real ones; ``driver.restart()`` closes the
runner and starts a fresh one on the same directory (D20).

A declaration is changed by loading it, editing the data and writing it back
with ``dump_toml``, never by editing its text, so a planted defect is exactly
the one named and nothing else about the kind moves.
"""

from __future__ import annotations

import json
import tomllib
from pathlib import Path
from typing import TYPE_CHECKING, Any

from document_deliverables.runs.core import drain as drain_core
from document_deliverables.runs.reference.scenarios import schema

if TYPE_CHECKING:
    from collections.abc import Callable

    from document_deliverables.runs.reference.harness import Driver

PLANTED_VERB = "undeclared_verb"
PLANTED_QUESTION = "undeclared_question"


# -- reading and writing a declaration -----------------------------------------------------------


def read_decl(path: Path) -> dict[str, Any]:
    with path.open("rb") as fh:
        return tomllib.load(fh)


def _value(v: Any) -> str:
    if isinstance(v, bool):
        return "true" if v else "false"
    if isinstance(v, int):
        return str(v)
    if isinstance(v, str):
        return json.dumps(v, ensure_ascii=False)  # a JSON string is a valid TOML basic string
    if isinstance(v, list):
        return "[" + ", ".join(_value(x) for x in v) + "]"
    raise TypeError(f"no TOML spelling for {type(v).__name__}")


def _is_table_array(v: Any) -> bool:
    return isinstance(v, list) and bool(v) and all(isinstance(x, dict) for x in v)


def _table(lines: list[str], prefix: str, table: dict[str, Any]) -> None:
    for k, v in table.items():
        if not isinstance(v, dict) and not _is_table_array(v):
            lines.append(f"{k} = {_value(v)}")
    for k, v in table.items():
        name = f"{prefix}.{k}" if prefix else k
        if isinstance(v, dict):
            lines += ["", f"[{name}]"]
            _table(lines, name, v)
        elif _is_table_array(v):
            for item in v:
                lines += ["", f"[[{name}]]"]
                _table(lines, name, item)


def dump_toml(data: dict[str, Any]) -> str:
    """The declaration's shape only: scalars, string and integer lists, tables, arrays of tables."""
    lines: list[str] = []
    _table(lines, "", data)
    return "\n".join(lines).lstrip("\n") + "\n"


def write_decl(path: Path, data: dict[str, Any]) -> None:
    text = dump_toml(data)
    if tomllib.loads(text) != data:
        raise ValueError(f"{path}: the rewritten declaration does not read back as written")
    tmp = path.with_suffix(".tmp")
    tmp.write_text(text, encoding="utf-8")
    tmp.replace(path)


# -- planted defects ------------------------------------------------------------------------------


def _plant_unknown_key(raw: dict[str, Any]) -> None:
    raw["surprise"] = True


def _plant_effect_verb(raw: dict[str, Any]) -> None:
    raw["step"][-1].setdefault("effects", []).append(PLANTED_VERB)


def _plant_question_code(raw: dict[str, Any]) -> None:
    raw["step"][0].setdefault("asks", []).append(PLANTED_QUESTION)


def _plant_cycle(raw: dict[str, Any]) -> None:
    """A step S after D, and now D after S: a cycle whatever else the kind declares."""
    later = next(s for s in raw["step"] if s.get("after"))
    earlier = next(s for s in raw["step"] if s["id"] == later["after"][0])
    earlier.setdefault("after", []).append(later["id"])


def _plant_agent_without_check(raw: dict[str, Any]) -> None:
    agents = [s for s in raw["step"] if s.get("mode") == "agent"] or raw["step"][:1]
    agents[0]["mode"] = "agent"
    agents[0].pop("check", None)


PLANTERS: dict[str, Callable[[dict[str, Any]], None]] = {
    "unknown_key": _plant_unknown_key,
    "undeclared_effect_verb": _plant_effect_verb,
    "undeclared_question_code": _plant_question_code,
    "step_cycle": _plant_cycle,
    "agent_step_without_check": _plant_agent_without_check,
}


def _kind_toml(driver: Driver) -> Path:
    return driver.kinds_dir / driver.row.kind / "kind.toml"


def plant_defect(driver: Driver, defect: str) -> None:
    """Before the runner starts: rewrite ``driver.kinds_dir / driver.row.kind / "kind.toml"`` with ``defect``."""
    if set(PLANTERS) != set(schema.DECLARATION_DEFECTS):
        raise RuntimeError("PLANTERS and the table's DECLARATION_DEFECTS disagree")
    path = _kind_toml(driver)
    raw = read_decl(path)
    PLANTERS[defect](raw)
    write_decl(path, raw)


# -- release and removal --------------------------------------------------------------------------


def drain(driver: Driver, action: schema.Drain, index: int) -> None:
    """Ask for a drain; the runner pauses the running step and stays down until RestartWithKindVersion (D20)."""
    drain_core.request(driver.store, now=driver.clock.now())


def new_version(raw: dict[str, Any], action: schema.RestartWithKindVersion) -> dict[str, Any]:
    """The declaration a release ships: the new version, what it resumes from, the dropped steps gone.

    A dropped step is also taken out of every other step's ``after``: a
    release that drops a step ships a declaration that loads, so what the row
    tests is the task's resume, not a broken kind.
    """
    out = dict(raw)
    out["version"] = action.version
    out["resumes_from"] = list(action.resumes_from)
    dropped = set(action.drops_steps)
    steps = []
    for step in raw["step"]:
        if step["id"] in dropped:
            continue
        kept = dict(step)
        if "after" in kept:
            kept["after"] = [a for a in kept["after"] if a not in dropped]
        steps.append(kept)
    out["step"] = steps
    return out


def restart_with_kind_version(driver: Driver, action: schema.RestartWithKindVersion, index: int) -> None:
    """Rewrite the row's kind to ``action.version`` (``resumes_from``, ``drops_steps``), then ``driver.restart()``."""
    path = _kind_toml(driver)
    write_decl(path, new_version(read_decl(path), action))
    driver.restart()


def remove_kind(driver: Driver, action: schema.RemoveKind, index: int) -> None:
    """Remove the row's kind declaration from ``driver.kinds_dir`` and let the registry see it gone."""
    _kind_toml(driver).unlink(missing_ok=True)
    driver.registry.scan()
