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


@pytest.fixture(autouse=True)
def _only_the_stood_in_imports(monkeypatch: pytest.MonkeyPatch) -> None:
    """These tests stand in for imports; whatever the python running them has installed, and where its runner
    is read from, are the real-venv tests' subject (ops-machine/finisher/tests/test_workrunner_venv_copies.py)."""
    monkeypatch.setattr(lane_python, "installed_copies", lambda: [])
    monkeypatch.setattr(lane_python, "FRAME", ())
    # The stand-in import_module replaces every import, sysconfig's own lazy one too (Python 3.15 reads its
    # config vars on first use), so the site-packages is the stand-ins' own, never asked of sysconfig.
    monkeypatch.setattr(lane_python, "_sites", lambda: [Path("/venv/lib/python3.13/site-packages")])


#: Each lane's own code in the pack; every other file of the pack (shared modules, the document kinds) is
#: the drafting lane's, and a shared top-level module is every lane's.
OWN = {
    "chron": [PACK / "chronology", PACK / "kinds" / "medical_chronology"],
    "negotiation": [PACK / "negotiation", PACK / "kinds" / "negotiation_offers"],
    "records": [PACK / "matter_documents", PACK / "kinds" / "matter_documents"],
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


def test_each_lanes_own_code_is_there() -> None:
    """A lane whose folders are missing would scan nothing and prove nothing."""
    assert all(d.is_dir() for dirs in OWN.values() for d in dirs)


@pytest.mark.parametrize("lane", ["chron", "negotiation", "records", "drafting"])
def test_each_lanes_list_holds_every_contract_module_its_code_imports(lane: str) -> None:
    imported = contract_modules(lane_code(lane))
    assert imported <= set(lane_python.NEEDED[lane]), imported - set(lane_python.NEEDED[lane])


def test_a_module_missing_for_one_lane_holds_only_that_lane(monkeypatch: pytest.MonkeyPatch) -> None:
    import importlib

    def no_email_reader(name: str, *a: Any) -> Any:
        if name == "extract_msg":
            raise ImportError(name)  # a venv without the chronology's Outlook email reader
        return types.SimpleNamespace()

    monkeypatch.setattr(importlib, "import_module", no_email_reader)
    monkeypatch.setattr(lane_python, "pins_current", lambda: True)
    assert lane_python.missing("chron") == ["extract_msg"]
    assert lane_python.missing("drafting") == []  # a document job is never held for the chronology's reader
    assert lane_python.lane_of_kind("revise_medical_chronology") == "chron"
    assert lane_python.lane_of_kind("discovery_response") == "drafting"
    assert lane_python.lane_of_kind("demand_letter") == "drafting"  # the demand drafts on the document job
    assert lane_python.lane_of_kind("negotiation_offers") == "negotiation"
    assert lane_python.missing("negotiation") == []  # nor the negotiation watch
    assert lane_python.lane_of_kind("matter_documents") == "records"
    assert lane_python.missing("records") == []  # nor a request for a matter's documents
    assert lane_python.main(["--check-kind", "medical_chronology"]) == 1
    assert lane_python.main(["--check-kind", "discovery_response"]) == 0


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
    monkeypatch.setattr(lane_python, "pins_current", lambda: True)
    assert lane_python.missing("drafting") == ["smokeball_connector (an installed copy, not this checkout)"]
    assert lane_python.main(["--check-kind", "discovery_response"]) == 1
    assert "an installed copy" in capsys.readouterr().err


def test_a_venv_installed_from_other_pins_is_stale(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """A new pinned dependency in requirements/jobs.txt is installed before a job needs it: ops-jobs-venv writes
    the sha256 of the pins it installed beside the venv, and a venv whose stamp is not this checkout's pins is
    stale like a missing module (and so is one with no stamp)."""
    import hashlib

    pins = tmp_path / "jobs.txt"
    pins.write_text("pyyaml==6.0.2 --hash=sha256:aa\n")
    monkeypatch.setattr(lane_python, "PINS", pins)
    venv = tmp_path / "venv"
    venv.mkdir()
    assert not lane_python.pins_current(venv)  # never stamped
    (venv / lane_python.PINS_STAMP).write_text(hashlib.sha256(pins.read_bytes()).hexdigest() + "\n")
    assert lane_python.pins_current(venv)
    pins.write_text(pins.read_text() + "newdep==1.0 --hash=sha256:bb\n")
    assert not lane_python.pins_current(venv)
    monkeypatch.setattr(lane_python, "pins_current", lambda: False)
    monkeypatch.setattr(lane_python, "NEEDED", {"chron": ()})
    assert lane_python.missing("chron") == ["requirements/jobs.txt (the venv's pins are not this checkout's)"]


def test_a_stale_copy_of_the_jobs_runner_beside_an_editable_connector_and_contract_is_stale(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The check reads the venv as a step's child does (PYTHONPATH the operator tree alone), so a venv whose
    jobs runner is an installed copy fails it even when the connector and the contract read the checkout."""
    import importlib

    def from_where(name: str, *a: Any) -> Any:
        if name.split(".")[0] == "jobs":
            return types.SimpleNamespace(__file__="/venv/lib/python3.13/site-packages/jobs/__init__.py")
        if name.split(".")[0] in lane_python.OURS:
            top = name.split(".")[0]  # read from the folder its project builds it from
            where = {"smokeball_connector": "smokeball", "records_contract": "_contract"}[top]
            return types.SimpleNamespace(__file__=str(OPERATOR / "connectors" / where / top / "__init__.py"))
        return types.SimpleNamespace(__file__="/venv/lib/python3.13/site-packages/docx/__init__.py")

    monkeypatch.setattr(importlib, "import_module", from_where)
    monkeypatch.setattr(lane_python, "pins_current", lambda: True)
    assert lane_python.missing("chron") == ["jobs (an installed copy, not this checkout)"]


def test_the_check_of_every_lane_reports_a_pinned_module_any_lane_imports(monkeypatch: pytest.MonkeyPatch) -> None:
    """ops-jobs-venv decides a venv is current only when every lane's modules import (``--check-all``): a
    pinned third-party module only the chronology reads is reported, and the pins are not its question."""
    import importlib

    def no_ole(name: str, *a: Any) -> Any:
        if name == "olefile":
            raise ImportError(name)
        return types.SimpleNamespace()

    monkeypatch.setattr(importlib, "import_module", no_ole)
    monkeypatch.setattr(lane_python, "pins_current", lambda: False)
    assert lane_python.every_lane_missing() == ["olefile"]
    assert lane_python.main(["--check-all"]) == 1
    monkeypatch.setattr(importlib, "import_module", lambda name, *a: types.SimpleNamespace())
    assert lane_python.main(["--check-all"]) == 0


def test_a_module_imported_from_the_jobs_venv_inside_the_checkout_is_a_copy(monkeypatch: pytest.MonkeyPatch) -> None:
    """The workspace's jobs venv is operator/runners/jobs/.venv, inside the checkout: a module read from its
    site-packages resolves under the checkout and is still an installed copy. Only the folder a project builds
    the package from (runners/jobs/jobs) is the checkout's own source (2026-12-08)."""
    import importlib

    site = OPERATOR / "runners" / "jobs" / ".venv" / "lib" / "python3.13" / "site-packages"

    def from_where(name: str, *a: Any) -> Any:
        if name.split(".")[0] == "jobs":
            return types.SimpleNamespace(__file__=str(site / "jobs" / "__init__.py"))
        if name.split(".")[0] == "smokeball_connector":
            return types.SimpleNamespace(__file__=str(OPERATOR / "connectors/smokeball/smokeball_connector/x.py"))
        if name.split(".")[0] == "records_contract":  # the drafting lane's contract, as a workspace installs it
            return types.SimpleNamespace(__file__=str(OPERATOR / "connectors/_contract/records_contract/x.py"))
        return types.SimpleNamespace(__file__=str(site / "docx" / "__init__.py"))

    monkeypatch.setattr(importlib, "import_module", from_where)
    monkeypatch.setattr(lane_python, "pins_current", lambda: True)
    monkeypatch.setattr(lane_python, "_sites", lambda: [site])
    assert lane_python.missing("drafting") == ["jobs (an installed copy, not this checkout)"]
    # The same contract read from the venv's own site-packages is a copy, as the jobs runner is.
    served = from_where

    def contract_copied(name: str, *a: Any) -> Any:
        if name.split(".")[0] == "records_contract":
            return types.SimpleNamespace(__file__=str(site / "records_contract" / "x.py"))
        return served(name, *a)

    monkeypatch.setattr(importlib, "import_module", contract_copied)
    assert lane_python.missing("drafting") == [
        "jobs (an installed copy, not this checkout)",
        "records_contract (an installed copy, not this checkout)",
        "records_contract.file_marks (an installed copy, not this checkout)",
        "records_contract.file_names (an installed copy, not this checkout)",
        "records_contract.relate (an installed copy, not this checkout)",
        "records_contract.matters (an installed copy, not this checkout)",
        "records_contract.order (an installed copy, not this checkout)",
        "records_contract.order_rules (an installed copy, not this checkout)",
        "records_contract.page_reading (an installed copy, not this checkout)",
        "records_contract.set_names (an installed copy, not this checkout)",
        "records_contract.wall (an installed copy, not this checkout)",
    ]
