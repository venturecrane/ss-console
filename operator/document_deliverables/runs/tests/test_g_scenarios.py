"""The second-agent rows, driven end to end through the real runner and stand-ins, each with a kill at every
crash point it reaches where the row asks (D24), and what each consult was shown."""

from __future__ import annotations

import json
import sqlite3
from pathlib import Path

import pytest

from document_deliverables.runs.reference import actions_g
from document_deliverables.runs.reference.harness import run_scenario
from document_deliverables.runs.reference.matrix import kill_matrix
from document_deliverables.runs.reference.observe import check_expect, observe
from document_deliverables.runs.reference.scenarios import by_id, g_rows
from document_deliverables.runs.reference.scenarios.schema import Scenario


@pytest.mark.parametrize("row", g_rows.ROWS, ids=lambda r: r.id)
def test_g_row(row: Scenario, tmp_path: Path) -> None:
    run_scenario(row, tmp_path / "state")
    assert check_expect(row, observe(row, tmp_path / "state")) == []


@pytest.mark.parametrize("row", [r for r in g_rows.ROWS if r.kill_matrix], ids=lambda r: r.id)
def test_g_row_kill_matrix(row: Scenario, tmp_path: Path) -> None:
    assert kill_matrix(row, tmp_path) == []


def test_the_consult_is_shown_the_failed_run_and_keeps_only_its_answer(tmp_path: Path) -> None:
    row = by_id("g_second_rerun_finishes")
    run_scenario(row, tmp_path / "state")
    sdb = sqlite3.connect(tmp_path / "state" / "standins.db")
    db = sqlite3.connect(tmp_path / "state" / "state.db")
    try:
        ((key, files, obstacle),) = actions_g.consults_seen(sdb, 1)
        reply = json.loads(db.execute("SELECT reply_json FROM calls WHERE call_key = 'second-1'").fetchone()[0])
    finally:
        sdb.close()
        db.close()
    assert key == "second-1"
    assert "obstacle.json" in files
    assert any(f.startswith("briefs/draft-") for f in files)
    assert any(f.startswith("out/draft-") and f.endswith(actions_g.PARTIAL) for f in files)
    assert (obstacle["stop"], obstacle["tried"], obstacle["round"]) == ("work_failed", "bad_exit", 1)
    # Only second.json was read; the stray file the consult left was never kept.
    assert reply["content"]["answer"]["decision"] == "rerun"
    assert "files" not in reply["content"]
    assert not (tmp_path / "state" / "work").exists() or not any((tmp_path / "state" / "work").rglob("stray.txt"))
