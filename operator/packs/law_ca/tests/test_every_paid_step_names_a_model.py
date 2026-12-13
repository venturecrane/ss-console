"""Every paid step of every kind under operator/packs (both packs, and any kind added later) runs on a named model.

Until 2026-12-13 a paid step that named none ran on the agent program's own default for whatever credential it
had: as_asked, demand_letter, matter_documents, negotiation_offers, work_order and discovery_set's order step.
The runner now refuses such a kind when it loads it (declaration.check_paid_steps_name_a_model) and hands a
step's model to every run that names none (core/work.py). This walks the packs themselves, so a new kind, or
a new paid step, cannot ship without one. A drafting run's own model (documents/models.toml) is checked too:
every call key the drafting jobs ask for has a line.
"""

from __future__ import annotations

import tomllib
from pathlib import Path

import pytest

from packs.law_ca.documents import job as documents_job
from packs.law_ca.documents import models
from packs.law_ca.documents.revise import flow as revise_flow
from workrunner.core import declaration

PACKS = Path(__file__).resolve().parents[2]
KINDS = sorted(PACKS.glob("*/kinds/*/kind.toml"))


def test_the_walk_finds_both_packs() -> None:
    assert {p.parents[2].name for p in KINDS} >= {"law_ca", "general"}
    assert len(KINDS) >= 13


@pytest.mark.parametrize("path", KINDS, ids=lambda p: f"{p.parents[2].name}/{p.parent.name}")
def test_every_paid_step_names_a_model(path: Path) -> None:
    kind = declaration.load(path)  # refuses a paid step with no model, as the runner's registry does
    unnamed = [s.id for s in kind.steps if s.paid and not (s.model or "").strip()]
    assert unnamed == [], f"{path.parent.name}: paid steps naming no model: {unnamed}"


def test_a_kind_with_one_unnamed_paid_step_is_refused_at_load(tmp_path: Path) -> None:
    # A variation no pack holds: a real kind's declaration with the model taken off one paid step.
    path = next(p for p in KINDS if p.parent.name == "work_order")
    raw = tomllib.loads(path.read_text(encoding="utf-8"))
    for step in raw["step"]:
        if step.get("paid"):
            step.pop("model")
            break
    with pytest.raises(declaration.DeclarationError) as refused:
        declaration.parse(raw)
    assert refused.value.code == "paid_step_without_model"


def test_every_drafting_run_key_has_a_model() -> None:
    keys = {*documents_job.DRAFT_RUNS, *documents_job.CHECK_RUNS}
    keys |= {*revise_flow.REVISE_DRAFT_RUNS, *revise_flow.REVISE_CHECK_RUNS}  # the revision path
    assert sorted(k for k in keys if k not in models.MODELS) == []
    assert all(models.MODELS[k].strip() for k in keys)
