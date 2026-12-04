from __future__ import annotations

import json
from pathlib import Path

import pytest

from jobs import budget as budget_mod
from jobs.medchron import dag
from jobs.medchron.state import RunState, state_path
from jobs_testkit import PRICING, write_ledger


# ---- state -------------------------------------------------------------------
def test_state_round_trips_and_is_atomic(tmp_path: Path) -> None:
    p = state_path(tmp_path, "s", "u")
    st = RunState.load_or_new(p, slug="s", unit="u")
    st.start("download", input_sha="abc")
    st.finish("download", status="done", exit_code=0, dollars=0.0, pages=3)
    st.start("vision", input_sha="abc")  # killed mid-stage: left running
    again = RunState.load_or_new(p, slug="s", unit="u")
    assert again.is_done("download")
    assert again.stage("vision").status == "running"
    assert again.stage("vision").attempts == 1
    assert not list(p.parent.glob("*.tmp"))


def test_invalidate_reopens_only_done_stages(tmp_path: Path) -> None:
    st = RunState.load_or_new(state_path(tmp_path, "s", "u"), slug="s", unit="u")
    st.finish("audit", status="done", exit_code=0, dollars=1.0, pages=1)
    st.finish("coverage_gate", status="held", exit_code=1, dollars=1.0, pages=1)
    st.invalidate(["audit", "coverage_gate"])
    assert st.stage("audit").status == "pending"
    assert st.stage("coverage_gate").status == "held"


def test_outcome_vocabulary_is_closed(tmp_path: Path) -> None:
    st = RunState.load_or_new(state_path(tmp_path, "s", "u"), slug="s", unit="u")
    with pytest.raises(ValueError):
        st.end("succeeded")
    with pytest.raises(ValueError):
        st.finish("x", status="ok", exit_code=0, dollars=None, pages=None)


# ---- pricing / budget ----------------------------------------------------------
def _pricing(tmp_path: Path) -> budget_mod.Pricing:
    p = tmp_path / "pricing.json"
    p.write_text(json.dumps(PRICING))
    return budget_mod.Pricing.load(p)


def test_price_row_matches_the_pipeline_formula(tmp_path: Path) -> None:
    pr = _pricing(tmp_path)
    # 1M in + 1M out on opus-5 = $5 + $25 = $30; batch halves it.
    row = {"model": "claude-opus-5", "in": 1_000_000, "out": 1_000_000, "cache_read": 0, "cache_write": 0}
    assert pr.price_row(row) == pytest.approx(30.0)
    assert pr.price_row({**row, "batch": True}) == pytest.approx(15.0)
    # cache write 1.25x input rate, cache read 0.10x.
    row2 = {"model": "claude-sonnet-5", "in": 0, "out": 0, "cache_read": 1_000_000, "cache_write": 1_000_000}
    assert pr.price_row(row2) == pytest.approx(2.0 * 1.25 + 2.0 * 0.10)


def test_unknown_model_refuses_instead_of_pricing_at_zero(tmp_path: Path) -> None:
    pr = _pricing(tmp_path)
    with pytest.raises(budget_mod.BudgetError, match="refusing to price it at zero"):
        pr.price_row({"model": "claude-fable-9", "in": 10, "out": 10})


def test_dated_model_id_matches_by_prefix(tmp_path: Path) -> None:
    pr = _pricing(tmp_path)
    assert pr.rate_for("claude-haiku-4-5-20251001").input_per_million_cents == 80


def test_opus_5_5_prices_from_its_own_row_in_the_shipped_table() -> None:
    """Without its own row, claude-opus-5-5 prefix-matches claude-opus-5 and is
    charged $5/$25 with cache reads at 0.10x; its real price is $4/$20 with
    cache reads at 0.05x. Read the table the seat ships, not a fixture."""
    shipped = Path(__file__).resolve().parents[3] / "adapter" / "cost_telemetry" / "anthropic_pricing.json"
    pr = budget_mod.Pricing.load(shipped)
    row = {"model": "claude-opus-5-5", "in": 1_000_000, "out": 1_000_000, "cache_read": 0, "cache_write": 0}
    assert pr.price_row(row) == pytest.approx(4.0 + 20.0)
    cached = {"model": "claude-opus-5-5", "in": 0, "out": 0, "cache_read": 1_000_000, "cache_write": 0}
    assert pr.price_row(cached) == pytest.approx(4.0 * 0.05)
    # The table-wide multiplier still governs every model without an override.
    opus5 = {**cached, "model": "claude-opus-5"}
    assert pr.price_row(opus5) == pytest.approx(5.0 * 0.10)


def test_missing_multipliers_refuse(tmp_path: Path) -> None:
    bad = {"_meta": {"units": "x"}, "models": PRICING["models"]}
    p = tmp_path / "p.json"
    p.write_text(json.dumps(bad))
    with pytest.raises(budget_mod.BudgetError, match="multipliers"):
        budget_mod.Pricing.load(p)


def test_budget_reads_incrementally_and_trips_the_cap(tmp_path: Path) -> None:
    pr = _pricing(tmp_path)
    root = tmp_path / "data"
    (root / "example-matter").mkdir(parents=True)
    ledger = write_ledger(
        root,
        "alpha",
        [
            {"stage": "compose", "model": "claude-opus-5", "in": 1_000_000, "out": 0},
        ],
    )
    b = budget_mod.Budget(
        pr, cap_usd=8.0, ledgers=[ledger, root / "usage-ledger-orphan.jsonl"], usd_per_million_chars=10.0
    )
    assert b.refresh() == pytest.approx(5.0)
    b.check(stage="vision")  # under the cap
    write_ledger(root, "alpha", [{"stage": "audit", "model": "claude-sonnet-5", "in": 2_000_000, "out": 0}])
    assert b.refresh() == pytest.approx(9.0)
    with pytest.raises(budget_mod.BudgetError, match="cap 8.00 USD reached"):
        b.check(stage="map")
    assert b.by_stage()["audit"] == pytest.approx(4.0)


def test_budget_counts_the_orphan_ledger(tmp_path: Path) -> None:
    pr = _pricing(tmp_path)
    root = tmp_path / "data"
    root.mkdir()
    orphan = root / "usage-ledger-orphan.jsonl"
    orphan.write_text(json.dumps({"stage": "merge", "model": "claude-sonnet-5", "in": 500_000, "out": 0}) + "\n")
    b = budget_mod.Budget(pr, cap_usd=100.0, ledgers=[orphan], usd_per_million_chars=10.0)
    assert b.refresh() == pytest.approx(1.0)


def test_projection_refuses_before_the_first_paid_stage(tmp_path: Path) -> None:
    pr = _pricing(tmp_path)
    b = budget_mod.Budget(pr, cap_usd=20.0, ledgers=[], usd_per_million_chars=10.0)
    with pytest.raises(budget_mod.BudgetError, match="projection 30.00 USD"):
        b.check(stage="vision", extracted_chars=3_000_000)


def test_pages_and_chars_from_extracted(tmp_path: Path) -> None:
    p = tmp_path / "extracted.jsonl"
    p.write_text(json.dumps({"id": "a", "pages": 3, "chars": 100}) + "\n" + json.dumps({"id": "b", "pages": 4}) + "\n")
    assert budget_mod.pages_read(p) == 7
    assert budget_mod.extracted_chars(p) == 100


# ---- dag ---------------------------------------------------------------------
def test_dag_is_well_formed() -> None:
    assert dag.validate_dag() == []


def test_dag_encodes_the_runbook_invariants() -> None:
    o = dag.ORDER
    assert o.index("vision") < o.index("billing_extract") < o.index("build_units")
    assert o.index("map") < o.index("repair_truncated") < o.index("assemble")
    assert o.index("filter") < o.index("exhibits")
    assert o.index("condense") < o.index("summarize")
    assert o.index("strip_falsify") < o.index("strip_dry") < o.index("strip_apply")
    assert o.index("coverage_gate") < o.index("audit") < o.index("render")
    assert "audit" in dag.BY_NAME["build_doc"].invalidates
    assert dag.BY_NAME["repair_truncated"].requires == ("map",)  # unconditional, never gated on map output
    assert o.index("build_units") < o.index("visit_cut") < o.index("map")
    assert o.index("merge") < o.index("visit_check") < o.index("group")
    assert dag.BY_NAME["merge"].invalidates == ("visit_check",)
    assert "visit_check" in dag.BY_NAME["group"].requires and "visit_check" in dag.BY_NAME["filter"].requires


def test_paid_stages_are_the_model_stages() -> None:
    paid = {s.name for s in dag.STAGES if s.paid}
    assert paid == {
        "vision",
        "billing_extract",
        "map",
        "repair_truncated",
        "merge",
        "visit_check",  # a visit-first entry's numbers, drugs and negations on its pages (2026-12-03)
        "filter",
        "condense",
        "summarize",
        "classify_scanned",
        "audit",
        "review",  # the pre-delivery review's one model call (2026-10-13)
    }


def test_external_stages_are_the_seat_network_and_matter_stages() -> None:
    """The stages a rehearsal never executes. Pinned like the paid set: adding
    one here is a decision that a rehearsal will stop there; forgetting one
    means a rehearsal would touch the firm's system."""
    assert {s.name for s in dag.STAGES if s.external} == {
        "list_matter",
        "download",
        "index_msg",
        "fold_msg",
        "icd_tables",
        "upload",
    }
    assert not any(s.paid and s.external for s in dag.STAGES)


def test_the_gates_behind_the_paid_merge_carry_standalone_probes() -> None:
    """merge routing, the coverage verdict and the audit claim count are the
    three questions a dead tree could not answer without paying; each has a
    $0 half a rehearsal runs from whatever exists. dos_check (a billed visit
    the chronology lacks) is the fourth."""
    assert {s.name for s in dag.STAGES if s.rehearse is not None} == {
        "merge",
        "coverage_gate",
        "audit",
        "dos_check",
    }


def test_the_visit_stages_exit_numbers_and_words_match_their_stage_modules():
    """``dag_visits`` spells the visit stages' exits and the dag's outcome
    words so the order imports no stage module; they stay equal to the source."""
    from jobs.medchron import dag, dag_visits as V
    from jobs.stages import visit_check, visit_cut

    assert (V.REFUSED, V.HELD, V.FAILED) == (dag.REFUSED, dag.HELD, dag.FAILED)
    assert (V.CUT_PARTITION, V.CUT_INFRA) == (visit_cut.EXIT_PARTITION, visit_cut.EXIT_INFRA)
    assert (V.CHECK_HELD, V.CHECK_REPEAT, V.CHECK_INFRA) == (
        visit_check.EXIT_HELD,
        visit_check.EXIT_REPEAT,
        visit_check.EXIT_INFRA,
    )
    assert dag.BY_NAME["visit_cut"].exit_map is V.VISIT_CUT_EXITS
    assert dag.BY_NAME["visit_check"].exit_map is V.VISIT_CHECK_EXITS


def test_a_firm_may_set_visit_checks_miss_allowance_and_nothing_else_unknown(firm_config_path):
    """``levers.visit_check_max_misses`` (stages/visit_check.py) is a known
    lever; the lever set stays closed."""
    import yaml

    from jobs.medchron import config as config_mod

    data = yaml.safe_load(firm_config_path.read_text())
    data.setdefault("levers", {})["visit_check_max_misses"] = 2
    assert config_mod.validate(data) == []
    data["levers"]["visit_check_max_missez"] = 2
    assert any("visit_check_max_missez" in p for p in config_mod.validate(data))
