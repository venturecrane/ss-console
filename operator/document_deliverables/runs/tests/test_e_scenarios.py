"""The frame-addition rows (the shared agent loop and kept files), driven end to end through the real
runner and stand-ins, each with a kill at every crash point it reaches where the row asks (D24)."""

from __future__ import annotations

from pathlib import Path

import pytest

from document_deliverables.runs.reference.harness import run_scenario
from document_deliverables.runs.reference.matrix import kill_matrix
from document_deliverables.runs.reference.observe import check_expect, observe
from document_deliverables.runs.reference.scenarios import e_rows
from document_deliverables.runs.reference.scenarios.schema import Scenario


@pytest.mark.parametrize("row", e_rows.ROWS, ids=lambda r: r.id)
def test_e_row(row: Scenario, tmp_path: Path) -> None:
    run_scenario(row, tmp_path / "state")
    assert check_expect(row, observe(row, tmp_path / "state")) == []


@pytest.mark.parametrize("row", [r for r in e_rows.ROWS if r.kill_matrix], ids=lambda r: r.id)
def test_e_row_kill_matrix(row: Scenario, tmp_path: Path) -> None:
    assert kill_matrix(row, tmp_path) == []
