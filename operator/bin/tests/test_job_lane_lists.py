"""Every job-lane list the fleet tools hold equals operator/contracts/work-kinds.yaml.

The declaration is generated into ``bin/lib/work_kinds.py``. Each list below was
a hand copy; this compares it with the generated constant (by the column that
says how it differs), so a lane added to the yaml and missed here, or a hand
list edited alone, fails.
"""

from __future__ import annotations

from bin.lib import work_kinds as jl
from bin.lib import work_health
from bin.lib.fleet.build import LANE_SCHEMA_MODULES
from bin.lib.fleet.work_kind_validate import WORK_KIND_VALIDATORS
from bin.lib.fleet.preflight import WORK_KIND_VAULT_MARKERS


def _marker(lane: str) -> str:
    """The vault object that pins a lane's inputs (its manifest)."""
    return f"{lane}-firm.yaml" if lane in jl.FIRM_INPUT_FILE_LANES else f"{lane}/{lane}-firm.yaml"


def test_work_health_reads_each_work_kinds_audit_prefix() -> None:
    assert work_health.WORK_KIND_PREFIXES == jl.AUDIT_PREFIX_LANE


def test_preflight_knows_each_firm_input_work_kinds_vault_marker() -> None:
    expected = {
        work_kind: f"{work_kind}-firm.yaml" if work_kind in jl.FIRM_INPUT_FILE_LANES else f"{work_kind}/"
        for work_kind in jl.FIRM_INPUT_LANES
    }
    assert WORK_KIND_VAULT_MARKERS == expected


def test_work_kind_validate_judges_each_firm_input_work_kind_with_its_module() -> None:
    assert WORK_KIND_VALIDATORS == {
        work_kind: (_marker(work_kind), jl.LANE_FIRM_MODULE[work_kind]) for work_kind in jl.FIRM_INPUT_LANES
    }


def test_build_hashes_each_firm_input_work_kinds_schema_module() -> None:
    expected = {
        work_kind: "operator/runners/tasks/" + jl.LANE_FIRM_MODULE[work_kind].replace(".", "/") + ".py"
        for work_kind in jl.FIRM_INPUT_LANES
    }
    assert LANE_SCHEMA_MODULES == expected
