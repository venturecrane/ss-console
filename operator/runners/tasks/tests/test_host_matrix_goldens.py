"""The task host matrix (``host_matrix_kit.py``): every kind host x every
ending its code reaches, compared with ``goldens/host_matrix/``.

A change to how any kind host claims, runs, records, wakes or waits must
leave every cell equal to its golden, except the dotted paths
``goldens/host_matrix/allowed-changes.json`` names for that cell (a reviewed
change, made in the PR that changes the behaviour; an entry the merge-base
already carried excuses nothing, ``golden_diff.reviewed``). A cell the code cannot
reach is declared in ``host_matrix_kit.NOT_APPLICABLE`` with its reason; any
other missing cell fails.

``TASKS_WRITE_HOST_GOLDENS=1`` rewrites the goldens (read the diff).
``TASKS_GOLDENS_OUT=<dir>`` writes them to ``<dir>`` instead of comparing: the
integrity job (``operator/bin/goldens/golden-integrity.py``) runs this file
against the merge-base tree that way. Each cell also checks its LIVE broker
traffic against its row in ``goldens/wire.json`` (``wire_kit.py``), and writes
that row under the same switches.
"""

from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any

import pytest
from host_matrix_cells import CELLS, run_cell
from host_matrix_kit import ENDINGS, GOLDENS, WORK_KINDS, NOT_APPLICABLE, diffs, reviewed, unexplained
from wire_kit import check_cell


def _file(cell: str) -> str:
    return cell.replace("/", "__") + ".json"


def test_every_cell_is_captured_or_declared_not_applicable():
    """MUTATION: drop a cell from the matrix without a reason and this fails."""
    every = {f"{work_kind}/{ending}" for work_kind in WORK_KINDS for ending in ENDINGS}
    assert set(CELLS) | set(NOT_APPLICABLE) == every
    assert not set(CELLS) & set(NOT_APPLICABLE)
    assert all(len(why) > 20 for why in NOT_APPLICABLE.values())
    on_disk = {p.name for p in GOLDENS.glob("*__*.json")}
    assert on_disk == {_file(c) for c in CELLS}


@pytest.mark.parametrize("cell", [c for c in CELLS if c.endswith("/queued_behind_same_lane")])
def test_a_task_queued_behind_its_own_work_kind_runs_after_it_and_gets_one_wake(
    tmp_path, monkeypatch, real_work_kind_gate, cell
):
    """Both tasks of the kind of work end, the second claimed only after the first, and
    no task's wake is posted twice."""
    steps = json.loads(json.dumps(run_cell(tmp_path, monkeypatch, cell), sort_keys=True))
    first = next(s for s in steps if s["step"] == "first")
    assert len(first["children"]) == 1
    ended = steps[-1]["daemon"]
    assert len(ended) == 2 and all(v.get("state") not in ("queued", "running", "submitted") for v in ended.values())
    posted = [json.dumps(p["body"], sort_keys=True) for s in steps for p in s["wake_posts"]]
    assert len(posted) == len(set(posted)) <= 2


@pytest.mark.parametrize("cell", CELLS)
def test_a_cell_matches_its_golden(tmp_path, monkeypatch, real_work_kind_gate, cell):
    """MUTATION: change what a kind host records, wakes, writes or launches for any ending and its cell fails."""
    got = json.loads(json.dumps(run_cell(tmp_path, monkeypatch, cell), sort_keys=True))
    wire_changed = check_cell(cell, got)
    out = os.environ.get("TASKS_GOLDENS_OUT")
    if out or os.environ.get("TASKS_WRITE_HOST_GOLDENS"):
        dest = Path(out) / "host_matrix" if out else GOLDENS
        dest.mkdir(parents=True, exist_ok=True)
        (dest / _file(cell)).write_text(json.dumps(got, indent=1, sort_keys=True) + "\n", encoding="utf-8")
        if out:
            return
    want: Any = json.loads((GOLDENS / _file(cell)).read_text(encoding="utf-8"))
    # Only this change's own entries: one the merge-base carried excuses nothing.
    allowed = reviewed(GOLDENS).get(_file(cell)[: -len(".json")], [])
    assert unexplained(diffs(want, got), allowed) == []
    assert wire_changed == [], f"the cell's live wire differs from wire.json's by_cell row for {wire_changed}"
