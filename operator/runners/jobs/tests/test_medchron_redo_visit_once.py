"""The redo (#4315) and ``visit_once`` together (docs/plans/chron-visit-once/plan.md,
"Redo (#4315)"): what is never seeded, the side copy the stage reads, and the
projection that refuses a redo over its cap before anything is staged. Every
name, date, page and dollar here is invented."""

from __future__ import annotations

import json
from pathlib import Path
from types import SimpleNamespace as NS
from typing import Any

import pytest

from jobs.medchron import config as config_mod, dag, form as FORM, redo_form, redo_plan, redo_seed
from jobs.medchron.state import RunState, state_path
from jobs.stages import visit_once as vo
from test_compose_stages import firm_headings  # noqa: F401 - firm_headings is a pytest fixture, used by name
from test_medchron_redo import OLD, TOKEN, _delivered_work
from test_medchron_redo_guards import _main_with
from test_visit_once_stage import Calls, Pricing, V

#: What visit_once wrote in the delivered job: none of it may reach the redo.
VISIT_ONCE_WORK = ("runs/alpha/merged_union.md", "runs/alpha/visit_once.json", "runs/alpha/visit_once/ab12.json")


def _work_with_visit_once(tmp_path: Path) -> Path:
    src = _delivered_work(tmp_path)
    for rel in VISIT_ONCE_WORK:
        (src / rel).parent.mkdir(parents=True, exist_ok=True)
        (src / rel).write_text('{"invented": true}')
    form = {"admin_pages": "omit", "visits": "each_writeup", "visits_why": "the firm's setting"}
    (src / "runs" / "alpha" / "form.json").write_text(json.dumps(form))
    return src


def _seed(tmp_path: Path, src: Path) -> Path:
    staged = redo_seed.staging(tmp_path / "run", TOKEN)
    redo_seed.stage(src, staged, ["alpha"])
    slug = tmp_path / "new" / "data" / "example"
    assert redo_seed.seed(staged, slug, ["alpha"], [s.name for s in dag.stages_from(redo_seed.FROM_STAGE)])
    return slug


def test_visit_once_work_is_never_seeded_and_the_redo_decides_its_own_visits_form(tmp_path: Path) -> None:
    slug = _seed(tmp_path, _work_with_visit_once(tmp_path))
    for rel in VISIT_ONCE_WORK:
        assert not (slug / rel).exists(), rel
    # The admin-pages form is the delivered job's; the visits form is not.
    rec = json.loads((slug / "runs" / "alpha" / "form.json").read_text())
    assert rec == {"admin_pages": "omit"}
    sr = NS(slug_dir=slug, unit=NS(unit="alpha"), cfg=NS(visits="each_writeup"), job=NS(redo_of=OLD))
    assert FORM.visits_form(sr) == "once"


def test_never_seeded_holds_even_if_the_allow_list_grew(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(redo_seed, "SEED_ALLOW", (*redo_seed.SEED_ALLOW, "runs/*/*.md", "runs/*/*.json", "runs/*/*"))
    for rel in ("runs/alpha/merged_union.md", "runs/alpha/visit_once.json", "runs/alpha/visit_once"):
        assert not redo_seed.allowed(Path(rel)), rel
    assert redo_seed.allowed(Path("runs/alpha/clusters.md"))


def test_the_redo_reopens_visit_once_and_every_stage_after_the_merge(tmp_path: Path) -> None:
    slug = _seed(tmp_path, _work_with_visit_once(tmp_path))
    order = dag.ORDER
    reopened = order[order.index("merge") :]
    assert "visit_once" in reopened and reopened.index("visit_once") == 1
    st = RunState.load_or_new(state_path(slug.parent, "example", "alpha"), slug="example", unit="alpha")
    assert [n for n in reopened if st.is_done(n)] == []  # every one was done in the delivered job
    assert st.is_done("assemble")


def test_a_seeded_redo_reads_the_side_copy_visit_once_looks_for(tmp_path: Path) -> None:
    slug = _seed(tmp_path, _work_with_visit_once(tmp_path))
    assert vo.PRIOR_DIR == redo_seed.PRIOR
    sr = NS(slug_dir=slug, unit=NS(unit="alpha"), job=NS(redo_of=OLD))
    got = vo.prior_dir(sr)  # type: ignore[arg-type]
    assert got is not None and got == slug.parent / redo_seed.PRIOR
    assert (got / "runs" / "alpha" / "usage-ledger.jsonl").is_file()  # the reserve's source
    sr.job.redo_of = None
    assert vo.prior_dir(sr) is None  # type: ignore[arg-type]


# -- the projection before a redo starts ----------------------------------------------


VISITS = [V(day=5), V(day=12, ex=2)]  # 10 pages cited each: 0.66 USD each at the stage's rate
LEDGER = [{"stage": "merge", "usd": 2.0}, {"stage": "audit", "usd": 5.0}, {"stage": "compose", "usd": 30.0}]


def _saved(tmp_path: Path, applied: int = 0) -> Path:
    saved = tmp_path / "old" / "data" / "example"
    run = saved / "runs" / "alpha"
    run.mkdir(parents=True)
    (run / "merged.md").write_text("\n\n".join(v.entry().rstrip() for v in VISITS))
    (run / "clusters.md").write_text(
        "".join(f"##### CLUSTER 2026-01-{v.day:02d} | exampleclinic (3 fragments)\nfragment\n\n" for v in VISITS)
    )
    (run / "usage-ledger.jsonl").write_text("".join(json.dumps(r) + "\n" for r in LEDGER))
    (run / "entry_read.json").write_text(json.dumps({"applied": applied}))
    return saved


@pytest.fixture
def priced(monkeypatch: pytest.MonkeyPatch, firm_headings: Path) -> Any:
    monkeypatch.setattr(vo, "money", lambda sr: (sr.job.cap_usd, 0.0, Pricing()))
    monkeypatch.setattr(vo, "_calls", lambda: Calls(VISITS))
    return config_mod.load(str(firm_headings))


@pytest.mark.parametrize(
    ("cap", "selected", "refused"),
    [
        (10.0, 2, None),  # merge 2.00 + two visits 1.32 + every later stage 5.00 = 8.32
        (8.0, 1, "only 1 of 2 eligible visit(s) fit the limit"),  # a redo must compose every visit
        (7.5, 0, "only 0 of 2 eligible visit(s) fit the limit"),  # nothing composed fits
    ],
)
def test_the_projection_is_visit_onces_own_plan_beside_the_job(
    tmp_path: Path, priced: Any, cap: float, selected: int, refused: str | None
) -> None:
    got = redo_plan.project(_saved(tmp_path), ["alpha"], priced, cap, OLD, 0)
    row = got["units"]["alpha"]
    assert row["merge_usd"] == 2.0 and row["after_usd"] == 5.0  # compose and billing were reused, not reserved
    assert row["visit_once"]["selected"] == selected and row["visit_once"]["eligible"] == 2
    assert row["visit_once"]["not_selected"] == 2 - selected
    if refused is None:
        assert got["total_usd"] == 8.32 and got["refused"] is None
        redo_plan.check(got)
    else:
        assert refused in str(got["refused"])
        with pytest.raises(redo_form.Refused, match="would hold at visit_once"):
            redo_plan.check(got)


def test_the_projection_is_held_to_the_month_left_by_the_brokers_allowance(
    tmp_path: Path, priced: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    """2026-12-03: the projection read no month spend, so a redo the month's
    budget could not pay passed. The limit is ``visit_once.money``'s own: the
    least of the cap and what the month leaves (here a 100.00 USD month)."""
    month = lambda sr: (min(sr.job.cap_usd, 100.0 - sr.job.month_cents_used / 100.0), 0.0, Pricing())  # noqa: E731 - a one-line stand-in for visit_once.money
    monkeypatch.setattr(vo, "money", month)
    ok = redo_plan.project(_saved(tmp_path / "a"), ["alpha"], priced, 50.0, OLD, 9000)
    assert ok["refused"] is None and ok["limit_usd"] == 10.0 and ok["total_usd"] == 8.32
    over = redo_plan.project(_saved(tmp_path / "b"), ["alpha"], priced, 50.0, OLD, 9300)
    assert over["limit_usd"] is None and "fit the limit" in str(over["refused"])  # 7.00 left: no visit fits
    # The month's own spend alone over what is left: refused even with every visit fitting.
    monkeypatch.setattr(vo, "money", lambda sr: (100.0 - sr.job.month_cents_used / 100.0, 0.0, Pricing()))
    monkeypatch.setattr(vo, "make_plan", _all_fit(vo.make_plan))
    late = redo_plan.project(_saved(tmp_path / "c"), ["alpha"], priced, 50.0, OLD, 9300)
    assert late["limit_usd"] == 7.0 and "over the limit of 7.00 USD" in str(late["refused"])


def _all_fit(make_plan: Any) -> Any:
    """``make_plan`` with every eligible visit selected, whatever the budget."""

    def plan(sr: Any, union: str, calls: Any, start_spent: float | None = None) -> Any:
        p = make_plan(sr, union, calls, start_spent=start_spent)
        p.selected, p.not_selected = list(p.eligible), []
        return p

    return plan


def test_a_projection_with_no_visit_is_refused(tmp_path: Path, priced: Any) -> None:
    saved = _saved(tmp_path)
    (saved / "runs" / "alpha" / "merged.md").write_text("No visit here.\n")
    got = redo_plan.project(saved, ["alpha"], priced, 50.0, OLD, 0)
    assert "no visit to write once" in str(got["refused"])


def test_the_projection_refuses_a_redo_visit_once_would_not_start(tmp_path: Path, priced: Any) -> None:
    got = redo_plan.project(_saved(tmp_path, applied=900), ["alpha"], priced, 50.0, OLD, 0)
    assert "visit_once would not start" in str(got["refused"]) and "applied edits" in str(got["refused"])


def test_the_projection_writes_nothing_in_the_saved_work(tmp_path: Path, priced: Any) -> None:
    saved = _saved(tmp_path)
    before = sorted(p.relative_to(saved).as_posix() for p in saved.rglob("*"))
    redo_plan.project(saved, ["alpha"], priced, 10.0, OLD, 0)
    assert sorted(p.relative_to(saved).as_posix() for p in saved.rglob("*")) == before


def test_a_redo_over_its_cap_is_refused_before_anything_is_staged(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    asked: list[Any] = []
    staged = _main_with(tmp_path, monkeypatch, lambda _d, r: asked.append(r) or {"accepted": True, "job_id": "J2"})
    monkeypatch.setattr(redo_plan, "project", lambda *a, **k: {"refused": "the projected total 130.00 USD is over"})
    assert redo_form.main([OLD, "--by", "Sam", "--source", "x", "--cap", "120"]) == 2
    assert asked == [] and not staged.exists()


def test_the_dry_run_prints_visit_onces_plan_and_refuses_over_the_cap(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    _main_with(tmp_path, monkeypatch, lambda _d, _r: pytest.fail("a dry run submits nothing"))
    monkeypatch.setattr(redo_form, "estimate", lambda *a, **k: {})
    monkeypatch.setattr(redo_form, "old_envelope", lambda *a, **k: {})
    plan = {"units": {"alpha": {"visit_once": {"selected": 4, "projected_compose_usd": 9.24}}}, "total_usd": 61.0}
    monkeypatch.setattr(redo_plan, "project", lambda *a, **k: {**plan, "refused": None})
    assert redo_form.main([OLD, "--by", "Sam", "--source", "x", "--cap", "120", "--dry-run"]) == 0
    printed = json.loads(capsys.readouterr().out)
    assert printed["projection"]["units"]["alpha"]["visit_once"]["projected_compose_usd"] == 9.24
    monkeypatch.setattr(redo_plan, "project", lambda *a, **k: {**plan, "refused": "over the cap"})
    assert redo_form.main([OLD, "--by", "Sam", "--source", "x", "--cap", "50", "--dry-run"]) == 2
