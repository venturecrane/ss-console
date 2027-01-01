"""The lines work-health runs on a workspace, run by a real shell in a checkout."""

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


PINS = "invented==2\n"
CURRENT, OTHER = hashlib.sha256(PINS.encode()).hexdigest(), hashlib.sha256(b"invented==1\n").hexdigest()


def _checkout(home: Path, stamp: str | None) -> Path:
    """A home with a checkout, and its venv with this stamp ("": its making never ended; None: none there). Its python
    says what it was run with."""
    op = home / "dev/ss-console/operator"
    op.mkdir(parents=True)
    for venv in ("tasks", "jobs")[: 0 if stamp is None else 2]:  # the one before it, whole, is never run
        python = op / "runners" / venv / ".venv/bin/python"
        python.parent.mkdir(parents=True)
        python.write_text(f'#!/bin/sh\necho "{venv} $PWD $PYTHONPATH $*"\n')
        python.chmod(0o755)
        if said := stamp if venv == "tasks" else CURRENT:
            (python.parents[1] / ".jobs-pins.sha256").write_text(f"{said}\n")
    return op


def _said(home: Path, line: str) -> str:
    run = subprocess.run(["bash", "-c", line, "x", "hermes-example-firm"], capture_output=True, text=True, env={"HOME": str(home), "PATH": "/usr/bin:/bin"}, timeout=30)  # noqa: S603 - the line under test  # fmt: skip
    return run.stdout


@pytest.mark.parametrize("module", LINES)
# other pins: newer ones merged, their install put off; none: their install failed
@pytest.mark.parametrize("stamp", [CURRENT, OTHER, ""])
def test_the_program_is_run_from_the_checkout_by_its_venv(tmp_path: Path, module: str, stamp: str) -> None:
    op = _checkout(tmp_path, stamp)
    first = _said(tmp_path, LINES[module]).splitlines()[0]
    assert first.startswith(f"tasks {op} {op}:{op}/runners/tasks -m document_deliverables.{module} "), first


@pytest.mark.parametrize("stamp", [None, "", CURRENT])
def test_a_workspace_that_cannot_answer_is_said_to_be_unread_by_every_reader(tmp_path: Path, stamp: str | None) -> None:
    """No venv, or one whose program breaks: five gaps, and nothing listed as none. FALSIFIER: take a listing with
    no last word for an empty one."""
    op = _checkout(tmp_path, stamp)
    for python in op.glob("runners/tasks/.venv/bin/python"):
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
