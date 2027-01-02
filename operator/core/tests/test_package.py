"""The package ``core``: what its ``__init__`` files may hold, and what installing it installs.

The Broker and the ops workspace import single modules of this package and have neither Hermes nor sentry, so a
package file that imported anything would load it for them too.
"""

from __future__ import annotations

import ast
import importlib.util
import subprocess
import sys
import tomllib
from pathlib import Path

CORE = Path(__file__).resolve().parents[1]
COMPONENTS = {"recorder", "enforcer", "gatekeeper", "caretaker", "scheduler", "knowledge_base"}


def _packages() -> set[str]:
    return {p.parent.name for p in CORE.glob("*/__init__.py")}


def _not_docstring(source: str) -> list[str]:
    body = ast.parse(source).body
    if body and isinstance(body[0], ast.Expr) and isinstance(body[0].value, ast.Constant):
        body = body[1:]
    return [ast.unparse(node) for node in body]


def test_every_component_is_a_package_and_nothing_else_is() -> None:
    assert _packages() == COMPONENTS
    folders = {p.name for p in CORE.iterdir() if p.is_dir() and any(p.glob("*.py"))}
    assert folders - {"tests"} == COMPONENTS, "a folder of Python here that is not a component"


def test_no_package_file_holds_anything_but_its_docstring() -> None:
    held = {
        str(p.relative_to(CORE)): found
        for p in sorted(CORE.rglob("__init__.py"))
        if (found := _not_docstring(p.read_text(encoding="utf-8")))
    }
    assert not held, f"an __init__.py of core imports nothing and defines nothing: {held}"


def test_a_package_file_that_imports_is_seen() -> None:
    assert _not_docstring('"""Doc."""\nfrom .ledger import LedgerWriter\n') == ["from .ledger import LedgerWriter"]


def test_importing_a_component_loads_no_package_from_outside_the_standard_library() -> None:
    """In a bare interpreter (``-I -S``: no site-packages), every package imports, so none pulls anything in."""
    code = (
        f"import sys; sys.path.insert(0, {str(CORE.parent)!r}); import importlib\n"
        f"for name in {sorted(COMPONENTS)!r}: importlib.import_module('core.' + name)\n"
        "print(sorted(m for m in sys.modules if m.split('.')[0] == 'core'))"
    )
    run = subprocess.run(  # noqa: S603 - this interpreter, on a script written here
        [sys.executable, "-I", "-S", "-c", code], capture_output=True, text=True, timeout=60
    )
    assert run.returncode == 0, run.stderr
    assert ast.literal_eval(run.stdout) == ["core", *sorted(f"core.{c}" for c in COMPONENTS)]


def test_the_install_takes_every_component_without_naming_it() -> None:
    """The wheel takes files by pattern, so a new component cannot be left out of the seat's install; and it declares
    no dependency, because the image installs it with ``--no-deps``."""
    manifest = tomllib.loads((CORE / "pyproject.toml").read_text(encoding="utf-8"))
    wheel = manifest["tool"]["hatch"]["build"]["targets"]["wheel"]
    assert wheel["include"] == ["/**/*.py"]
    assert wheel["sources"] == {"": "core"}
    assert manifest["project"]["dependencies"] == []


def test_core_here_is_this_tree() -> None:
    spec = importlib.util.find_spec("core")
    assert spec is not None and spec.origin is not None
    assert Path(spec.origin).resolve() == CORE / "__init__.py", "another `core` is ahead of ours on the path"
