"""Every list of kinds the fleet tools hold equals operator/contracts/work-kinds.yaml.

The declaration is generated into ``bin/lib/work_kinds.py``. Each list below was
a hand copy; this compares it with the generated constant (by the column that
says how it differs), so a kind of work added to the yaml and missed here, or a hand
list edited alone, fails.
"""

from __future__ import annotations

from bin.lib import work_kinds as jl
from bin.lib import work_health
from bin.lib.fleet.build import WORK_KIND_SCHEMA_MODULES
from bin.lib.fleet.work_kind_validate import WORK_KIND_VALIDATORS
from bin.lib.fleet.preflight import WORK_KIND_VAULT_MARKERS


def _marker(work_kind: str) -> str:
    """The vault object that pins a kind's inputs (its manifest)."""
    return f"{work_kind}-firm.yaml" if work_kind in jl.FIRM_INPUT_FILE_KINDS else f"{work_kind}/{work_kind}-firm.yaml"


def test_work_health_reads_each_work_kinds_audit_prefix() -> None:
    assert work_health.WORK_KIND_PREFIXES == jl.AUDIT_PREFIX_KIND


def test_preflight_knows_each_firm_input_work_kinds_vault_marker() -> None:
    expected = {
        work_kind: f"{work_kind}-firm.yaml" if work_kind in jl.FIRM_INPUT_FILE_KINDS else f"{work_kind}/"
        for work_kind in jl.FIRM_INPUT_KINDS
    }
    assert WORK_KIND_VAULT_MARKERS == expected


def test_work_kind_validate_judges_each_firm_input_work_kind_with_its_module() -> None:
    assert WORK_KIND_VALIDATORS == {
        work_kind: (_marker(work_kind), jl.KIND_FIRM_MODULE[work_kind]) for work_kind in jl.FIRM_INPUT_KINDS
    }


def test_build_hashes_each_firm_input_work_kinds_schema_module() -> None:
    expected = {
        work_kind: "operator/runners/tasks/" + jl.KIND_FIRM_MODULE[work_kind].replace(".", "/") + ".py"
        for work_kind in jl.FIRM_INPUT_KINDS
    }
    assert WORK_KIND_SCHEMA_MODULES == expected
