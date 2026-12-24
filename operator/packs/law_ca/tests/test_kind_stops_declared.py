"""Every stop a drafting kind's held draft can end on is declared in its kind.toml [stops].

The runner treats a stop a kind never declared as a defect of the kind (workrunner/core/help.py): the job opens
a kind defect instead of the help its stop asks for. The stop a held draft ends on is picked in
documents/job.py from the shared stops and the kind's own hold codes (Spec.stop_order), and which of those a
kind can reach follows from the codes its draft's code checks can give (Spec.given). So the declaration is
held to Spec.stops for every kind, not to a list typed into a test.
"""

from __future__ import annotations

import importlib.util
import tomllib
from pathlib import Path

import pytest

from packs.law_ca.documents import code_checks, job

KINDS = Path(__file__).resolve().parents[1] / "kinds"


def _drafting_kinds() -> list[str]:
    """Every kind whose plugin's JOB is a document Job (the demand's DemandJob included)."""
    found = []
    for d in sorted(KINDS.iterdir()):
        if not (d / "plugin.py").is_file():
            continue
        spec = importlib.util.spec_from_file_location(f"stops_{d.name}", d / "plugin.py")
        assert spec is not None and spec.loader is not None
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        if isinstance(getattr(mod, "JOB", None), job.Job):
            found.append(d.name)
    return found


def _job(name: str) -> job.Job:
    spec = importlib.util.spec_from_file_location(f"stops_{name}", KINDS / name / "plugin.py")
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod.JOB


DRAFTING = _drafting_kinds()


def test_the_drafting_kinds_are_found() -> None:
    assert {"demand_letter", "discovery_set", "discovery_responses", "legal_memo"} <= set(DRAFTING), DRAFTING


@pytest.mark.parametrize("name", DRAFTING)
def test_every_stop_a_held_draft_can_end_on_is_declared(name: str) -> None:
    declared = set(tomllib.loads((KINDS / name / "kind.toml").read_text(encoding="utf-8"))["stops"])
    reachable = set(_job(name).spec.stops)
    assert reachable <= declared, sorted(reachable - declared)


def test_a_hold_the_stop_order_does_not_name_ends_on_draft_check_failed() -> None:
    """An exhibit kind's exhibit_not_made is held and in no stop of the order: its stop is the general one.
    A kind with no such hold never reaches it, and is not made to declare it."""
    bare = job.Spec(draft_brief=str, check_brief=str, checker_codes=(), need_codes=(), numbered=False, exhibits=False)
    assert job.DRAFT_CHECK_FAILED not in bare.stops
    assert set(bare.stops) == {
        "markup_in_text",
        "internal_id_in_text",
        "internal_mark_in_file",
        "format_differs",
        "field_reads_removed_data",
        "hidden_data_left",
    }
    assert "placeholder_in_paper" not in bare.stops  # no general check gives it
    with_exhibits = job.Spec(
        draft_brief=str, check_brief=str, checker_codes=(), need_codes=(), numbered=False, exhibits=True
    )
    assert job.DRAFT_CHECK_FAILED in with_exhibits.stops
    own = job.Spec(
        draft_brief=str,
        check_brief=str,
        checker_codes=(),
        need_codes=(),
        numbered=False,
        exhibits=False,
        code_codes=("own_hold",),
        hold_codes=("own_hold",),
    )
    assert "own_hold" in own.stops and job.DRAFT_CHECK_FAILED not in own.stops


def test_every_held_code_is_one_a_kind_can_give() -> None:
    """code_checks.HOLD names no code outside the general checks, an exhibit kind's and a placeholder check's:
    a new held code added there must be added to Spec.given's sources, or no kind's stops would include it."""
    general = set(job.GENERAL_CODES) | {"exhibit_not_made", "placeholder_in_paper"}
    assert set(code_checks.HOLD) <= general, sorted(set(code_checks.HOLD) - general)
