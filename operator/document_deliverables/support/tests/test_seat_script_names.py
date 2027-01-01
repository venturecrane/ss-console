"""The programs a workspace sends its seat as text say only names the seat has.

No import check and no type check sees inside them, and the Operator's image hears no name from before: a chronology's
facts program asked its seat ``medchron_job_`` + ``status`` after every other call said today's name.
"""

from __future__ import annotations

import ast
import importlib
import pkgutil

import pytest
from workspace_broker import verbs

from document_deliverables import support

#: The seat's own packages: what its programs import from anywhere else is the library's business.
OURS = ("tasks", "workspace_broker", "records_contract")


def _scripts() -> dict[str, ast.Module]:
    """Each program a module here sends, as it is sent."""
    out = {}
    for found in pkgutil.iter_modules(support.__path__):
        if not found.ispkg:
            module = importlib.import_module(f"{support.__name__}.{found.name}")
            said = {k: v for k, v in vars(module).items() if k.endswith("SCRIPT") and isinstance(v, str)}
            out.update({f"{found.name}.{name}": ast.parse(text) for name, text in said.items()})
    return out


SCRIPTS = _scripts()


def _imported(script: ast.Module) -> list[tuple[str, str]]:
    """Each module of ours it imports, and each name it takes from one ("" for the module alone)."""
    nodes = list(ast.walk(script))
    whole = [(a.name, "") for n in nodes if isinstance(n, ast.Import) for a in n.names]
    taken = [(str(n.module), a.name) for n in nodes if isinstance(n, ast.ImportFrom) for a in n.names]
    return [(module, name) for module, name in whole + taken if module.split(".")[0] in OURS]


def _asked(script: ast.Module) -> set[str]:
    """Each act it asks the broker for by name."""
    pairs = [(k, v) for n in ast.walk(script) if isinstance(n, ast.Dict) for k, v in zip(n.keys, n.values)]
    return {
        str(v.value)
        for k, v in pairs
        if isinstance(k, ast.Constant) and k.value == "action" and isinstance(v, ast.Constant)
    }


def test_the_programs_are_found() -> None:
    assert _asked(SCRIPTS["seat_chron.FACTS_SCRIPT"]) and sum(bool(_imported(s)) for s in SCRIPTS.values()) >= 5


@pytest.mark.parametrize("name", sorted(SCRIPTS))
def test_a_program_sent_to_the_seat_says_only_names_it_has(name: str) -> None:
    assert _asked(SCRIPTS[name]) <= set(verbs.TABLE)
    for module, taken in _imported(SCRIPTS[name]):
        if taken and not hasattr(importlib.import_module(module), taken):
            importlib.import_module(f"{module}.{taken}")
        importlib.import_module(module)
