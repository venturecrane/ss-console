"""The workspace's older drafting and demand route was deleted on 2026-12-27: nothing that starts a program or
installs one may name it again. Each place is read as the data it is (a parsed JSON or YAML file, the kind
table), so a sentence about the route is not a hit and a restored entry is."""

from __future__ import annotations

import json
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
import yaml

from document_deliverables.support import row_home, tasks_python
from document_deliverables.coordinator import seat_task

REPO = Path(__file__).resolve().parents[3]
WORKSPACES = REPO / "operator" / "ops-machine" / "workspaces.json"
WORKFLOW = REPO / ".github" / "workflows" / "operator-substrate.yml"
#: Every module of the route that something outside it named or started, as a dotted path under operator/.
REMOVED = (
    "tasks.demand.outcome",
    "tasks.demand.premise",
    "tasks.demand.signers",
    "tasks.demand.workspace_layout",
    "packs.law_ca.demand.job",
    "packs.law_ca.discovery.briefs",
    "packs.law_ca.documents.job",
    "packs.law_ca.documents.revise.flow",
    "packs.law_ca.work_order",
    "records_contract.matters",
    "records_contract.order_read",
    "records_contract.relate",
    "document_deliverables.support.demand_ask",
    "document_deliverables.support.demand_rehearsal",
    "document_deliverables.support.demand_sitting",
    "document_deliverables.support.order_rehearsal",
    "document_deliverables.support.seat_answered",
)


def _strings(node: Any) -> Iterator[str]:
    """Every string of a parsed file, keys included; a key that starts with ``_`` is a comment."""
    if isinstance(node, dict):
        for key, value in node.items():
            if not str(key).startswith("_"):
                yield str(key)
                yield from _strings(value)
    elif isinstance(node, list):
        for item in node:
            yield from _strings(item)
    elif isinstance(node, str):
        yield node


def named(node: Any) -> list[str]:
    """The removed modules a parsed file names, as a module, a file's path or its test file."""
    text = "\n".join(_strings(node))
    return [m for m in REMOVED if m in text or m.replace(".", "/") in text or f"test_{m.rsplit('.', 1)[1]}.py" in text]


@pytest.mark.parametrize("module", REMOVED)
def test_the_module_is_gone(module: str) -> None:
    roots = ("operator", "operator/runners/tasks", "operator/connectors/_contract")
    paths = [REPO / root / module.replace(".", "/") for root in roots]
    assert not [p for p in paths if p.with_suffix(".py").exists() or (p / "__init__.py").exists()]


def test_nothing_that_starts_or_installs_a_program_names_the_removed_route() -> None:
    assert named(json.loads(WORKSPACES.read_text(encoding="utf-8"))) == []
    assert named(yaml.safe_load(WORKFLOW.read_text(encoding="utf-8"))) == []
    assert named({work_kind: list(needs) for work_kind, needs in tasks_python.NEEDED.items()}) == []


def test_no_firm_switches_a_document_kind_on() -> None:
    gone = {seat_task.DEMAND, *row_home.KIND_OF, *(f"revise_{k}" for k in row_home.KIND_OF)}
    spaces = json.loads(WORKSPACES.read_text(encoding="utf-8"))["workspaces"]
    for name, space in spaces.items():
        enabled = (space.get("workrunner") or {}).get("enabled_kinds")
        assert enabled is None or enabled, f"{name}: an empty list switches every hand-over off"
        assert not gone & set(enabled or ()), name


def test_the_check_sees_a_restored_entry_however_it_is_written() -> None:
    """FALSIFIER: each way a name comes back, in a step's script, a start command or a kind's needs."""
    assert named({"start": ["{python}", "-m", "document_deliverables.support.demand_sitting"]}) == [
        "document_deliverables.support.demand_sitting"
    ]
    assert named([{"run": "pytest document_deliverables/support/tests/test_demand_sitting.py"}])
    assert named({"drafting": ["jobs", "records_contract.relate"]}) == ["records_contract.relate"]
    assert named({"_comment": "document_deliverables.support.demand_sitting was deleted"}) == []
