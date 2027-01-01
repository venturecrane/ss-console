"""THE RAILS (2027-01-01): every name of the seat's own code that a workspace says to a seat, frozen in rails_seat_names.json.

A seat is released apart from the workspace, so a name said to it must go on answering while the code behind it moves.
Read from the code as it stands: the module after each ``-m``, and each import of ours inside a program kept as text.
A name on the list that is gone from the seat's code fails, and so does a name said that is not on the list, or a module
worked out as the program runs, which nobody could hold to the list.

After a deliberate change: ``python -m document_deliverables.tests.test_rails_seat_names`` prints what the code says now.
"""

from __future__ import annotations

import ast
import importlib
import importlib.util
import json
import re
from collections.abc import Iterator
from pathlib import Path

import pytest

OPERATOR = Path(__file__).resolve().parents[2]
LISTED = Path(__file__).with_name("rails_seat_names.json")
#: Where the workspace's code lies, and where each package it names on a seat is kept.
WORKSPACE = ("document_deliverables", "ops-machine")
#: And the files outside them: the runner's two seats, which a litigation child opens on the workspace, and SMD's own programs
#: that run a module on a seat or print the line to run there. The rest of both folders runs its own checkout's copy.
ALSO = (
    "runners/tasks/tasks/seat.py",
    "runners/tasks/tasks/workspace_seat.py",
    "bin/work-kind-proof.sh",
    "bin/lib/decommission_inventory.py",
    "bin/lib/work_health_page_store.py",
    "bin/lib/work_health_proof.py",
)
ROOTS = {
    "tasks": "runners/tasks",
    "workspace_broker": "",
    "smokeball_connector": "connectors/smokeball",
    "records_contract": "connectors/_contract",
    "operator_connector_sdk": "connectors/_sdk",
}
_OURS = rf"(?:{'|'.join(ROOTS)})(?:\.\w+)*"
_RUN = re.compile(rf"-m[\"',\s]+({_OURS})\b")
_IMPORT = re.compile(r"(?:^|[;:\n\"'])[ \t]*import[ \t]+([^\n;\"']+)")
_FROM = re.compile(rf"(?:^|[;:\n\"'])[ \t]*from[ \t]+({_OURS})[ \t]+import[ \t]+(?:\(([^)]*)\)|([^\n;#\"']+))")


def in_text(text: str) -> Iterator[str]:
    """What a program, or a command line, kept as text says: ``-m <module>``, ``<module>:`` for one imported whole,
    ``<module>:<name>`` for a name taken from it, and ``<module>:<name>.<its own>`` for what it uses of that one."""
    yield from (f"-m {m}" for m in _RUN.findall(text))
    taken = [(f"{one.split()[0]}:", one) for got in _IMPORT.findall(text) for one in got.split(",") if one.strip()]
    for module, wrapped, plain in _FROM.findall(text):
        taken += [(f"{module}:{one.split()[0]}", one) for one in (wrapped or plain).split(",") if one.strip()]
    for name, one in taken:
        if re.fullmatch(rf"{_OURS}:\w*", name):
            yield name
            dot = "" if name.endswith(":") else "."
            yield from (f"{name}{dot}{own}" for own in re.findall(rf"(?<![\w.]){one.split()[-1]}\.(\w+)", text))


def in_python(source: str) -> Iterator[str]:
    tree = ast.parse(source)
    prose = {id(n.value) for n in ast.walk(tree) if isinstance(n, ast.Expr)}
    for node in ast.walk(tree):
        if isinstance(node, ast.Constant) and isinstance(node.value, str) and id(node) not in prose:
            yield from in_text(node.value)
        if isinstance(node, ast.keyword) and node.arg == "module" and isinstance(node.value, ast.Constant):
            yield from in_text(f"-m {node.value.value}")
        if not isinstance(node, (ast.List, ast.Tuple)) or any(ast.unparse(e) == "sys.executable" for e in node.elts):
            continue  # its own python: a child on the workspace, not the seat
        for flag, said in zip(node.elts, node.elts[1:]):
            if isinstance(flag, ast.Constant) and flag.value == "-m":
                text = said.value if isinstance(said, ast.Constant) else f"worked out: {ast.unparse(said)}"
                yield from in_text(f"-m {text}") if isinstance(said, ast.Constant) else [text]


def said_now() -> dict[str, list[str]]:
    """Each name -> the files that say it."""
    out: dict[str, set[str]] = {}
    found = [at for top in WORKSPACE for at in (OPERATOR / top).rglob("*") if at.is_file()]
    for at in [*found, *(OPERATOR / name for name in ALSO)]:
        if {"tests", "__pycache__", "node_modules"} & set(at.parts) or at.suffix == ".md":
            continue
        text = at.read_text(encoding="utf-8", errors="replace")
        if at.suffix == ".py":
            names = in_python(text)
        else:  # a shell program's own imports are the workspace's
            text = "\n".join(x for x in text.splitlines() if not x.lstrip().startswith("#"))
            names = (f"-m {m}" for m in _RUN.findall(text))
        for name in names:
            out.setdefault(name, set()).add(at.relative_to(OPERATOR).as_posix())
    return {k: sorted(v) for k, v in sorted(out.items())}


def missing(name: str) -> str:
    """Why a seat built from this tree could not answer to ``name``; "" when it can."""
    if name.startswith("worked out: "):
        return ""  # its values are on the list themselves: each ``module=`` of the one place that builds it
    module, _, taken = name.removeprefix("-m ").partition(":")
    at = OPERATOR / ROOTS[module.split(".")[0]] / module.replace(".", "/")
    file = at.with_suffix(".py") if at.with_suffix(".py").is_file() else at / "__init__.py"
    if not file.is_file():
        return "no such module"
    if name.startswith("-m "):
        main = at / "__main__.py" if at.is_dir() else file
        # A module that only points at its new home runs nothing when it is called by name.
        return "" if main.is_file() and "__main__" in main.read_text(encoding="utf-8") else "does nothing when run"
    held: object = importlib.import_module(module)
    for one in filter(None, taken.split(".")):
        below = importlib.util.find_spec(f"{module}.{one}") if at.is_dir() else None
        held = importlib.import_module(f"{module}.{one}") if below else getattr(held, one, None)
        if held is None:
            return f"no {one} in it"
        at = at / one
    return ""


NAMES: list[str] = json.loads(LISTED.read_text(encoding="utf-8")) if LISTED.is_file() else []


@pytest.mark.parametrize("name", NAMES)
def test_a_listed_name_still_answers(name: str) -> None:
    assert missing(name) == ""


def test_nothing_is_said_to_a_seat_that_is_not_on_the_list() -> None:
    now = said_now()
    assert {k: v for k, v in now.items() if k not in NAMES} == {}, "a seat released before this change has no such name"
    assert sorted(set(NAMES) - set(now)) == [], "on the list and said by nothing: take it off"


if __name__ == "__main__":
    print(json.dumps(list(said_now()), indent=2))
