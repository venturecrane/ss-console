"""The kill matrix: run a row once recording every crash point it reaches, then once per
(point, task, ordinal) with a kill there and restarts until it ends, checking each run against D24.

Which points are killed, and why every one of them is reached on every run:

- Every point of the row's primary task. A crash point counts per task, and one
  task's own sequence of points does not depend on how it interleaves with another.
- A companion's points only up to the primary's first claim: its submit comes
  before the primary's and the claim takes tasks in id order, so those are reached
  in a fixed order. A companion's later points are not: whether it commits a step
  before the primary ends is the row's own timing (that is what
  ``state_at_primary_end`` reads), so a kill aimed there might never fire. Every
  kill still kills the companion with the process, so its recovery is exercised
  in each run.

A kill run that never reaches its target is a failure, not a skip.
"""

from __future__ import annotations

import json
from pathlib import Path

from document_deliverables.runs.core import crashpoint
from document_deliverables.runs.reference.harness import run_scenario
from document_deliverables.runs.reference.observe import check_kill, observe
from document_deliverables.runs.reference.scenarios.schema import Scenario

Point = tuple[str, int, int]


def reached_points(row: Scenario, base: Path) -> tuple[list[Point], int]:
    """Every (point, task, ordinal) one clean run reaches, in order, and the primary task's id."""
    log = base / "points.log"
    run_scenario(row, base / "record", fault_env={crashpoint.ENV: "record", crashpoint.LOG_ENV: str(log)})
    primary = int(json.loads((base / "record" / "progress.json").read_text())["primary"])
    seen = [crashpoint.parse(line) for line in log.read_text().splitlines()] if log.exists() else []
    return seen, primary


def targets(row: Scenario, seen: list[Point], primary: int) -> list[Point]:
    """The points to kill at (see the module docstring), without the row's kill_skip."""
    first_claim = next((i for i, p in enumerate(seen) if p[:2] == ("after_claim", primary)), len(seen))
    chosen = [p for i, p in enumerate(seen) if p[1] == primary or i < first_claim]
    return [p for p in chosen if p[0] not in row.kill_skip]


def kill_matrix(row: Scenario, base: Path) -> list[str]:
    """Problems across the whole matrix; empty when every kill ends as D24 says."""
    seen, primary = reached_points(row, base)
    points = targets(row, seen, primary)
    if not points:
        return [f"{row.id}: the record run reached no crash point"]
    problems: list[str] = []
    for point, task, ordinal in points:
        name = f"{point}:{task}:{ordinal}"
        state_dir = base / name.replace(":", "-")
        result = run_scenario(row, state_dir, fault_env={crashpoint.ENV: name})
        if result.kills != 1:
            problems.append(f"{name}: the kill was not reached, the run exited {result.codes}")
            continue
        problems += [f"{name}: {p}" for p in check_kill(row, observe(row, state_dir), result.kills)]
    return problems
