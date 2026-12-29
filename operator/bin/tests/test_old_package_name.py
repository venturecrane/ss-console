"""The runner's package under its old name (``operator/runners/jobs``): the firm's workspace has only that folder on
its path until its own piece of docs/plans/product-definition/code-names.md, and says either name. Goes with it."""

from __future__ import annotations

import ast
import json
import os
import re
import subprocess
import sys
from pathlib import Path

import pytest

OPERATOR = Path(__file__).resolve().parents[2]


def _run(*argv: str) -> subprocess.CompletedProcess[str]:
    env = {**os.environ, "PYTHONPATH": str(OPERATOR / "runners" / "jobs")}
    return subprocess.run([sys.executable, *argv], env=env, cwd="/", capture_output=True, text=True, check=False)  # noqa: S603 - this Python, on arguments written in this file


@pytest.mark.parametrize("first", ["jobs.seat, tasks.seat", "tasks.seat, jobs.seat"])
def test_both_names_are_one_module_whichever_comes_first(first: str) -> None:
    """Two copies would keep two sets of module state (a cache, a patched function, an exception class)."""
    said = _run("-c", f"import {first}; print(jobs.seat is tasks.seat, tasks.seat.__spec__.name, tasks.seat.__file__)")
    assert said.stdout.split() == ["True", "tasks.seat", str(OPERATOR / "runners/tasks/tasks/seat.py")], said.stderr


def test_a_module_renamed_with_the_package_answers_to_its_old_name() -> None:
    both = "from jobs.medchron import workspace_job as a; from tasks.medchron import workspace_task as b"
    said = _run(
        "-c", f"{both}; from jobs import job_measures as d; import tasks.task_measures as e; print(a is b, d is e)"
    )
    assert said.stdout.split() == ["True", "True"], said.stderr


@pytest.mark.parametrize("name", ["jobs.seat", "tasks.seat", "jobs.job_lanes", "tasks.work_kinds"])
def test_a_command_runs_under_either_name(name: str) -> None:
    said = _run("-m", name)
    assert said.returncode == 0, said.stderr


SENDERS = ("eight", "workrunner", "workrunner_adapters", "ops-machine")
#: In a text the workspace sends: a module by its whole name, or a line of Python that imports from one.
SAID = re.compile(r"(?:^|(?<=[\s\"'`]))jobs(?:\.[a-z_]\w*)+(?=$|[\s\"'`;,)])")
FROM = re.compile(r"from (jobs(?:\.\w+)*) import ([\w, ]+)")
#: Columns of the work runner's own table, and the pins file.
NO_MODULE = {"jobs.state", "jobs.attempt", "jobs.cursor_step", "jobs.pending_rerun_json", "jobs.txt"}


def _said(code: ast.AST) -> set[str]:
    """Each module, or name in one, that ``code`` imports, or names in a text it holds, of the old package."""
    said: set[str] = set()
    for node in ast.walk(code):
        if isinstance(node, ast.ImportFrom) and not node.level and (node.module or "").split(".")[0] == "jobs":
            said |= {f"{node.module}.{a.name}" for a in node.names}
        elif isinstance(node, ast.Import):
            said |= {a.name for a in node.names if a.name.startswith("jobs.")}
        elif isinstance(node, ast.Constant) and isinstance(node.value, str):
            said |= set(SAID.findall(node.value))
            for module, names in FROM.findall(node.value):
                said |= {f"{module}.{part.split()[0]}" for part in names.split(",") if part.split()}
    return said - NO_MODULE


def _said_by_the_workspace() -> set[str]:
    files = [f for folder in SENDERS for f in (OPERATOR / folder).rglob("*.py") if "tests" not in f.parts]
    return set().union(*(_said(ast.parse(f.read_text(encoding="utf-8"))) for f in files))


def _names(module: Path) -> set[str]:
    """Every name ``module`` defines or imports."""
    names: set[str] = set()
    for node in ast.walk(ast.parse(module.read_text(encoding="utf-8"))):
        if isinstance(node, (ast.FunctionDef, ast.ClassDef)):
            names.add(node.name)
        elif isinstance(node, (ast.Import, ast.ImportFrom)):
            names |= {a.asname or a.name for a in node.names}
        elif isinstance(node, ast.Name) and isinstance(node.ctx, ast.Store):
            names.add(node.id)
    return names


def test_everything_the_workspace_says_of_the_old_package_is_there() -> None:
    """The workspace is released apart from the Operator: a name it says that a rename took away would end its
    command on the Operator, and only there."""
    said = sorted(_said_by_the_workspace())
    assert len(said) > 50
    stand_in = OPERATOR / "runners/jobs/jobs/__init__.py"
    read = _run("-c", f"import json, runpy; print(json.dumps(runpy.run_path({str(stand_in)!r})['_RENAMED']))")
    renamed = json.loads(read.stdout or "null")
    assert renamed, read.stderr
    missing = []
    for old in said:
        path = OPERATOR / "runners/tasks" / Path("tasks", *(renamed.get(part, part) for part in old.split(".")[1:]))
        if path.with_suffix(".py").is_file() or path.is_dir():
            continue
        parent = path.parent / "__init__.py" if path.parent.is_dir() else path.parent.with_suffix(".py")
        if not parent.is_file() or path.name not in _names(parent):
            missing.append(old)
    assert missing == []
