"""Builder C's rows of the scenario table (declarations, kind versions, re-runs, drain), driven end to
end through the real runner and stand-ins, each also run with a kill at every crash point it reaches (D24).

A row that needs another builder's function is still run, never skipped: it
counts as waiting only when the driver failed with exactly that function's
NotImplementedError, raised from that function (the rule in
test_lead_scenarios.py). The entry must leave WAITS_ON the day the row passes.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from document_deliverables.runs.reference.harness import DriverFailed, run_scenario
from document_deliverables.runs.reference.matrix import kill_matrix
from document_deliverables.runs.reference.observe import check_expect, observe
from document_deliverables.runs.reference.scenarios import c_rows
from document_deliverables.runs.reference.scenarios.schema import DECLARATION_DEFECTS, Scenario
from document_deliverables.runs.tests.test_lead_scenarios import waiting_problems

# row id -> (module under core/, function, builder) it waits on.
WAITS_ON: dict[str, tuple[str, str, str]] = {}


def _run_or_wait(row: Scenario, call: object) -> object:
    try:
        return call()  # type: ignore[operator]
    except DriverFailed as exc:
        if row.id not in WAITS_ON:
            raise
        module, function, builder = WAITS_ON[row.id]
        problems = waiting_problems(exc.stderr, module, function, builder)
        assert problems == [], problems
        pytest.xfail(f"waits on builder {builder}: core/{module}.py {function}")


@pytest.mark.parametrize("row", c_rows.ROWS, ids=lambda r: r.id)
def test_c_row(row: Scenario, tmp_path: Path) -> None:
    _run_or_wait(row, lambda: run_scenario(row, tmp_path / "state"))
    assert row.id not in WAITS_ON, f"{row.id} now runs: take it out of WAITS_ON"
    assert check_expect(row, observe(row, tmp_path / "state")) == []


@pytest.mark.parametrize("row", [r for r in c_rows.ROWS if r.kill_matrix], ids=lambda r: r.id)
def test_c_row_kill_matrix(row: Scenario, tmp_path: Path) -> None:
    problems = _run_or_wait(row, lambda: kill_matrix(row, tmp_path))
    assert row.id not in WAITS_ON, f"{row.id} now runs: take it out of WAITS_ON"
    assert problems == []


def test_every_c_row_is_run_or_marked() -> None:
    ids = {r.id for r in c_rows.ROWS}
    assert set(WAITS_ON) <= ids
    assert len(ids) == len(c_rows.ROWS)
    planted = {r.plant_defect for r in c_rows.ROWS if r.plant_defect}
    assert planted == set(DECLARATION_DEFECTS)
