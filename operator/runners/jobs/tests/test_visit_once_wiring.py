"""Where ``visit_once`` sits in the chronology job, and the form it runs in.

Each visit stated once, composed from its cited pages (docs/plans/chron-visit-once):
a paid stage between ``merge`` and ``group`` in the full lane only, reopened by a
redone merge; the update lane keeps merge's output as it is. Which form a unit
runs in (``visits: once | each_writeup``) is decided once and recorded beside the
admin-pages form. Every value is invented.
"""

from __future__ import annotations

import copy
import json
import sys
from pathlib import Path
from types import SimpleNamespace as NS

import pytest
import yaml

from jobs.medchron import config as config_mod, dag, form as FORM
from jobs.medchron.config import VISITS_EACH, VISITS_ONCE
from jobs.medchron.dag import Stage, _validate


# ---- the order -----------------------------------------------------------------------
def test_the_full_lane_runs_visit_once_between_merge_and_group() -> None:
    assert dag.validate_dag() == []
    o = dag.ORDER
    assert o.index("merge") + 1 == o.index("visit_once") == o.index("group") - 1
    row = dag.BY_NAME["visit_once"]
    assert row.paid and not row.external and row.scope == "unit"
    assert row.requires == ("merge",)
    assert dag.BY_NAME["merge"].invalidates == ("visit_once",)
    assert dag.BY_NAME["group"].requires == ("visit_once",)
    assert "visit_once" in dag.BY_NAME["filter"].requires
    assert {c: r[0] for c, r in row.exit_map.items()} == {2: dag.HELD, 3: dag.REFUSED, 4: dag.HELD}
    # 2 and 3 read as the stage's own; 4 is a redo's stop, its own code (``visit_once_redo.EXIT_REDO``).
    assert all(row.exit_map[c][1].startswith("visit_once") for c in (2, 3))
    assert row.exit_map[4][1].startswith("redo_no_collapse: visit_once:")


def test_the_check_fails_when_merge_reopens_a_stage_the_lane_does_not_run() -> None:
    """FALSIFIER: the update lane passes only because its merge reopens nothing;
    the full lane's merge in its place is caught."""
    seq = tuple(dag.stages(update=True))
    broken = tuple(dag.BY_NAME["merge"] if s.name == "merge" else s for s in seq)
    assert any("invalidates unknown stage 'visit_once'" in p for p in _validate(broken))
    assert _validate(seq) == []


def test_the_check_fails_when_group_comes_before_visit_once() -> None:
    seq = list(dag.STAGES)
    i, j = dag.ORDER.index("visit_once"), dag.ORDER.index("group")
    seq[i], seq[j] = seq[j], seq[i]
    assert any("group: requires 'visit_once' which comes later" in p for p in _validate(tuple(seq)))


def test_the_update_lane_does_not_run_visit_once() -> None:
    upd = dag.by_name(update=True)
    assert "visit_once" not in upd
    assert upd["merge"].invalidates == ()
    assert upd["merge"].runner is dag.BY_NAME["merge"].runner
    assert upd["merge"].exit_map == dag.BY_NAME["merge"].exit_map


def test_the_order_is_read_without_importing_the_stage() -> None:
    """The broker, the rehearsal and the goldens read the order; the stage
    module is imported only when the stage runs."""
    row = dag.BY_NAME["visit_once"]
    assert isinstance(row, Stage) and row.runner is dag._visit_once_run
    # The row's hooks live in ``dag_visit_once``, which imports the stage only inside each call.
    assert row.runner.__module__ == "jobs.medchron.dag_visit_once"
    assert "visit_once" not in vars(sys.modules[row.runner.__module__])


# ---- the form ------------------------------------------------------------------------
def _sr(tmp_path: Path, *, visits: str | None = None, redo_of: str | None = None) -> NS:
    return NS(
        slug_dir=tmp_path / "example-matter",
        unit=NS(unit="alpha"),
        cfg=NS(visits=visits or VISITS_EACH),
        job=NS(redo_of=redo_of),
    )


def _group_done(sr: NS) -> None:
    p = sr.slug_dir / "runs" / "alpha" / "state.json"
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps({"stages": {"group": {"status": "done"}}}), encoding="utf-8")


def test_a_recorded_visits_form_is_kept_after_the_setting_changes(tmp_path: Path) -> None:
    assert FORM.visits_form(_sr(tmp_path, visits=VISITS_ONCE)) == VISITS_ONCE
    assert FORM.visits_form(_sr(tmp_path, visits=VISITS_EACH)) == VISITS_ONCE
    assert FORM.visits_read(tmp_path / "example-matter", "alpha") == VISITS_ONCE


def test_a_redo_states_each_visit_once_whatever_the_setting(tmp_path: Path) -> None:
    sr = _sr(tmp_path, visits=VISITS_EACH, redo_of="01ARZ3NDEKTSV4RRFFQ69G5FAV")
    assert FORM.visits_form(sr) == VISITS_ONCE


def test_a_unit_whose_group_was_done_before_the_record_keeps_each_writeup(tmp_path: Path) -> None:
    sr = _sr(tmp_path, visits=VISITS_ONCE)
    _group_done(sr)
    assert FORM.visits_form(sr) == VISITS_EACH
    # FALSIFIER: the same unit with group not done takes the firm's setting.
    other = _sr(tmp_path / "b", visits=VISITS_ONCE)
    assert FORM.visits_form(other) == VISITS_ONCE


def test_otherwise_the_firms_setting_absent_meaning_each_writeup(tmp_path: Path) -> None:
    assert FORM.visits_form(_sr(tmp_path / "a", visits=VISITS_ONCE)) == VISITS_ONCE
    assert FORM.visits_form(_sr(tmp_path / "b")) == VISITS_EACH


def test_the_visits_form_is_recorded_beside_the_admin_pages_form(tmp_path: Path) -> None:
    sd = tmp_path / "example-matter"
    assert FORM.begin(sd, "alpha", NS(admin_pages="omit"), None) == "omit"
    FORM.visits_form(_sr(tmp_path, visits=VISITS_ONCE))
    rec = json.loads(FORM.path(sd, "alpha").read_text(encoding="utf-8"))
    assert rec["admin_pages"] == "omit" and rec["visits"] == VISITS_ONCE
    assert FORM.read(sd, "alpha") == "omit"


# ---- the firm setting ----------------------------------------------------------------
def _write(firm_config_path: Path, tmp_path: Path, visits: object) -> Path:
    data = copy.deepcopy(yaml.safe_load(firm_config_path.read_text(encoding="utf-8")))
    data.setdefault("chronology", {})
    if visits is None:
        data["chronology"].pop("visits", None)
    else:
        data["chronology"]["visits"] = visits
    p = tmp_path / "firm-visits.yaml"
    p.write_text(yaml.safe_dump(data), encoding="utf-8")
    return p


@pytest.mark.parametrize("value,want", [(None, VISITS_EACH), ("once", VISITS_ONCE), ("each_writeup", VISITS_EACH)])
def test_chronology_visits_loads(firm_config_path: Path, tmp_path: Path, value: object, want: str) -> None:
    assert config_mod.load(str(_write(firm_config_path, tmp_path, value))).visits == want


@pytest.mark.parametrize("value", ["twice", "ONCE", 1])
def test_chronology_visits_refuses_any_other_value(firm_config_path: Path, tmp_path: Path, value: object) -> None:
    with pytest.raises(config_mod.ConfigError, match="chronology.visits"):
        config_mod.load(str(_write(firm_config_path, tmp_path, value)))


# ---- the driver: a resume across the release, and a redone visit_once ----------------
def _delivered(job_dir: Path, firm: Path, pricing: Path, data_root: Path) -> Path:
    from jobs_testkit import seed_folders
    from test_decisions_driver import _driver

    seed_folders(data_root, ["MEDICAL"])
    assert _driver(job_dir, firm, pricing).run()[0].outcome == "delivered"
    return data_root / "example-matter" / "runs" / "alpha"


def _edit(path: Path, fn) -> None:
    rec = json.loads(path.read_text())
    fn(rec)
    path.write_text(json.dumps(rec))


def _before_release(rec: dict) -> None:
    """Stopped under the code before visit_once with every paid stage done: the
    state carries no visit_once row, and the resume reaches it first."""
    rec["stages"].pop("visit_once", None)
    rec["outcome"] = None


def test_a_job_resumed_across_the_release_at_its_cap_delivers_as_before(
    job_dir: Path, firm_config_path: Path, pricing_path: Path, data_root: Path, fake_pipeline: Path, monkeypatch
) -> None:
    """Review finding 12: no paid stage was left when it stopped; visit_once,
    in the `each_writeup` form, must not be one (no limit check, no page
    question, nothing reopened)."""
    from jobs.medchron import driver as driver_mod
    from jobs_testkit import write_ledger
    from test_decisions_driver import _driver

    d = _delivered(job_dir, firm_config_path, pricing_path, data_root)
    _edit(d / "state.json", _before_release)
    _edit(d / "form.json", lambda rec: rec.pop("visits", None))
    write_ledger(data_root, "alpha", [{"stage": "compose", "model": "claude-opus-5", "in": 40_000_000, "out": 0}])
    filter_runs = json.loads((d / "state.json").read_text())["stages"]["filter"].get("attempts")
    o = _driver(job_dir, firm_config_path, pricing_path).run()[0]
    assert o.outcome == "delivered", (o.stage, o.reason)
    st = json.loads((d / "state.json").read_text())["stages"]
    assert st["visit_once"]["status"] == "done"
    assert st["group"]["status"] == st["filter"]["status"] == "done"
    assert st["filter"].get("attempts") == filter_runs, "an unpaid visit_once reopens nothing"
    assert (d / "merged.md").read_bytes() == (d / "merged_union.md").read_bytes()
    # FALSIFIER: the same resume with visit_once checked as paid holds at the cap
    _edit(d / "state.json", _before_release)
    monkeypatch.setattr(driver_mod.Driver, "_unpaid", lambda *a: False)
    o = _driver(job_dir, firm_config_path, pricing_path).run()[0]
    assert o.outcome == "held" and o.stage == "visit_once"


def test_a_redone_visit_once_reopens_group_and_filter(
    job_dir: Path, firm_config_path: Path, pricing_path: Path, data_root: Path, fake_pipeline: Path
) -> None:
    """Review finding 10: the driver reopens one level, so visit_once itself
    names the stages that read merged.md."""
    from test_decisions_driver import _driver

    d = _delivered(job_dir, firm_config_path, pricing_path, data_root)
    _edit(d / "form.json", lambda rec: rec.update(visits=VISITS_ONCE))
    ran: list[str] = []
    drv = _driver(job_dir, firm_config_path, pricing_path, redo=("visit_once",))
    real = {n: dag.BY_NAME[n].runner for n in ("group", "filter")}
    drv._runner_override = {"visit_once": lambda sr: ran.append("visit_once") or 0}
    for n, fn in real.items():
        drv._runner_override[n] = lambda sr, n=n, fn=fn: ran.append(n) or fn(sr)
    assert drv.run()[0].outcome == "delivered"
    assert ran == ["visit_once", "group", "filter"]
