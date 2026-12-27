"""The request planner's party rules (records_contract.order_rules): Does, roles, typed doubts, dismissals and a
caption cut at a page break. Every name invented; no rule may depend on one (the structure tests at the end).
"""

from __future__ import annotations

import ast
import subprocess
import sys
from pathlib import Path


from records_contract import order_rules as r

PACKAGE = Path(__file__).resolve().parents[1]


# -- dismissals: read A's claim, a blind second read, and what code verifies (two-read design of #4611, section 6) --


def test_no_negation_or_promise_reader_is_left_in_the_rules() -> None:
    """Design section 6: meaning is the reads'. FALSIFIER: bring back a negator or a promise reader."""
    for gone in ("negated", "conditional", "ordered", "_NEGATOR", "_YET", "_IF", "_ORDERED", "_SAYS_FILED",
                 "_SAYS_UNFILED", "_CLAUSE", "_PART", "_account", "_says_unfiled_beside"):  # fmt: skip
        assert not hasattr(r, gone), gone


# -- structure: no rule depends on a typed-in name, matter or document --------------------------------------


def test_the_rules_hold_no_proper_name() -> None:
    """Outside docstrings and the fixed note lines, no string the rules compare against holds a capitalised
    word: every word list is the law's vocabulary, matched in lower case after normalising."""
    tree = ast.parse((PACKAGE / "records_contract" / "order_rules.py").read_text(encoding="utf-8"))
    docs = {id(n.body[0].value) for n in ast.walk(tree) if isinstance(n, (ast.Module, ast.FunctionDef, ast.ClassDef))
            and n.body and isinstance(n.body[0], ast.Expr)}  # fmt: skip
    notes = {id(n.value) for n in ast.walk(tree) if isinstance(n, ast.Assign)
             and any(isinstance(t, ast.Name) and t.id.endswith("_NOTE") for t in n.targets)}  # fmt: skip
    import re

    loud = [
        n.value for n in ast.walk(tree)
        if isinstance(n, ast.Constant) and isinstance(n.value, str) and id(n) not in docs | notes
        and re.search(r"\b(?:[A-Z][a-z]{2,}|[A-Z]{3,})\b", n.value) and n.value not in r.__all__
    ]  # fmt: skip
    assert loud == []


def test_imports_with_no_site_packages() -> None:
    code = f"import sys; sys.path.insert(0, {str(PACKAGE)!r}); import records_contract.order_rules"
    subprocess.run([sys.executable, "-I", "-S", "-c", code], check=True)  # noqa: S603 - our own interpreter, a fixed argv
