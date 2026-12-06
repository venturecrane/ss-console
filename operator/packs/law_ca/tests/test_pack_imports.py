"""The pack imports only the standard library, workrunner.api and itself.

A pack is trade knowledge the runner loads by declaration. If it reached into
the runner's core, a connector, the broker or the old runner, a second pack or
a runner change would mean editing both, and the runner would stop being one
runner for every kind of work. Every import is checked, function-level ones
included, by walking each module's syntax tree.
"""

from __future__ import annotations

import ast
import shutil
import sys
from pathlib import Path

PACK = Path(__file__).resolve().parents[1]
ALLOWED_PREFIXES = ("packs.law_ca",)
ALLOWED_EXACT = ("workrunner.api",)


def _allowed(module: str) -> bool:
    if module in ALLOWED_EXACT or any(module == p or module.startswith(p + ".") for p in ALLOWED_PREFIXES):
        return True
    return module.split(".")[0] in sys.stdlib_module_names


def _imports(tree: ast.AST) -> list[tuple[int, str]]:
    found: list[tuple[int, str]] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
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
            if module.startswith(".") or not _allowed(module):
                out.append(f"{path.relative_to(root)}:{line} imports {module}")
    return out


def test_the_pack_imports_only_what_it_may() -> None:
    assert violations(PACK) == []


def test_the_rule_sees_every_module_of_the_pack() -> None:
    modules = {p.name for p in PACK.rglob("*.py") if "tests" not in p.relative_to(PACK).parts}
    assert {"plugin.py", "reading.py", "served.py", "owed.py", "margins.py", "tools.py", "briefs.py"} <= modules


def test_a_planted_import_is_found_even_inside_a_function(tmp_path: Path) -> None:
    copy = tmp_path / "law_ca"
    shutil.copytree(PACK, copy, ignore=shutil.ignore_patterns("tests", "__pycache__"))
    assert violations(copy) == []
    target = copy / "discovery" / "served.py"
    target.write_text(target.read_text(encoding="utf-8") + "\n\ndef _sneak():\n    import workrunner.core.store\n")
    found = violations(copy)
    assert len(found) == 1 and "workrunner.core.store" in found[0]


def test_a_planted_relative_import_is_found(tmp_path: Path) -> None:
    copy = tmp_path / "law_ca"
    shutil.copytree(PACK, copy, ignore=shutil.ignore_patterns("tests", "__pycache__"))
    target = copy / "discovery" / "owed.py"
    target.write_text(target.read_text(encoding="utf-8") + "\nfrom ..runners import jobs\n")
    assert any("..runners" in v for v in violations(copy))
