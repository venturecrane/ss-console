"""The many-batch rows (a step of many paid work runs, each under its own ceiling), driven end to end through
the real runner and stand-ins, each with a kill at every crash point it reaches where the row asks (D24)."""

from __future__ import annotations

from pathlib import Path

import pytest

from document_deliverables.runs.reference.harness import run_scenario
from document_deliverables.runs.reference.matrix import kill_matrix
from document_deliverables.runs.reference.observe import check_expect, observe
from document_deliverables.runs.reference.scenarios import f_rows
from document_deliverables.runs.reference.scenarios.schema import Scenario


@pytest.mark.parametrize("row", f_rows.ROWS, ids=lambda r: r.id)
def test_f_row(row: Scenario, tmp_path: Path) -> None:
    run_scenario(row, tmp_path / "state")
    assert check_expect(row, observe(row, tmp_path / "state")) == []


@pytest.mark.parametrize("row", [r for r in f_rows.ROWS if r.kill_matrix], ids=lambda r: r.id)
def test_f_row_kill_matrix(row: Scenario, tmp_path: Path) -> None:
    assert kill_matrix(row, tmp_path) == []
