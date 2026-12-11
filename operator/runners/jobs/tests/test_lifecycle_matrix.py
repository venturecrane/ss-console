"""The chronology lifecycle matrix (``lifecycle_matrix.py``): every state x
every event, and every declared exit class, graded on where the job ends.

Each cell must pass assertions (a)-(e) (``lifecycle_matrix.problems``) and
equal its row in ``goldens/lifecycle/medchron.json``. A stage or exit code
with no cell fails the completeness test. One command rewrites the golden
(read the diff):

    python runners/jobs/tests/lifecycle_matrix.py --write    (from operator/, in the runner venv)

The other builders' new stages and exit codes become cells by that command too.
"""

from __future__ import annotations

import json
import os
from dataclasses import replace
from typing import Any

import pytest
from lifecycle_matrix import FIXED_EVENTS, GOLDEN, NOT_APPLICABLE, cells, exit_classes, problems, run_cell, states

RUN = [c for c in cells() if c not in NOT_APPLICABLE]
WRITE = bool(os.environ.get("JOBS_WRITE_LIFECYCLE_GOLDENS"))


def _golden() -> dict[str, Any]:
    return json.loads(GOLDEN.read_text(encoding="utf-8"))


def test_every_stage_exit_and_state_has_a_cell():
    """MUTATION: a stage that declares an exit code with no cell fails here."""
    from jobs.medchron import dag

    want = set()
    for flavor, update in (("run", False), ("update", True)):
        for s in dag.stages(update=update):
            for code in s.exit_map:
                want.add(f"running/exit.{flavor}.{s.name}.{code}")
    have = set(cells())
    assert want <= have, sorted(want - have)
    assert {c.split("/")[0] for c in have} == set(states())
    assert set(NOT_APPLICABLE) <= have
    assert all(len(why) > 40 and "(" in why for why in NOT_APPLICABLE.values())
    if not WRITE:
        assert set(_golden()["cells"]) == set(RUN), sorted(set(RUN) ^ set(_golden()["cells"]))


def test_a_new_exit_with_no_row_fails_the_completeness_check():
    """The completeness check can fail: a copied stage list with one fake exit
    yields cells the golden does not hold."""
    from jobs.medchron import dag

    def stages(update: bool = False) -> tuple[Any, ...]:
        seq = list(dag.stages(update=update))
        seq[0] = replace(seq[0], exit_map={**seq[0].exit_map, 99: ("held", "a fake exit")})
        return tuple(seq)

    extra = set(cells(stages)) - set(cells())
    assert extra == {
        f"running/exit.run.{dag.stages()[0].name}.99",
        f"running/exit.update.{dag.stages(update=True)[0].name}.99",
    }
    assert not extra & set(_golden()["cells"])


def test_the_cells_are_states_by_events_plus_the_exit_classes():
    assert len(FIXED_EVENTS) == len(set(FIXED_EVENTS))
    assert len(cells()) == len(states()) * len(FIXED_EVENTS) + len(exit_classes())


@pytest.mark.parametrize("cell", RUN)
def test_a_cell_ends_owned_with_a_way_out_one_message_one_set_and_a_run_record(
    tmp_path, monkeypatch, real_lane_gate, cell
):
    """(a)-(e) for every cell, and the cell equals its golden row."""
    got = json.loads(json.dumps(run_cell(tmp_path, monkeypatch, cell), sort_keys=True))
    if WRITE:
        parts = GOLDEN.parent / "parts"
        parts.mkdir(parents=True, exist_ok=True)
        (parts / (cell.replace("/", "__") + ".json")).write_text(json.dumps(got, sort_keys=True), encoding="utf-8")
    assert problems(cell, got) == []
    if not WRITE:
        assert got == _golden()["cells"][cell]


def test_write_the_golden():
    """Under JOBS_WRITE_LIFECYCLE_GOLDENS, after every cell above (the command
    runs serially, in file order): the cells, combined into the one golden."""
    if not WRITE:
        return
    parts = GOLDEN.parent / "parts"
    got = {p.stem.replace("__", "/"): json.loads(p.read_text(encoding="utf-8")) for p in sorted(parts.glob("*.json"))}
    assert set(got) == set(RUN), sorted(set(RUN) ^ set(got))
    doc = {"count": len(RUN), "not_applicable": NOT_APPLICABLE, "cells": got}
    GOLDEN.write_text(json.dumps(doc, indent=1, sort_keys=True) + "\n", encoding="utf-8")
    for p in parts.glob("*.json"):
        p.unlink()
    parts.rmdir()


# ---- the drafting lane's rows (``lifecycle_matrix.DRAFTING_ROWS``) ---------------------------------


@pytest.mark.parametrize("row", __import__("lifecycle_matrix").DRAFTING_ROWS, ids=lambda r: r[0])
def test_a_drafting_row_agrees_with_the_lanes_tables_and_names_a_test_that_exists(row):
    """Each new drafting ending is one row the lane's tables agree with: the code
    is a reason code, its ending has the row's owner, end and (empty) firm line,
    and work health files it in the row's class; and the test the row names exists.
    FALSIFIER: the ``rule_uncoded`` row fails until the builder adds the code."""
    import inspect
    import importlib
    from pathlib import Path

    from bin.lib import work_health_drafting as triage
    from jobs.drafting import endings, outcome

    _name, code, owner, ends, told, cls, where = row
    mod_file, _, fn = where.partition("::")
    assert (Path(__file__).parent / mod_file).is_file(), where
    assert callable(getattr(importlib.import_module(mod_file[:-3]), fn, None)), where
    if not code:
        assert ends == ("delivered",) and not cls
        return
    assert code in outcome.REASON_CODES, code
    e = endings.ending(code)
    assert (e.owner, e.ends, endings.FIRM_MESSAGES[e.message]) == (owner, ends, told), (code, e)
    assert triage.TRIAGE.get(code) == cls, (code, triage.TRIAGE.get(code))
    assert inspect.isfunction(getattr(importlib.import_module(mod_file[:-3]), fn))


# ---- the chronology's visit-first endings (``lifecycle_matrix.VISIT_FIRST_ROWS``) -----------------


@pytest.mark.parametrize("row", __import__("lifecycle_matrix").VISIT_FIRST_ROWS, ids=lambda r: r[0])
def test_a_visit_first_ending_is_declared_by_the_dag_and_so_becomes_a_cell(row):
    """Each ending of the visit-first chronology (plan chron-visit-first, "7. Endings")
    is an exit the full run's dag declares, with the row's outcome and a reason
    naming its stage; declared, ``cells()`` grades it on (a)-(e) like every other.
    FALSIFIER: every row fails until the builder adds ``visit_cut``, ``visit_check``
    and the ``map`` hold to ``dag.stages()``."""
    _name, stage, code, outcome, words, plan = row
    got = {(s, c): (o, r) for f, s, c, o, r in exit_classes() if f == "run"}
    assert (stage, code) in got, f"dag declares no {stage} exit {code} ({plan})"
    o, reason = got[(stage, code)]
    assert o == outcome, (stage, code, o)
    assert words in reason, (stage, code, reason)
    assert f"running/exit.run.{stage}.{code}" in cells()


def test_the_visit_first_stages_sit_where_the_plan_puts_them_and_the_update_lane_runs_neither():
    """visit_cut before map; visit_check between merge and group; the update
    lane (Example 8: an update runs exactly as today) runs neither."""
    from jobs.medchron import dag

    names = [s.name for s in dag.stages()]
    assert names.index("visit_cut") < names.index("map")
    assert names.index("merge") < names.index("visit_check") < names.index("group")
    upd = [s.name for s in dag.stages(update=True)]
    assert "visit_cut" not in upd and "visit_check" not in upd


# ---- a redo held before it files (``lifecycle_matrix.REDO_HOLD_ROWS``) ---------------------------


@pytest.mark.parametrize("row", __import__("lifecycle_matrix").REDO_HOLD_ROWS, ids=lambda r: r[0])
def test_a_redo_hold_row_agrees_with_the_dag_the_hold_classes_and_names_a_test_that_exists(row):
    """Each ending of a redo held before filing: an upload exit the dag declares
    (a cell of the golden) with the row's code, paged under the row's code and
    released by ``redo_release``; or the release tool's own ending, run by the
    named test."""
    import importlib
    from pathlib import Path

    from jobs.proof import holds

    _name, code, token, page, firm, where = row
    mod_file, _, fn = where.partition("::")
    assert (Path(__file__).parent / mod_file).is_file(), where
    assert callable(getattr(importlib.import_module(mod_file[:-3]), fn, None)), where
    if code is None:
        return
    got = {(s, c): (o, r) for f, s, c, o, r in exit_classes() if f == "run"}
    outcome, reason = got[("upload", code)]
    assert outcome == "held" and reason.startswith(f"{token}: ") and firm == 0
    assert holds.classify("medchron", reason) == (holds.SMD_FINISHING, page)
    assert f"running/exit.run.upload.{code}" in cells()
