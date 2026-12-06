"""The lead rows of the scenario table, driven end to end through the real runner and stand-ins,
each also run with a kill at every crash point it reaches (D24).

A row that needs a later builder's function is still run, never skipped: the
test requires the driver to have failed with exactly that function's
NotImplementedError, raised from that function, and only then reports the row
as xfail. Any other failure fails the test; so does the row passing, so the
entry here must be removed the day the function lands.
"""

from __future__ import annotations

import re
from dataclasses import replace
from pathlib import Path

import pytest

from workrunner.reference.harness import DriverFailed, run_scenario
from workrunner.reference.matrix import kill_matrix
from workrunner.reference.observe import check_expect, check_kill, observe
from workrunner.reference.scenarios import lead_rows
from workrunner.reference.scenarios.schema import Scenario

# row id -> (module under core/, function, builder) it waits on.
WAITS_ON: dict[str, tuple[str, str, str]] = {
    "lead_posting_refused": ("waits", "open_approval", "B"),
    "lead_cost_limit_yes": ("spend", "on_limit", "A"),
    "lead_cost_limit_no": ("spend", "on_limit", "A"),
}


def waiting_problems(stderr: str, module: str, function: str, builder: str) -> list[str]:
    """Why this failure is NOT the named builder's unwritten function; empty when it is."""
    lines = [line for line in stderr.splitlines() if line.strip()]
    last = lines[-1] if lines else ""
    frames = [line.strip() for line in lines if line.strip().startswith('File "')]
    out: list[str] = []
    if not last.startswith(f"NotImplementedError: builder {builder}: {module}.{function}"):
        out.append(f"the failure is {last!r}")
    if not frames or not re.search(rf'/core/{module}\.py", line \d+, in {function}$', frames[-1]):
        out.append(f"the innermost frame is {frames[-1:]!r}, not core/{module}.py {function}")
    return out


def _expect_waiting(row: Scenario, exc: DriverFailed) -> None:
    module, function, builder = WAITS_ON[row.id]
    problems = waiting_problems(exc.stderr, module, function, builder)
    assert problems == [], problems
    pytest.xfail(f"waits on builder {builder}: core/{module}.py {function}")


@pytest.mark.parametrize("row", lead_rows.ROWS, ids=lambda r: r.id)
def test_lead_row(row: Scenario, tmp_path: Path) -> None:
    try:
        run_scenario(row, tmp_path / "state")
    except DriverFailed as exc:
        if row.id not in WAITS_ON:
            raise
        _expect_waiting(row, exc)
    assert row.id not in WAITS_ON, f"{row.id} now runs: take it out of WAITS_ON"
    assert check_expect(row, observe(row, tmp_path / "state")) == []


@pytest.mark.parametrize("row", [r for r in lead_rows.ROWS if r.kill_matrix], ids=lambda r: r.id)
def test_lead_row_kill_matrix(row: Scenario, tmp_path: Path) -> None:
    try:
        problems = kill_matrix(row, tmp_path)
    except DriverFailed as exc:
        if row.id not in WAITS_ON:
            raise
        _expect_waiting(row, exc)
    assert row.id not in WAITS_ON, f"{row.id} now runs: take it out of WAITS_ON"
    assert problems == []


def test_every_lead_row_is_run_or_marked() -> None:
    """No lead row silently drops out of the suite."""
    ids = {r.id for r in lead_rows.ROWS}
    assert set(WAITS_ON) <= ids
    assert len(ids) == len(lead_rows.ROWS)


_UNWRITTEN = """Traceback (most recent call last):
  File "/x/workrunner/core/runner.py", line 9, in _dispatch
    return spend.on_limit(rt, run)
  File "/x/workrunner/core/spend.py", line 160, in on_limit
    raise NotImplementedError("builder A: spend.on_limit (the cost limit)")
NotImplementedError: builder A: spend.on_limit (the cost limit)
"""


def test_waiting_is_recognised_only_from_the_named_function() -> None:
    """Review finding 9. Falsifiers: any other error, or the same message raised elsewhere, is not waiting."""
    assert waiting_problems(_UNWRITTEN, "spend", "on_limit", "A") == []
    assert waiting_problems(
        _UNWRITTEN.replace("NotImplementedError: builder A", "KeyError: 'x"), "spend", "on_limit", "A"
    )
    moved = _UNWRITTEN.replace('core/spend.py", line 160, in on_limit', 'core/steps.py", line 3, in on_done')
    assert waiting_problems(moved, "spend", "on_limit", "A")
    assert waiting_problems("", "spend", "on_limit", "A")


def test_check_expect_names_a_wrong_ending(tmp_path: Path) -> None:
    """Falsifier for the harness itself: the same run checked against a different ending is refused,
    a response counted twice fails the kill check, and so does a response never sent (finding 10c)."""
    row = lead_rows.ROWS[0]
    run_scenario(row, tmp_path / "state")
    obs = observe(row, tmp_path / "state")
    assert check_kill(row, obs, kills=1) == []
    wrong = replace(row, expect=replace(row.expect, events=row.expect.events[:-1] + ("could_not",)))
    assert any(p.startswith("events") for p in check_expect(wrong, obs))
    twice = replace(obs, response_counts={k: 2 for k in obs.response_counts})
    assert any("more than once" in p for p in check_kill(row, twice, kills=1))
    lost = replace(obs, responses=obs.responses[:-1])
    assert any("exactly once" in p for p in check_kill(row, lost, kills=1))
