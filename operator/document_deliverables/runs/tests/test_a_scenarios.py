"""Builder A's rows of the scenario table (the memo, spend, outside acts and read-back), driven end to end
through the real runner and stand-ins, each with a kill at every crash point it reaches where the row asks (D24).

A row that needs another builder's function is still run, never skipped: it is
reported xfail only when the driver failed with exactly that function's
NotImplementedError, raised from that function (the same rule as the lead rows).
"""

from __future__ import annotations

from pathlib import Path

import pytest

from document_deliverables.runs.reference.harness import DriverFailed, run_scenario
from document_deliverables.runs.reference.matrix import kill_matrix
from document_deliverables.runs.reference.observe import check_expect, observe
from document_deliverables.runs.reference.scenarios import a_rows
from document_deliverables.runs.reference.scenarios.schema import Scenario
from document_deliverables.runs.tests.test_lead_scenarios import waiting_problems

# row id -> (module under core/, function, builder) it waits on.
WAITS_ON: dict[str, tuple[str, str, str]] = {}


def _expect_waiting(row: Scenario, exc: DriverFailed) -> None:
    module, function, builder = WAITS_ON[row.id]
    problems = waiting_problems(exc.stderr, module, function, builder)
    assert problems == [], problems
    pytest.xfail(f"waits on builder {builder}: core/{module}.py {function}")


@pytest.mark.parametrize("row", a_rows.ROWS, ids=lambda r: r.id)
def test_a_row(row: Scenario, tmp_path: Path) -> None:
    try:
        run_scenario(row, tmp_path / "state")
    except DriverFailed as exc:
        if row.id not in WAITS_ON:
            raise
        _expect_waiting(row, exc)
    assert row.id not in WAITS_ON, f"{row.id} now runs: take it out of WAITS_ON"
    assert check_expect(row, observe(row, tmp_path / "state")) == []


@pytest.mark.parametrize("row", [r for r in a_rows.ROWS if r.kill_matrix], ids=lambda r: r.id)
def test_a_row_kill_matrix(row: Scenario, tmp_path: Path) -> None:
    try:
        problems = kill_matrix(row, tmp_path)
    except DriverFailed as exc:
        if row.id not in WAITS_ON:
            raise
        _expect_waiting(row, exc)
    assert row.id not in WAITS_ON, f"{row.id} now runs: take it out of WAITS_ON"
    assert problems == []


def test_every_a_row_is_run_or_marked() -> None:
    """No row of builder A's silently drops out of the suite."""
    ids = {r.id for r in a_rows.ROWS}
    assert set(WAITS_ON) <= ids
    assert len(ids) == len(a_rows.ROWS)
