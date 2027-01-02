"""A moved module's old name is the same module, and its old file holds nothing else.

A module that moves to its component's home leaves a POINTER at its old path
(docs/plans/product-definition/designs/stage-2-plan.md, decision 3), in one form:

    if __name__ == "__main__":
        import runpy
        runpy.run_module("<home>", run_name="__main__")
    else:
        import importlib
        import sys
        sys.modules[__name__] = importlib.import_module("<home>")

with at most a docstring above it. Imported, the old name IS the home module, so a patch, an ``isinstance`` and a
``__subclasses__()`` through either name see one set of objects; run with ``-m``, it is the home's program.

- Every file that aliases itself has exactly that form, and its home is a real module that is not itself a pointer.
- A file that only re-imports another module's names is not a pointer and may not stand in for one: a patch through
  the old name would not reach the home.
- A package's ``__init__.py`` is never one: Python would load each submodule again under the old name. An old
  folder's ``__init__`` re-imports names, and each is the home's own object.
- No home works out a path by climbing two or more folders up from ``__file__``, however it is written: from a new
  folder it would look elsewhere.
- The image's check of the Core package (``operator/templates/Dockerfile``) names every moved module of the overlay.
- pyright does not follow the alias, so a pointer in a folder it checks has a ``.pyi`` beside it, in one form too:
  the home's public names, and ``Any`` for the private ones. ``bin/pyright-ratchet.py`` is what asks for it.

Names are imported in a child process. A module whose third-party package this venv lacks cannot be imported here
by either name; its pointer's form is still held, and ``_import_pairs`` refuses a failure of any other kind.
"""

from __future__ import annotations

import ast
import json
import os
import re
import shlex
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path

import pytest

OPERATOR = Path(__file__).resolve().parents[2]
#: Where an importable name of this tree can start, longest first: the folder a file's dotted name is counted from.
ROOTS = ("hermes-smd-overlay", "runners/tasks", "connectors/smokeball", "connectors/_sdk", "connectors/_contract", ".")
SKIPPED = {".venv", "build", "__pycache__", "node_modules", ".rendered", "tests", "tests_e2e"}
#: The one file that gave another module's names before any module moved, and is not a moved module's old place.
GAVE_NAMES_BEFORE = {"runners/tasks/tasks/drafting/revise/xmlproof.py"}

FORM = """
if __name__ == "__main__":
    import runpy
    runpy.run_module({home!r}, run_name="__main__")
else:
    import importlib
    import sys
    sys.modules[__name__] = importlib.import_module({home!r})
"""
STUB = """
from typing import Any
from {home} import *
def __getattr__(name: str) -> Any: ...
"""


@dataclass(frozen=True)
class Pointer:
    path: Path
    old: str
    home: str


def _without_docstring(tree: ast.Module) -> list[ast.stmt]:
    body = tree.body
    if body and isinstance(body[0], ast.Expr) and isinstance(body[0].value, ast.Constant):
        return body[1:]
    return body


def _shape(body: list[ast.stmt]) -> list[str]:
    """The statements, with the order and grouping of plain imports set aside."""

    def block(stmts: list[ast.stmt]) -> list[str]:
        names = sorted(a.name for s in stmts if isinstance(s, ast.Import) for a in s.names if a.asname is None)
        rest = [s for s in stmts if not (isinstance(s, ast.Import) and all(a.asname is None for a in s.names))]
        return [f"import {n}" for n in names] + [ast.dump(s) for s in rest]

    out: list[str] = []
    for stmt in body:
        if isinstance(stmt, ast.If):
            out += [ast.dump(stmt.test), *block(stmt.body), "else", *block(stmt.orelse)]
        else:
            out.append(ast.dump(stmt))
    return out


def _aliases_itself(tree: ast.Module) -> bool:
    """Whether the file assigns ``sys.modules[__name__]`` anywhere."""
    return any(
        isinstance(target, ast.Subscript)
        and ast.unparse(target.value).endswith("modules")
        and ast.unparse(target.slice) == "__name__"
        for node in ast.walk(tree)
        if isinstance(node, ast.Assign)
        for target in node.targets
    )


def _only_reimports(tree: ast.Module) -> bool:
    """Whether the file is nothing but ``from <one module> import ...``."""
    body = [
        s
        for s in _without_docstring(tree)
        if not (isinstance(s, ast.ImportFrom) and s.module == "__future__")
        and not (isinstance(s, ast.Assign) and ast.unparse(s.targets[0]) == "__all__")
    ]
    return (
        bool(body)
        and all(isinstance(s, ast.ImportFrom) and s.module for s in body)
        and len({(s.level, s.module) for s in body if isinstance(s, ast.ImportFrom)}) == 1
    )


def _home_named(tree: ast.Module) -> str:
    named = {
        node.args[0].value
        for node in ast.walk(tree)
        if isinstance(node, ast.Call)
        and ast.unparse(node.func) in {"importlib.import_module", "runpy.run_module"}
        and node.args
        and isinstance(node.args[0], ast.Constant)
        and isinstance(node.args[0].value, str)
    }
    return named.pop() if len(named) == 1 else ""


def _root_of(path: Path, operator: Path) -> Path:
    return next(operator / r for r in ROOTS if path.is_relative_to(operator / r))


def _dotted(path: Path, operator: Path) -> str:
    parts = path.relative_to(_root_of(path, operator)).with_suffix("").parts
    return ".".join(parts[:-1] if parts[-1] == "__init__" else parts)


def _file_of(name: str, operator: Path) -> Path | None:
    for root in ROOTS:
        base = operator / root / Path(*name.split("."))
        for candidate in (base.with_name(base.name + ".py"), base / "__init__.py"):
            if candidate.is_file():
                return candidate
    return None


def _sources(operator: Path) -> list[Path]:
    found: list[Path] = []
    for folder, names, files in os.walk(operator):
        names[:] = sorted(n for n in names if n not in SKIPPED)
        found += [Path(folder) / f for f in sorted(files) if f.endswith(".py")]
    return found


def pointers_and_faults(operator: Path) -> tuple[list[Pointer], list[str]]:
    """Every pointer in the tree, and everything wrong with one that can be read from the files."""
    pointers: list[Pointer] = []
    faults: list[str] = []
    for path in _sources(operator):
        text = path.read_text(encoding="utf-8")
        tree = ast.parse(text)
        rel = path.relative_to(operator).as_posix()
        if not _aliases_itself(tree):
            if path.name != "__init__.py" and rel not in GAVE_NAMES_BEFORE and _only_reimports(tree):
                faults.append(f"{rel}: only re-imports another module's names; a moved module leaves the pointer form")
            continue
        if path.name == "__init__.py":
            faults.append(f"{rel}: a package's __init__ is never a pointer")
            continue
        home = _home_named(tree)
        if not home or _shape(_without_docstring(tree)) != _shape(ast.parse(FORM.format(home=home)).body):
            faults.append(f"{rel}: holds something other than the one pointer form")
            continue
        pointers.append(Pointer(path, _dotted(path, operator), home))
        faults += [f"{rel}: {why}" for why in _home_faults(home, operator)]
        stub = path.with_suffix(".pyi")
        if stub.exists() and ast.dump(ast.parse(stub.read_text(encoding="utf-8"))) != ast.dump(
            ast.parse(STUB.format(home=home))
        ):
            faults.append(f"{rel}i: holds something other than the one stub form")
    return pointers, faults


def _home_faults(home: str, operator: Path) -> list[str]:
    path = _file_of(home, operator)
    if path is None:
        return [f"its home {home} is not in the tree"]
    if path.name == "__init__.py":
        return [f"its home {home} is a package, not a module"]
    tree = ast.parse(path.read_text(encoding="utf-8"))
    faults = [f"its home {home} is itself a pointer"] if _aliases_itself(tree) else []
    reads_file = any(isinstance(n, ast.Name) and n.id == "__file__" for n in ast.walk(tree))
    counts_up = any(
        isinstance(n, ast.Subscript) and isinstance(n.value, ast.Attribute) and n.value.attr == "parents"
        for n in ast.walk(tree)
    )
    if reads_file and (counts_up or _climbs_from_file(tree)):
        faults.append(f"its home {home} counts folders up from __file__")
    return faults


def _climbs_from_file(tree: ast.Module) -> bool:
    """Whether any path built from ``__file__`` climbs two or more levels: ``.parent.parent``, ``dirname(dirname())``,
    ``".."`` joined on, in one expression or through names the module gives its steps. A name is read the same
    wherever it is used, so one name for two things can be flagged and none is missed."""
    levels: dict[str, int] = {"__file__": 0}

    def ups(node: ast.expr) -> int:
        return sum(
            n.value.split("/").count("..")
            for n in ast.walk(node)
            if isinstance(n, ast.Constant) and isinstance(n.value, str)
        )

    def climbed(node: ast.AST) -> int | None:
        """How far above ``__file__`` this is, or None where it is not built from it."""
        if isinstance(node, ast.Name):
            return levels.get(node.id)
        if isinstance(node, ast.Attribute):
            base = climbed(node.value)
            return None if base is None else base + {"parent": 1, "parents": 2}.get(node.attr, 0)
        if isinstance(node, ast.Call):
            given = [*node.args, *(k.value for k in node.keywords)]
            found = [n for n in map(climbed, [node.func, *given]) if n is not None]
            if not found:
                return None
            by_name = ast.unparse(node.func).rsplit(".", 1)[-1] == "dirname"
            return max(found) + by_name + sum(ups(g) for g in given if climbed(g) is None)
        if isinstance(node, ast.BinOp):
            sides = [(side, climbed(side)) for side in (node.left, node.right)]
            found = [n for _, n in sides if n is not None]
            return max(found) + sum(ups(side) for side, n in sides if n is None) if found else None
        found = [n for n in map(climbed, ast.iter_child_nodes(node)) if n is not None]
        return max(found) if found else None

    steps = [
        (name.id, node.value)
        for node in ast.walk(tree)
        if isinstance(node, (ast.Assign, ast.AnnAssign, ast.NamedExpr)) and node.value is not None
        for target in (node.targets if isinstance(node, ast.Assign) else [node.target])
        for name in ast.walk(target)
        if isinstance(name, ast.Name) and isinstance(name.ctx, ast.Store)
    ]
    moving = True
    while moving:
        moving = False
        for name, value in steps:
            far = climbed(value)
            if far is not None and min(far, 2) > levels.get(name, -1):
                levels[name], moving = min(far, 2), True
    return any((climbed(n) or 0) >= 2 for n in ast.walk(tree) if isinstance(n, ast.expr))


def image_check_faults(dockerfile: str, operator: Path, pointers: list[Pointer]) -> list[str]:
    """Each moved module of the overlay that the image's check of the Core package does not name with its home, and
    each it names that is not one. Only the image can show that a home loads in Hermes' own python."""
    text = re.sub(r"\\\n", "", "\n".join(ln for ln in dockerfile.splitlines() if not ln.lstrip().startswith("#")))
    checks = [ln for ln in text.splitlines() if ln.startswith("RUN ") and "moved = {" in ln]
    if len(checks) != 1:
        return [f"the image has {len(checks)} checks of moved modules, not one"]
    program = ast.parse(shlex.split(checks[0])[-1])
    named = next(
        ast.literal_eval(n.value)
        for n in program.body
        if isinstance(n, ast.Assign) and ast.unparse(n.targets[0]) == "moved"
    )
    moved = {p.old: p.home for p in pointers if p.path.is_relative_to(operator / "hermes-smd-overlay")}
    return [f"{old}: the image's check does not name it and {home}" for old, home in moved.items() - named.items()] + [
        f"{old}: the image's check names it, and it is no pointer to {home}"
        for old, home in named.items() - moved.items()
    ]


def old_package_names(operator: Path, pointers: list[Pointer]) -> list[tuple[str, str, str, str]]:
    """(old package, the name it gives, the module it takes it from, that module's own name) for every ``from``
    import in the ``__init__`` of a folder that holds a pointer."""
    out: list[tuple[str, str, str, str]] = []
    for folder in sorted({p.path.parent for p in pointers}):
        init = folder / "__init__.py"
        package = _dotted(init, operator)
        if not init.is_file() or not package:  # a root of the path is no package, whatever file it holds
            continue
        for node in _without_docstring(ast.parse(init.read_text(encoding="utf-8"))):
            if not isinstance(node, ast.ImportFrom) or node.module == "__future__":
                continue
            base = package.split(".")[: len(package.split(".")) - node.level + 1] if node.level else []
            source = ".".join([*base, *([node.module] if node.module else [])])
            out += [(package, a.asname or a.name, source, a.name) for a in node.names]
    return out


CHILD = """
import importlib, json, sys
pairs, names = json.loads(sys.argv[1])
def load(name):
    try:
        return importlib.import_module(name), ""
    except ModuleNotFoundError as exc:
        return None, exc.name or ""
out = []
for old, home in pairs:
    # The old name first: a pointer has to bring its home in by itself.
    (a, lacks), (b, _) = load(old), load(home)
    out.append([old, "lacks:" + lacks if a is None or b is None else
        "" if a is b and sys.modules[old] is sys.modules[home] else "two modules"])
for package, name, source, source_name in names:
    (a, lacks), (b, _) = load(package), load(source)
    out.append([package + ":" + name, "lacks:" + lacks if a is None or b is None else
        "" if getattr(a, name) is getattr(b, source_name) else "two objects"])
print(json.dumps(out))
"""


def _env(operator: Path, home: Path) -> dict[str, str]:
    """Nothing of this shell's: a program run here has no key, no seat and no folder of ours to write in."""
    path = os.pathsep.join(str(operator / r) for r in reversed(ROOTS))
    return {"PATH": "/usr/bin:/bin", "HOME": str(home), "PYTHONPATH": path, "PYTHONDONTWRITEBYTECODE": "1"}


def _import_pairs(
    operator: Path, home: Path, pairs: list[tuple[str, str]], names: list[tuple[str, str, str, str]]
) -> tuple[list[str], list[str]]:
    """(what is wrong, what this venv has no package for)."""
    run = subprocess.run(  # noqa: S603 - this interpreter, on a script written here
        [sys.executable, "-c", CHILD, json.dumps([pairs, names])],
        capture_output=True,
        text=True,
        timeout=300,
        env=_env(operator, home),
        cwd=home,
    )
    assert run.returncode == 0, run.stderr[-3000:]
    wrong, lacking = [], []
    for name, said in json.loads(run.stdout):
        missing = said.removeprefix("lacks:") if said.startswith("lacks:") else None
        if missing is None:
            wrong += [f"{name}: {said}"] if said else []
        elif not missing or _ours(missing, operator):
            wrong.append(f"{name}: cannot be imported ({missing or 'no name given'})")
        else:
            lacking.append(f"{name} ({missing})")
    return wrong, lacking


def _ours(name: str, operator: Path) -> bool:
    top = name.split(".")[0]
    return any((operator / r / top).is_dir() or (operator / r / f"{top}.py").is_file() for r in ROOTS)


def _ending(operator: Path, home: Path, name: str, words: tuple[str, ...]) -> tuple[int, str, str]:
    """How ``python -m <name> --help`` ends, with either module's name and file name written the same."""
    run = subprocess.run(  # noqa: S603 - this interpreter, a module of this tree, no credential in its environment
        [sys.executable, "-m", name, "--help"],
        capture_output=True,
        text=True,
        timeout=120,
        stdin=subprocess.DEVNULL,
        env=_env(operator, home),
        cwd=home,
    )

    def plain(said: str) -> str:
        for word in words:
            said = re.sub(rf"(?<![\w.]){re.escape(word)}(\.py)?(?![\w.])", "<it>", said)
        return " ".join(said.split())

    # runpy warns when the old folder's __init__ already loaded the home it then runs; it runs the same either way.
    last = [ln for ln in run.stderr.strip().splitlines() if not ln.startswith("<frozen runpy>")][-1:] or [""]
    return run.returncode, plain(run.stdout), plain(last[0])


def _run_faults(operator: Path, home: Path, pointers: list[Pointer]) -> list[str]:
    """A module with no entry of its own ends the same by being imported, so only the programs are run."""
    faults = []
    for p in pointers:
        source = _file_of(p.home, operator)
        if source is None or "__main__" not in source.read_text(encoding="utf-8"):
            continue
        words = (p.old, p.home, p.path.stem, source.stem)
        was, now = (_ending(operator, home, name, words) for name in (p.old, p.home))
        if was != now:
            faults.append(f"python -m {p.old} ends {was}, python -m {p.home} ends {now}")
    return faults


# -- the tree ----------------------------------------------------------------------------------------------------


@pytest.fixture(scope="module")
def tree() -> tuple[list[Pointer], list[str]]:
    return pointers_and_faults(OPERATOR)


def test_every_pointer_has_the_one_form_and_a_home(tree: tuple[list[Pointer], list[str]]) -> None:
    pointers, faults = tree
    assert not faults, "\n".join(faults)
    assert pointers, "no pointer found: this test reads nothing, and goes with the last of them"


def test_every_old_name_is_its_home(tree: tuple[list[Pointer], list[str]], tmp_path: Path) -> None:
    pointers, _ = tree
    wrong, lacking = _import_pairs(
        OPERATOR, tmp_path, [(p.old, p.home) for p in pointers], old_package_names(OPERATOR, pointers)
    )
    assert not wrong, "\n".join(wrong)
    assert len(lacking) < len(pointers), f"not one pair could be imported here: {lacking}"


def test_every_old_program_ends_as_its_home_does(tree: tuple[list[Pointer], list[str]], tmp_path: Path) -> None:
    faults = _run_faults(OPERATOR, tmp_path, tree[0])
    assert not faults, "\n".join(faults)


def test_the_image_checks_every_moved_module_of_the_overlay(tree: tuple[list[Pointer], list[str]]) -> None:
    """MUTATION: leave a moved module out of ``moved`` in the Dockerfile, or leave one there whose pointer is gone."""
    dockerfile = (OPERATOR / "templates" / "Dockerfile").read_text(encoding="utf-8")
    pointers, _ = tree
    assert not (faults := image_check_faults(dockerfile, OPERATOR, pointers)), "\n".join(faults)
    planted = Pointer(OPERATOR / "hermes-smd-overlay/shared/planted.py", "shared.planted", "core.recorder.planted")
    assert image_check_faults(dockerfile, OPERATOR, [*pointers, planted]) == [
        "shared.planted: the image's check does not name it and core.recorder.planted"
    ]
    gone = [p for p in pointers if p.old != "shared.audit_client"]
    assert len(image_check_faults(dockerfile, OPERATOR, gone)) == 1
    assert image_check_faults("FROM x\n", OPERATOR, pointers) == ["the image has 0 checks of moved modules, not one"]


# -- the test itself: a small tree with each fault planted ----------------------------------------------------------


def _pointer_text(home: str) -> str:
    return f'"""Moved."""\n{FORM.format(home=home)}'


PROGRAM = (
    "import argparse\n\nclass Thing: ...\n\n\ndef _private(): ...\n\n\n"
    'def main():\n    argparse.ArgumentParser(description="Does it.").parse_args()\n\n\n'
    'if __name__ == "__main__":\n    main()\n'
)


@pytest.fixture
def small(tmp_path: Path) -> Path:
    operator = tmp_path / "operator"
    for rel, text in {
        "core/__init__.py": "",
        "core/recorder/__init__.py": "",
        "core/recorder/book.py": PROGRAM,
        "old/__init__.py": '"""Old."""\nfrom core.recorder.book import Thing\n',
        "old/ledger.py": _pointer_text("core.recorder.book"),
    }.items():
        path = operator / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
    return operator


def _all_faults(operator: Path) -> list[str]:
    home = operator.parent
    pointers, faults = pointers_and_faults(operator)
    if not faults:
        faults, _ = _import_pairs(
            operator, home, [(p.old, p.home) for p in pointers], old_package_names(operator, pointers)
        )
    return faults or _run_faults(operator, home, pointers)


def test_the_small_tree_is_clean(small: Path) -> None:
    assert _all_faults(small) == []
    pointers, _ = pointers_and_faults(small)
    assert [(p.old, p.home) for p in pointers] == [("old.ledger", "core.recorder.book")]
    assert old_package_names(small, pointers) == [("old", "Thing", "core.recorder.book", "Thing")]
    code, said, _ = _ending(small, small.parent, "old.ledger", ("old.ledger", "core.recorder.book", "ledger", "book"))
    assert code == 0 and "Does it." in said, "the program was not run"


@pytest.mark.parametrize(
    ("rel", "text", "said"),
    [
        ("old/ledger.py", _pointer_text("core.recorder.book") + "\nEXTRA = 1\n", "other than the one pointer form"),
        (
            "old/ledger.py",
            "import importlib\nimport sys\nsys.modules[__name__] = importlib.import_module('core.recorder.book')\n",
            "other than the one pointer form",
        ),
        ("old/ledger.py", "from core.recorder.book import *\n", "only re-imports"),
        ("old/ledger.py", '"""Moved."""\nfrom core.recorder.book import Thing, _private\n', "only re-imports"),
        ("old/__init__.py", _pointer_text("core.recorder"), "never a pointer"),
        ("old/ledger.py", _pointer_text("core.recorder.gone"), "is not in the tree"),
        ("old/ledger.py", _pointer_text("core.recorder"), "is a package"),
        ("core/recorder/book.py", _pointer_text("core.recorder.book"), "is itself a pointer"),
        (
            "core/recorder/book.py",
            PROGRAM + "from pathlib import Path\nROOT = Path(__file__).resolve().parents[2]\n",
            "counts folders up",
        ),
        ("old/ledger.pyi", "from core.recorder.book import *\n", "the one stub form"),
        ("old/__init__.py", "class Thing: ...\nfrom core.recorder.book import main as Thing2\nThing2 = 1\n", "objects"),
        ("core/recorder/book.py", PROGRAM + "import core.recorder.nowhere\n", "cannot be imported"),
        (
            "core/recorder/book.py",
            PROGRAM.replace("main():\n", "main():\n    import sys\n    sys.exit(len(sys.argv[0]))\n", 1),
            "python -m old.ledger ends",
        ),
    ],
)
def test_a_planted_fault_is_seen(small: Path, rel: str, text: str, said: str) -> None:
    (small / rel).write_text(text, encoding="utf-8")
    faults = _all_faults(small)
    assert any(said in f for f in faults), faults


@pytest.mark.parametrize(
    ("climb", "seen"),
    [
        ("ROOT = Path(__file__).resolve().parent.parent", True),
        ("ROOT = Path(__file__).parents[2]", True),
        ("HERE = Path(__file__).parent\nROOT = HERE.parent", True),
        ("def root():\n    here = Path(__file__).resolve()\n    up = here.parent\n    return up.parent / 'x'", True),
        ("ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))", True),
        ("ROOT = os.path.join(os.path.dirname(__file__), '..', 'contracts')", True),
        ("ROOT = Path(__file__).parent / '../contracts'", True),
        ("ROOT = Path(__file__).parent.joinpath('..')", True),
        ("ROOT = next(p for p in Path(__file__).parents if (p / 'x').exists())", True),
        ("HERE = Path(__file__).resolve().parent\nDATA = HERE / 'table.json'", False),
        ("HERE = os.path.dirname(os.path.abspath(__file__))", False),
        ("HERE = Path(__file__).parent\nOTHER = Path('/opt/data/x').parent.parent", False),
    ],
)
def test_a_climb_from_the_file_is_seen_however_it_is_written(small: Path, climb: str, seen: bool) -> None:
    (small / "core/recorder/book.py").write_text(f"import os\nfrom pathlib import Path\n{climb}\n{PROGRAM}", "utf-8")
    _, faults = pointers_and_faults(small)
    assert ["counts folders up" in f for f in faults] == ([True] if seen else []), faults
