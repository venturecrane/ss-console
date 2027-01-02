"""The pack imports only the standard library, document_deliverables.runs.api and itself.

A pack is trade knowledge the runner loads by declaration. If it reached into
the runner's core, a connector, the broker or the old runner, a second pack or
a runner change would mean editing both, and the runner would stop being one
runner for every kind of work. Every import is checked, function-level ones
included, by walking each module's syntax tree; so is every
``importlib.import_module(...)`` and ``__import__(...)`` call, whose module must
be a literal string the rule allows: a module named at run time cannot be
checked, so it is refused.
"""

from __future__ import annotations

import ast
import shutil
import sys
from pathlib import Path

import pytest

PACK = Path(__file__).resolve().parents[1]
ALLOWED_PREFIXES = ("packs.law_ca",)
# The records contract: stdlib only by its own rule.
ALLOWED_PREFIXES += ("records_contract",)
ALLOWED_EXACT = ("document_deliverables.runs.api",)
# What one of its runs may cost, the one table of every such amount: stdlib only by its own rule.
ALLOWED_EXACT += ("document_deliverables.coordinator.limit",)
# The falling order for which of a firm's examples a document is held to: stdlib only by its own rule, the one
# copy the seat's drafting lane and the workspace route both take (documents/subkinds.py).
ALLOWED_EXACT += ("operator_connector_sdk.library.pick",)


def _allowed(module: str) -> bool:
    if module in ALLOWED_EXACT or any(module == p or module.startswith(p + ".") for p in ALLOWED_PREFIXES):
        return True
    return module.split(".")[0] in sys.stdlib_module_names


DYNAMIC = "<a module named at run time>"


def _dynamic(node: ast.Call) -> str | None:
    """The module a dynamic import call names, DYNAMIC when it is not a literal, None for any other call."""
    func = node.func
    name = func.id if isinstance(func, ast.Name) else func.attr if isinstance(func, ast.Attribute) else ""
    if name not in ("import_module", "__import__"):
        return None
    first = node.args[0] if node.args else None
    return first.value if isinstance(first, ast.Constant) and isinstance(first.value, str) else DYNAMIC


def _imports(tree: ast.AST) -> list[tuple[int, str]]:
    found: list[tuple[int, str]] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Call) and (named := _dynamic(node)) is not None:
            found.append((node.lineno, named))
        elif isinstance(node, ast.Import):
            found += [(node.lineno, alias.name) for alias in node.names]
        elif isinstance(node, ast.ImportFrom):
            if node.level:
                found.append((node.lineno, "." * node.level + (node.module or "")))
            else:
                found.append((node.lineno, node.module or ""))
    return found


def violations(root: Path) -> list[str]:
    """Every import in the pack's modules (its tests excluded) that the rule refuses."""
    out = []
    for path in sorted(root.rglob("*.py")):
        if "tests" in path.relative_to(root).parts:
            continue
        for line, module in _imports(ast.parse(path.read_text(encoding="utf-8"), str(path))):
            # A relative import could step outside the pack unseen; the pack writes absolute ones.
            if module == DYNAMIC or module.startswith(".") or not _allowed(module):
                out.append(f"{path.relative_to(root)}:{line} imports {module}")
    return out


def test_the_pack_imports_only_what_it_may() -> None:
    assert violations(PACK) == []


def test_the_rule_sees_every_module_of_the_pack() -> None:
    modules = {p.name for p in PACK.rglob("*.py") if "tests" not in p.relative_to(PACK).parts}
    assert {"plugin.py", "briefs.py"} <= modules


def test_a_planted_import_is_found_even_inside_a_function(tmp_path: Path) -> None:
    copy = tmp_path / "law_ca"
    shutil.copytree(PACK, copy, ignore=shutil.ignore_patterns("tests", "__pycache__"))
    assert violations(copy) == []
    target = copy / "chronology" / "values.py"
    target.write_text(
        target.read_text(encoding="utf-8") + "\n\ndef _sneak():\n    import document_deliverables.runs.core.store\n"
    )
    found = violations(copy)
    assert len(found) == 1 and "document_deliverables.runs.core.store" in found[0]


def test_a_planted_relative_import_is_found(tmp_path: Path) -> None:
    copy = tmp_path / "law_ca"
    shutil.copytree(PACK, copy, ignore=shutil.ignore_patterns("tests", "__pycache__"))
    target = copy / "chronology" / "values.py"
    target.write_text(target.read_text(encoding="utf-8") + "\nfrom ..runners import tasks\n")
    assert any("..runners" in v for v in violations(copy))


@pytest.mark.parametrize(
    "planted",
    [
        "import importlib\n\ndef _sneak():\n    return importlib.import_module('document_deliverables.runs.core.store')\n",
        "def _sneak():\n    return __import__('runners.jobs')\n",
        "import importlib\n\ndef _sneak(name):\n    return importlib.import_module(name)\n",
    ],
    ids=["import_module_literal", "dunder_import_literal", "import_module_at_run_time"],
)
def test_a_planted_dynamic_import_is_found(planted: str, tmp_path: Path) -> None:
    copy = tmp_path / "law_ca"
    shutil.copytree(PACK, copy, ignore=shutil.ignore_patterns("tests", "__pycache__"))
    target = copy / "chronology" / "values.py"
    target.write_text(target.read_text(encoding="utf-8") + "\n" + planted)
    found = violations(copy)
    assert any(("document_deliverables.runs.core" in v or "runners" in v or DYNAMIC in v) for v in found), found
