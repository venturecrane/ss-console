"""Each lane's python is checked for what that lane imports, and only that (2026-12-07, the records review):
a chronology is never held because the records contract is missing, a job never starts in a python whose
contract is older than its pack, and our own packages are read from the checkout, never a copy installed
beside it (workrunner_adapters/lane_python.py)."""

from __future__ import annotations

import ast
import types
from pathlib import Path
from typing import Any

import pytest

from workrunner_adapters import lane_python

OPERATOR = Path(__file__).resolve().parents[2]
PACK = OPERATOR / "packs" / "law_ca"
#: Each lane's own code in the pack; every other file of the pack (shared modules, the document kinds) is
#: the drafting lane's, and a shared top-level module is every lane's.
OWN = {
    "records": [PACK / "records", PACK / "kinds" / "matter_records", OPERATOR / "workrunner_adapters"],
    "chron": [PACK / "chronology", PACK / "kinds" / "medical_chronology"],
}


def contract_modules(paths: list[Path]) -> set[str]:
    """Every records_contract module the code imports (``from records_contract import a`` names module a)."""
    out: set[str] = set()
    for path in paths:
        for node in ast.walk(ast.parse(path.read_text())):
            if isinstance(node, ast.ImportFrom) and (node.module or "").startswith("records_contract"):
                out.add(str(node.module))
                if node.module == "records_contract":
                    out |= {f"records_contract.{a.name}" for a in node.names}
            elif isinstance(node, ast.Import):
                out |= {a.name for a in node.names if a.name.startswith("records_contract")}
    return out


def lane_code(lane: str) -> list[Path]:
    """The pack's code a run of ``lane`` loads: its own directories, plus every shared top-level module; the
    drafting lane's is the rest of the pack. Never a test."""
    every = [p for p in PACK.rglob("*.py") if "tests" not in p.parts]
    shared = list(PACK.glob("*.py"))
    if lane == "drafting":
        claimed = [d for dirs in OWN.values() for d in dirs]
        return [p for p in every if not any(d in p.parents for d in claimed)]
    own = [p for d in OWN[lane] for p in d.rglob("*.py") if "tests" not in p.parts]
    return [*own, *shared]


@pytest.mark.parametrize("lane", ["records", "chron", "drafting"])
def test_each_lanes_list_holds_every_contract_module_its_code_imports(lane: str) -> None:
    imported = contract_modules(lane_code(lane))
    assert imported <= set(lane_python.NEEDED[lane]), imported - set(lane_python.NEEDED[lane])


def test_a_module_missing_for_one_lane_holds_only_that_lane(monkeypatch: pytest.MonkeyPatch) -> None:
    import importlib

    def only_old_contract(name: str, *a: Any) -> Any:
        if name == "records_contract.relate":
            raise ImportError(name)  # an older install of the contract, without the module the pack now uses
        return types.SimpleNamespace()

    monkeypatch.setattr(importlib, "import_module", only_old_contract)
    assert lane_python.missing("records") == ["records_contract.relate"]
    assert lane_python.missing("drafting") == ["records_contract.relate"]  # a revision's exhibit check uses it
    assert lane_python.missing("chron") == []  # a chronology is never held for the records contract
    assert lane_python.lane_of_kind("records") == "records"
    assert lane_python.lane_of_kind("revise_medical_chronology") == "chron"
    assert lane_python.lane_of_kind("discovery_response") == "drafting"
    assert lane_python.main(["--check-kind", "records"]) == 1
    assert lane_python.main(["--check-kind", "medical_chronology"]) == 0


def test_our_own_package_installed_as_a_copy_beside_the_checkout_is_stale(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """The firm's workspace, 2026-12-07: a jobs venv built with COPIES of the connector and the contract, which
    went stale at the next pull while the checkout moved on. A copy is reported like a missing module, so the
    run refreshes the venv (editable) once; a module of this checkout, or a third-party one, is never."""
    import importlib

    def from_where(name: str, *a: Any) -> Any:
        top = name.split(".")[0]
        if top == "smokeball_connector":
            return types.SimpleNamespace(__file__="/venv/lib/python3.13/site-packages/smokeball_connector/__init__.py")
        if top in lane_python.OURS:
            return types.SimpleNamespace(__file__=str(OPERATOR / "runners" / "jobs" / "jobs" / "__init__.py"))
        return types.SimpleNamespace(__file__="/venv/lib/python3.13/site-packages/docx/__init__.py")

    monkeypatch.setattr(importlib, "import_module", from_where)
    assert lane_python.missing("drafting") == ["smokeball_connector (an installed copy, not this checkout)"]
    assert lane_python.main(["--check-kind", "discovery_response"]) == 1
    assert "an installed copy" in capsys.readouterr().err
