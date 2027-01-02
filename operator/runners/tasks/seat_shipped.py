"""What of ``document_deliverables`` and ``packs`` a seat is shipped: the folders the ``tasks`` package imports from, worked out
here and written nowhere else.

A seat installs one wheel of ours that holds the task runner (``pyproject.toml`` beside this file). It also carries each
folder found here, and no other: not the agents' pages, not the folders only a firm's ops workspace runs. Read by the
wheel's own build (``hatch_build.py``), by each kind's fingerprint (``bin/lib/work_kind_fingerprints.py``), by the bundle's
publish (``scripts/ci-publish-bundle.sh``) and by the test that holds all of it (``bin/tests/test_seat_shipped.py``).

    python3 operator/runners/tasks/seat_shipped.py [<operator folder>]      each file shipped, one a line

THE WALK starts at every module of ``tasks``, run or not, and follows an import anywhere in a file, one inside a function
too, and a module's whole name kept as text (``import_module("..."), run_module("...")``, the word after ``-m``). From
there it goes on through each module of the two packages it reaches, and through the ``__init__`` of every package above it.

WHAT IS SHIPPED for a module reached: its folder, whole, with any folder below it that holds no code (a form, a table read by
path); for a module at the top of its package, that file alone. A folder below that holds code is shipped when it is
itself reached. Never a test.

Stdlib only: the wheel's build and CI's host run it with no package of ours installed.
"""

from __future__ import annotations

import ast
import re
import sys
from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path

#: The package every walk starts from, and the two it may reach, each at the top of the operator folder.
RUNNER = "tasks"
RUNNER_AT = "runners/tasks/tasks"
SHIPPED = ("document_deliverables", "packs")
#: An import only a firm's ops workspace ever runs: made inside a function, behind a setting no seat has
#: (``TASKS_MODEL_CLIENT=wrapper``). It is not followed, so the folder it names is not shipped for it.
WORKSPACE_ONLY = {("document_deliverables.matter_file.paid.session", "document_deliverables.support.wrapper_api")}
#: Never shipped, whatever folder they lie in.
LEFT_OUT = frozenset(
    {"tests", "__pycache__", ".pytest_cache", ".ruff_cache", ".mypy_cache", ".venv", "node_modules", "build", "dist"}
)
_NAMED = re.compile(rf"(?:{'|'.join((RUNNER, *SHIPPED))})(?:\.[A-Za-z_]\w*)+")


def resolve_from(name: str, is_pkg: bool, node: ast.ImportFrom) -> str:
    """The full name of what ``from ... import`` in the module ``name`` imports from."""
    if not node.level:
        return node.module or ""
    base = name.split(".") if is_pkg else name.split(".")[:-1]
    base = base[: len(base) - (node.level - 1)]
    return ".".join([*base, *([node.module] if node.module else [])])


def _types_only(node: ast.AST) -> bool:
    return isinstance(node, ast.If) and ast.unparse(node.test) in ("TYPE_CHECKING", "typing.TYPE_CHECKING")


@lru_cache(maxsize=4096)
def _imports(source: str, name: str, is_pkg: bool) -> frozenset[tuple[str, str]]:
    """(module, a name taken from it or "") for each import of one file; what only a type check reads is passed over."""
    out: set[tuple[str, str]] = set()
    todo: list[ast.AST] = [ast.parse(source)]
    while todo:
        node = todo.pop()
        if isinstance(node, ast.If) and _types_only(node):
            todo.extend(node.orelse)
            continue
        if isinstance(node, ast.Import):
            out.update((a.name, "") for a in node.names)
        elif isinstance(node, ast.ImportFrom):
            base = resolve_from(name, is_pkg, node)
            out.update((base, a.name) for a in node.names)
        elif isinstance(node, ast.Constant) and isinstance(node.value, str) and _NAMED.fullmatch(node.value):
            out.add((node.value, "?"))
        todo.extend(ast.iter_child_nodes(node))
    return frozenset(out)


@lru_cache(maxsize=4096)
def _bound(source: str) -> frozenset[str]:
    """Every name a package's ``__init__`` gives a value anywhere; a ``__getattr__`` of its own may answer to any."""
    out: set[str] = set()
    for node in ast.walk(ast.parse(source)):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            out.add(node.name)
        elif isinstance(node, ast.Name) and isinstance(node.ctx, ast.Store):
            out.add(node.id)
        elif isinstance(node, ast.alias):
            out.add((node.asname or node.name).split(".")[0])
    return frozenset(out)


def _not_there(module: str, taken: str, index: dict[str, Path]) -> bool:
    """Whether ``from module import taken`` would fail: no such module, or a package that holds no such name. A module
    moved with its ``from . import x`` as it was asks its new folder for what stayed in the old one."""
    if f"{module}.{taken}" in index:
        return False
    at = index.get(module)
    if at is None:
        return True
    if at.name != "__init__.py" or taken in ("", "*") or taken.startswith("__"):
        return False
    names = _bound(at.read_text(encoding="utf-8"))
    return not {taken, "__getattr__", "*"} & names


def _name_of(package: str, root: Path, file: Path) -> str:
    parts = (package, *file.relative_to(root).with_suffix("").parts)
    return ".".join(parts[:-1] if parts[-1] == "__init__" else parts)


def modules_of(operator: Path, package: str) -> dict[str, Path]:
    """Dotted name -> file, for each module of ``package`` that is no test."""
    root = operator / (RUNNER_AT if package == RUNNER else package)
    files = (p for p in root.rglob("*.py") if not LEFT_OUT & set(p.relative_to(root).parts))
    return {_name_of(package, root, p): p for p in sorted(files)}


@dataclass
class Seat:
    """What the walk found."""

    operator: Path
    #: Each module of ``document_deliverables`` and ``packs`` the walk reached: its file, by its name.
    reached: dict[str, Path] = field(default_factory=dict)
    #: The ones of ``reached`` that only hold a module that was reached: their ``__init__`` ships, not their folder.
    above: set[str] = field(default_factory=set)
    #: (the module that imports, what it imports) for each import of every module that runs on a seat.
    edges: set[tuple[str, str]] = field(default_factory=set)
    #: The same, for an import of a module of the two packages that is not there.
    missing: set[tuple[str, str]] = field(default_factory=set)
    #: Every file shipped, by its path from the operator folder.
    files: list[str] = field(default_factory=list)


def _above(name: str) -> list[str]:
    parts = name.split(".")
    return [".".join(parts[:i]) for i in range(1, len(parts))]


def _targets(seat: Seat, name: str, file: Path, index: dict[str, Path]) -> set[str]:
    """The modules of the two packages ``name`` imports, and every import of it noted."""
    out: set[str] = set()
    for module, taken in _imports(file.read_text(encoding="utf-8"), name, file.name == "__init__.py"):
        if (name, module) in WORKSPACE_ONLY:
            continue
        if taken != "?":
            seat.edges.add((name, module))
        if module.split(".")[0] not in SHIPPED:
            continue
        if taken != "?" and _not_there(module, taken, index):
            seat.missing.add((name, f"{module}.{taken}" if module in index else module))
        out |= {m for m in (module, f"{module}.{taken}") if m in index}
    return out


def walk(operator: Path) -> Seat:
    """What the ``tasks`` of this operator folder needs of the two packages on a seat."""
    seat = Seat(operator)
    index = {name: at for package in SHIPPED for name, at in modules_of(operator, package).items()}
    asked: set[str] = set()
    todo = list(modules_of(operator, RUNNER).items())
    while todo:
        name, file = todo.pop()
        for target in _targets(seat, name, file, index):
            asked.add(target)
            for one in (target, *_above(target)):
                if one in index and one not in seat.reached:
                    seat.reached[one] = index[one]
                    todo.append((one, index[one]))
    seat.above = set(seat.reached) - asked
    seat.files = sorted(f.relative_to(operator).as_posix() for f in _files(seat))
    return seat


def _files(seat: Seat) -> set[Path]:
    out: set[Path] = set()
    for name, file in seat.reached.items():
        out.add(file)
        if name not in seat.above and file.parent not in [seat.operator / top for top in SHIPPED]:
            out |= _whole(file.parent)
    return out


def _whole(folder: Path, *, below: bool = False) -> set[Path]:
    """The files of a folder, and of each folder below it that holds no code."""
    if below and any(p for p in folder.rglob("*.py") if not LEFT_OUT & set(p.relative_to(folder).parts)):
        return set()
    out: set[Path] = set()
    for p in folder.iterdir():
        if p.name in LEFT_OUT or p.suffix in (".pyc", ".pyo"):
            continue
        out |= _whole(p, below=True) if p.is_dir() else {p}
    return out


def folders(files: list[str]) -> list[str]:
    """The folders the shipped ``files`` lie in."""
    return sorted({f.rpartition("/")[0] for f in files})


def main(argv: list[str]) -> int:
    operator = Path(argv[0]) if argv else Path(__file__).resolve().parents[2]
    seat = walk(operator)
    if seat.missing:
        for name, module in sorted(seat.missing):
            print(f"{name} imports {module}, which is not in {operator}", file=sys.stderr)
        return 1
    if seat.files:
        print("\n".join(seat.files))
    else:
        print(
            f"nothing of {' or '.join(SHIPPED)} is shipped: no module of {RUNNER} imports it on a seat", file=sys.stderr
        )
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
