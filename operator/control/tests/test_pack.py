"""The one door to what the control knows of a trade."""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path
from types import ModuleType

import pytest

from control import checklist_run as cr
from control import code_items
from control.pack import load
from control.tests.test_items_code_result import ROW, Desk
from control.tests.test_items_code_result import desk as desk

CONTROL = Path(cr.__file__).resolve().parent

_IMPORTS = """
import importlib, sys
for name in sys.argv[1:]:
    importlib.import_module(name)
    if packs := sorted(m for m in sys.modules if m.split(".")[0] == "packs"):
        sys.exit(f"{name} brings {packs}")
"""


def _modules() -> list[str]:
    out = []
    for path in sorted(CONTROL.rglob("*.py")):
        parts = path.relative_to(CONTROL.parent).with_suffix("").parts
        if "tests" not in parts and parts[-1] != "__main__":
            out.append(".".join(parts[:-1] if parts[-1] == "__init__" else parts))
    return out


def test_no_module_of_the_control_brings_a_pack_with_it() -> None:
    names = _modules()
    assert "control.flow" in names and "control.pack" in names
    got = subprocess.run(  # noqa: S603 - this Python and a program written here, no shell
        [sys.executable, "-c", _IMPORTS, *names], cwd=CONTROL.parent, capture_output=True, text=True, check=False
    )
    assert got.returncode == 0, got.stderr[-2000:]


@pytest.mark.parametrize("name", ["", None, 7, "../law", "a.b", "Boat"])
def test_a_request_that_names_no_pack_is_a_fault(name: object) -> None:
    with pytest.raises(cr.Fault, match="no_pack"):
        load(name)


def test_a_pack_that_is_not_there_or_not_whole_is_a_fault(monkeypatch: pytest.MonkeyPatch) -> None:
    with pytest.raises(cr.Fault, match="unknown_pack"):
        load("boatyard")
    package, half = ModuleType("packs.boatyard"), ModuleType("packs.boatyard.control_pack")
    package.__path__ = []
    vars(half)["rules"] = lambda _ctx: []
    monkeypatch.setitem(sys.modules, package.__name__, package)
    monkeypatch.setitem(sys.modules, half.__name__, half)
    with pytest.raises(cr.Fault, match="pack_without:"):
        load("boatyard")


def test_a_pack_with_no_rule_of_its_own_has_none_to_break(desk: Desk) -> None:
    for call in (code_items.pack_rules, code_items.pack_rules_past_fixing):
        assert desk.ok(call)
    desk.row["pack"] = ""
    with pytest.raises(cr.Fault):
        code_items.pack_rules(desk.ctx(), ROW)
