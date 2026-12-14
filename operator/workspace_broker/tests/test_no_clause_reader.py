"""Structure (two-read design of #4611, addendum C): the clause reader is gone, and nothing reads a negation.

What a firm's words mean (a set asked for, refused, a change, a dismissal made) is the reads' (documents/
reply_read.py, documents/sets_decided.py, order_rules ``dismissal``). The broker's first cut keeps vocabulary
only, and reads no negation (drafting_new_ask). FALSIFIER: bring back records_contract/set_clauses.py, or import a
negation reader anywhere in the broker or the law pack, and this fails.
"""

from __future__ import annotations

import ast
import importlib.util
from pathlib import Path

OPERATOR = Path(__file__).resolve().parents[2]
#: The readers of meaning that were deleted, by the name a module would import them under.
GONE = {"set_clauses", "negated", "conditional", "ordered", "asserted", "refused_clause"}


def _imports(path: Path) -> set[str]:
    tree = ast.parse(path.read_text(encoding="utf-8"))
    out: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom):
            out |= {node.module or ""} | {a.name for a in node.names}
        elif isinstance(node, ast.Import):
            out |= {a.name for a in node.names}
        elif isinstance(node, ast.Attribute) and isinstance(node.value, ast.Name) and node.value.id == "order_rules":
            out.add(node.attr)
    return {part for name in out for part in name.split(".")}


def test_the_clause_reader_does_not_exist() -> None:
    assert importlib.util.find_spec("records_contract.set_clauses") is None
    assert not (OPERATOR / "connectors" / "_contract" / "records_contract" / "set_clauses.py").exists()


def test_no_broker_or_law_pack_module_imports_a_negation_reader() -> None:
    files = [*(OPERATOR / "workspace_broker").glob("*.py"), *(OPERATOR / "packs" / "law_ca").rglob("*.py")]
    found = {str(f.relative_to(OPERATOR)): sorted(_imports(f) & GONE) for f in files if "/tests/" not in str(f)}
    assert {k: v for k, v in found.items() if v} == {}
    from workspace_broker import drafting_new_ask

    assert not hasattr(drafting_new_ask, "set_clauses")
