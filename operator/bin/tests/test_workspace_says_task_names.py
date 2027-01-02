"""Every name the firm's workspace says of the task package, which runs on the Operator, is one the package has."""

from __future__ import annotations

import ast
import re
from pathlib import Path

OPERATOR = Path(__file__).resolve().parents[2]
SENDERS = ("document_deliverables", "ops-machine")
PACKAGE = ("tasks", "jobs")
#: In a text the workspace sends: a module by its whole name, or a line of Python that imports from one.
SAID = re.compile(r"(?:^|(?<=[\s\"'`]))(?:tasks|jobs)(?:\.[a-z_]\w*)+(?=$|[\s\"'`;,)])")
FROM = re.compile(r"from ((?:tasks|jobs)(?:\.\w+)*) import ([\w, ]+)")
#: Columns of the workspace's own table, and the pins file.
NO_MODULE = {"jobs.state", "jobs.attempt", "jobs.cursor_step", "jobs.pending_rerun_json", "jobs.txt"}


def _said(code: ast.AST) -> set[str]:
    """Each module, or name in one, that ``code`` imports, or names in a text it holds, of the task package, by either name."""
    said: set[str] = set()
    for node in ast.walk(code):
        if isinstance(node, ast.ImportFrom) and not node.level and (node.module or "").split(".")[0] in PACKAGE:
            said |= {f"{node.module}.{a.name}" for a in node.names}
        elif isinstance(node, ast.Import):
            said |= {a.name for a in node.names if a.name.split(".")[0] in PACKAGE and "." in a.name}
        elif isinstance(node, ast.Constant) and isinstance(node.value, str):
            said |= set(SAID.findall(node.value))
            for module, names in FROM.findall(node.value):
                said |= {f"{module}.{part.split()[0]}" for part in names.split(",") if part.split()}
    return said - NO_MODULE


def _said_by_the_workspace() -> set[str]:
    files = [f for folder in SENDERS for f in (OPERATOR / folder).rglob("*.py") if "tests" not in f.parts]
    return set().union(*(_said(ast.parse(f.read_text(encoding="utf-8"))) for f in files))


def _names(module: Path) -> set[str]:
    """Every name ``module`` defines or imports; of one that only points at its new home (test_moved_pointers.py), its home's."""
    names: set[str] = set()
    source = module.read_text(encoding="utf-8")
    if home := re.search(r'^    sys\.modules\[__name__\] = importlib\.import_module\("([\w.]+)"\)$', source, re.M):
        return _names((OPERATOR / Path(*home[1].split("."))).with_suffix(".py"))
    for node in ast.walk(ast.parse(source)):
        if isinstance(node, (ast.FunctionDef, ast.ClassDef)):
            names.add(node.name)
        elif isinstance(node, (ast.Import, ast.ImportFrom)):
            names |= {a.asname or a.name for a in node.names}
        elif isinstance(node, ast.Name) and isinstance(node.ctx, ast.Store):
            names.add(node.id)
    return names


def test_everything_the_workspace_says_of_the_task_package_is_there() -> None:
    """The workspace is released apart from the Operator: a name it says that a rename took away would end its
    command on the Operator, and only there."""
    said = sorted(_said_by_the_workspace())
    assert len(said) > 50
    assert [name for name in said if name.startswith("jobs.")] == []
    missing = []
    for name in said:
        path = OPERATOR / "runners/tasks" / Path(*name.split("."))
        if path.with_suffix(".py").is_file() or path.is_dir():
            continue
        parent = path.parent / "__init__.py" if path.parent.is_dir() else path.parent.with_suffix(".py")
        if not parent.is_file() or path.name not in _names(parent):
            missing.append(name)
    assert missing == []
