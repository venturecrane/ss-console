"""The lines work-health runs on a workspace, run by a real shell in a checkout on either side of the move."""

import hashlib
import re
import shlex
import subprocess
from datetime import datetime, timezone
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


PINS = "invented==2\n"
CURRENT, OTHER = hashlib.sha256(PINS.encode()).hexdigest(), hashlib.sha256(b"invented==1\n").hexdigest()


def _checkout(home: Path, moved: bool, venvs: dict[str, str]) -> Path:
    """A home with a checkout from before the move or after it, and the venvs named, each with its stamp ("": its making
    never ended). Each python says what it was run with."""
    op = home / "dev/ss-console/operator"
    for module in LINES:
        name = f"document_deliverables.{module}" if moved else _old(module)
        file = op / (name.replace(".", "/") + ".py")
        file.parent.mkdir(parents=True, exist_ok=True)
        file.write_text("")
    (op / "requirements").mkdir()
    (op / "requirements" / "jobs.txt").write_text(PINS)
    for venv, stamp in venvs.items():
        python = op / "runners" / venv / ".venv/bin/python"
        python.parent.mkdir(parents=True)
        python.write_text(f'#!/bin/sh\necho "{venv} $PWD $PYTHONPATH $*"\n')
        python.chmod(0o755)
        if stamp:
            (python.parents[1] / ".jobs-pins.sha256").write_text(f"{stamp}\n")
    return op


def _said(home: Path, line: str) -> str:
    run = subprocess.run(["bash", "-c", line, "x", "hermes-example-firm"], capture_output=True, text=True, env={"HOME": str(home), "PATH": "/usr/bin:/bin"}, timeout=30)  # noqa: S603 - the line under test  # fmt: skip
    return run.stdout


@pytest.mark.parametrize("module", LINES)
@pytest.mark.parametrize(
    ("moved", "venvs", "ran"),
    [
        (False, {"jobs": CURRENT}, "jobs"),
        (True, {"jobs": CURRENT}, "jobs"),
        (True, {"jobs": CURRENT, "tasks": CURRENT}, "tasks"),
        (True, {"tasks": CURRENT}, "tasks"),
        (True, {"jobs": CURRENT, "tasks": ""}, "jobs"),  # the new one's making failed part way
        (True, {"jobs": CURRENT, "tasks": OTHER}, "jobs"),
        (True, {"jobs": OTHER, "tasks": CURRENT}, "tasks"),
        (True, {"jobs": OTHER, "tasks": ""}, "jobs"),  # newer pins, their install put off: the last whole one
        (True, {"jobs": OTHER, "tasks": OTHER}, "tasks"),
    ],
)
def test_the_program_is_run_by_the_name_and_the_python_the_checkout_has(
    tmp_path: Path, module: str, moved: bool, venvs: dict[str, str], ran: str
) -> None:
    op = _checkout(tmp_path, moved, venvs)
    name = f"document_deliverables.{module}" if moved else _old(module)
    path = f"{op}:{op}/runners/tasks:{op}/runners/jobs"
    first = _said(tmp_path, LINES[module]).splitlines()[0]
    assert first.startswith(f"{ran} {op} {path} -m {name} "), first


@pytest.mark.parametrize("venvs", [{}, {"tasks": ""}, {"tasks": "", "jobs": ""}, {"tasks": CURRENT}])
def test_a_workspace_that_cannot_answer_is_said_to_be_unread_by_every_reader(
    tmp_path: Path, venvs: dict[str, str]
) -> None:
    """No whole venv, or one whose program breaks: five gaps, and nothing listed as none. FALSIFIER: take a listing with
    no last word for an empty one."""
    op = _checkout(tmp_path, True, venvs)
    for python in op.glob("runners/*/.venv/bin/python"):
        python.write_text("#!/bin/sh\nexit 1\n")
    ws = {"seat": "example-firm", "app": "ops-example-firm", "slug": "example-firm", "seat_app": "hermes-example-firm"}

    def fly(argv: list[str], _env: object) -> tuple[int, str]:
        if "ssh" not in argv:
            return 0, '[{"state": "started"}]'
        words = shlex.split(argv[-1])
        at = words.index("bash", words.index("bash") + 1) if words.count("bash") > 1 else words.index("bash")
        run = subprocess.run(words[at:], capture_output=True, text=True, env={"HOME": str(tmp_path), "PATH": "/usr/bin:/bin"}, timeout=30)  # noqa: S603 - the listing under test  # fmt: skip
        return run.returncode, run.stdout

    now = datetime(2026, 1, 5, tzinfo=timezone.utc)
    reading, why = work_health_workspace_tasks.read_one(ws, now, fly)
    assert reading is not None, why
    assert [reading[k] for k in ("voice_read", "structure_read", "preferences_read", "eight")] == [False] * 3 + [None]
    assert work_health_workspace_eight.gap(reading["eight"]) == work_health_workspace_eight.GAP
    cache: dict[str, object] = {}
    assert "not checked" in work_health_workspace_stock.read_into(ws, now, cache, fly) and cache == {}


def test_the_programs_are_in_this_checkout_and_no_other_line_names_a_venv() -> None:
    assert [
        m for m in LINES if not (OPERATOR / "document_deliverables" / (m.replace(".", "/") + ".py")).is_file()
    ] == []
    named = {p.name for p in (OPERATOR / "bin/lib").glob("work_health*.py") if re.search(r"/\.venv/", p.read_text())}
    assert named == set()
