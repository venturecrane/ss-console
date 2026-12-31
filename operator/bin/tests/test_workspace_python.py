"""The lines work-health runs on a workspace, run by a real shell in a checkout on either side of the move."""

import re
import subprocess
from pathlib import Path

import pytest

from bin.lib import (
    work_health_workspace_eight,
    work_health_workspace_preferences,
    work_health_workspace_stock,
    work_health_workspace_structure,
    work_health_workspace_tasks,
)

LINES = {
    "record": work_health_workspace_eight.COMMAND,
    "support.result_preferences": work_health_workspace_preferences.COMMAND,
    "support.result_structure": work_health_workspace_structure.COMMAND,
    "support.stock_keeper": work_health_workspace_stock.command("hermes-example-firm"),
    "support.handed": work_health_workspace_tasks.NO_VOICE,
}
OPERATOR = Path(__file__).resolve().parents[2]


def _old(module: str) -> str:
    return module.replace("support.", "workrunner_adapters.") if module.startswith("support.") else f"eight.{module}"


def _checkout(home: Path, moved: bool, venvs: tuple[str, ...]) -> Path:
    """A home with a checkout from before the move or after it, and the venvs named; each python says what it was run with."""
    op = home / "dev/ss-console/operator"
    for module in LINES:
        name = f"document_deliverables.{module}" if moved else _old(module)
        file = op / (name.replace(".", "/") + ".py")
        file.parent.mkdir(parents=True, exist_ok=True)
        file.write_text("")
    for venv in venvs:
        python = op / "runners" / venv / ".venv/bin/python"
        python.parent.mkdir(parents=True)
        python.write_text(f'#!/bin/sh\necho "{venv} $PWD $PYTHONPATH $*"\n')
        python.chmod(0o755)
    return op


def _said(home: Path, line: str) -> str:
    run = subprocess.run(["bash", "-c", line, "x", "hermes-example-firm"], capture_output=True, text=True, env={"HOME": str(home), "PATH": "/usr/bin:/bin"}, timeout=30)  # noqa: S603 - the line under test  # fmt: skip
    return run.stdout


@pytest.mark.parametrize("module", LINES)
@pytest.mark.parametrize(
    ("moved", "venvs", "ran"),
    [(False, ("jobs",), "jobs"), (True, ("jobs",), "jobs"), (True, ("jobs", "tasks"), "tasks"), (True, ("tasks",), "tasks")],
)  # fmt: skip
def test_the_program_is_run_by_the_name_and_the_python_the_checkout_has(
    tmp_path: Path, module: str, moved: bool, venvs: tuple[str, ...], ran: str
) -> None:
    op = _checkout(tmp_path, moved, venvs)
    name = f"document_deliverables.{module}" if moved else _old(module)
    path = f"{op}:{op}/runners/tasks:{op}/runners/jobs"
    first = _said(tmp_path, LINES[module]).splitlines()[0]
    assert first.startswith(f"{ran} {op} {path} -m {name} "), first


@pytest.mark.parametrize("module", LINES)
def test_a_workspace_with_no_venv_prints_no_listing(tmp_path: Path, module: str) -> None:
    _checkout(tmp_path, True, ())
    assert _said(tmp_path, LINES[module]).replace("STOCKEND", "").strip() == ""


def test_the_programs_are_in_this_checkout_and_no_other_line_names_a_venv() -> None:
    assert [
        m for m in LINES if not (OPERATOR / "document_deliverables" / (m.replace(".", "/") + ".py")).is_file()
    ] == []
    named = {p.name for p in (OPERATOR / "bin/lib").glob("work_health*.py") if re.search(r"/\.venv/", p.read_text())}
    assert named == set()
