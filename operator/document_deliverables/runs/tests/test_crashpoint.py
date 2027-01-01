"""Crash points: no-op by default, a record of every point reached, and a hard exit at a named
(point, task, ordinal) that does not move when two tasks interleave differently."""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

import pytest

from document_deliverables.runs.core import crashpoint
from document_deliverables.runs.reference.matrix import targets
from document_deliverables.runs.reference.scenarios import by_id
from document_deliverables.runs.reference.scenarios.schema_second import SECOND_TABLE_CRASH_POINTS as CRASH_POINTS

OPERATOR = Path(__file__).resolve().parents[3]
# Task 1 and task 2 each commit once; the order between them is the scheduler's.
_ONE_THEN_TWO = "crashpoint.hit('step_committed', 1)\ncrashpoint.hit('step_committed', 2)\n"
_TWO_THEN_ONE = "crashpoint.hit('step_committed', 2)\ncrashpoint.hit('step_committed', 1)\n"


def _run(body: str, env: dict[str, str]) -> int:
    script = "from document_deliverables.runs.core import crashpoint\n" + body
    proc = subprocess.run(  # noqa: S603 - argv is the interpreter and a literal script; no shell
        [sys.executable, "-c", script], cwd=OPERATOR, env={"PYTHONPATH": str(OPERATOR), **env}, check=False
    )
    return proc.returncode


def test_the_points_are_the_tables() -> None:
    assert crashpoint.POINTS == CRASH_POINTS


def test_no_fault_set_is_a_no_op(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv(crashpoint.ENV, raising=False)
    for point in crashpoint.POINTS:
        crashpoint.hit(point, 1)
    with pytest.raises(ValueError):
        crashpoint.hit("lunch", 1)


@pytest.mark.parametrize("order", [_ONE_THEN_TWO, _TWO_THEN_ONE])
def test_a_task_named_kill_lands_whatever_the_interleaving(order: str) -> None:
    """The flake this design removes: a process-wide ordinal ``step_committed:2`` meant task 2 in one
    order and task 1 in the other. ``<point>:<task>:<ordinal>`` means the same commit in both."""
    assert _run(order, {crashpoint.ENV: "step_committed:2:1"}) == crashpoint.KILL_CODE
    # Falsifier: an ordinal task 2 never reaches leaves the process running to the end, in either order.
    assert _run(order, {crashpoint.ENV: "step_committed:2:2"}) == 0


def test_a_malformed_fault_is_refused_not_ignored() -> None:
    assert _run(_ONE_THEN_TWO, {crashpoint.ENV: "step_committed:2"}) not in (0, crashpoint.KILL_CODE)
    with pytest.raises(ValueError):
        crashpoint.parse("lunch:1:1")


def test_record_lists_every_point_per_task(tmp_path: Path) -> None:
    log = tmp_path / "points.log"
    body = _ONE_THEN_TWO + "crashpoint.hit('step_committed', 1)\n"
    assert _run(body, {crashpoint.ENV: "record", crashpoint.LOG_ENV: str(log)}) == 0
    assert log.read_text().split() == ["step_committed:1:1", "step_committed:2:1", "step_committed:1:2"]


def test_arm_counts_from_the_moment_it_is_armed(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv(crashpoint.ENV, "record")
    monkeypatch.setenv(crashpoint.LOG_ENV, "/dev/null")
    crashpoint.hit("effect_sent", 7)
    crashpoint.arm("effect_sent", 7, 2)
    crashpoint.hit("effect_sent", 7)  # the first since arming: no kill
    crashpoint.hit("effect_sent", 8)  # another task's point never counts toward task 7's
    crashpoint.reset()
    monkeypatch.delenv(crashpoint.ENV)


def test_the_matrix_kills_every_primary_point_and_companions_only_before_the_primary_claims() -> None:
    row = by_id("lead_quick_answer_beside_long_step")
    seen = [
        ("after_submit", 1, 1),
        ("after_submit", 2, 1),
        ("after_claim", 1, 1),
        ("after_claim", 2, 1),
        ("step_committed", 1, 1),  # the companion's commit: its timing against the primary's end is the row's
        ("step_committed", 2, 1),
    ]
    assert targets(row, seen, primary=2) == [
        ("after_submit", 1, 1),
        ("after_submit", 2, 1),
        ("after_claim", 1, 1),
        ("after_claim", 2, 1),
        ("step_committed", 2, 1),
    ]
