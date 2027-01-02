"""Each kind's fingerprint: what in a tasks bundle shapes that kind's saved
stage outputs and its resume path, hashed, so a release may pause a running task
and resume it on the new bundle only when its own kind's fingerprint is unchanged.

Computed BY EXCLUSION, so a doubt reads as "changed" (the task waits). A kind's
hash covers every file the task runner package ships (``operator/runners/tasks/
tasks/**``), except the parts of OTHER kinds' units that nothing the kind of work runs
imports, plus the files every kind's venv and seat access are built from
(``SHARED_FILES``, ``SHARED_TREES``), plus the kind's own block of
``operator/contracts/work-kinds.yaml``.

The same wheel carries what the task runner imports of ``document_deliverables`` and
``packs`` (``runners/tasks/seat_shipped.py`` says which files). They are hashed the
same way: a shipped file is in every kind's hash, except in another kind's unit.

A kind-owned unit is ``tasks/<kind>/``, ``tasks/<kind>_work_kind.py`` and
``document_deliverables/kinds/<kind>/`` (``KIND_FOLDER`` where the folder has another
name) for a kind of work of the kind table; every other file of the package is shared and always hashed, as
are all of the kind's own units. Another kind's unit is left out whole when the
kind of work runs none of its modules; when it runs some, every non-Python file of the
unit and each module it runs are hashed, and only the modules it never runs are
left out. (Whole-unit inclusion was the first rule: every child's ``jobs.
__main__`` builds its argparse tree through ``library_setup.stock``, which
imports ``drafting.firm`` at module level, so 88 of 95 drafting commits of
2026-11 would have kept a chronology from resuming; module grain, 61. It keeps
the same guarantee: a module no walk reaches never executes in that kind of work.)

What the kind X runs is a static import walk (ast) from X's roots: X's daemon
module (``tasks.work_kind_modules._module``'s branch for X) and the child entry
``tasks.__main__``. Dispatch points are walked for X alone, because the code
selects one branch per kind of work: ``tasks.work_kind_modules._module`` (each branch is a kind's
root), the argparse handlers (``<p> = sub.add_parser("<cmd>")`` with
``<p>.set_defaults(fn=<handler>)``: a handler is walked only when ``<cmd>`` is
the subcommand X's child runs, the last word of X's ``*runner_cmd()``), and the
top-level functions only the other subcommands' handlers name (``_dead``). Every
other body is walked, function-local imports included. A string import with a
literal name resolves to it; any other (``importlib.import_module(x)``) resolves
to every ``tasks.*`` string its module holds, and when there is none, or a module
outside ``FILE_LOADERS`` loads a file by path, the walk is unresolved and the
kind of work hashes the whole package.

Stdlib only: ``scripts/ci-publish-bundle.sh`` runs it with the CI host's python3:

    python3 operator/bin/lib/work_kind_fingerprints.py --repo . --out kind-fingerprints.json
    python3 operator/bin/lib/work_kind_fingerprints.py --repo . --table
"""

from __future__ import annotations

import argparse
import ast
import hashlib
import importlib.util
import json
import re
import sys
from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path
from typing import Any

PKG = "operator/runners/tasks/tasks"
#: The file the bundle carries at its root (tasks.work_kind_fingerprint reads it).
OUTPUT_NAME = "kind-fingerprints.json"
WORK_KIND_TABLE = "operator/contracts/work-kinds.yaml"
#: Files every kind's task runs on: the venv's pins and build, the runner's
#: package metadata, the pricing table the bundle copies in.
SHARED_FILES = (
    "operator/requirements/jobs.txt",
    "operator/requirements/connector-smokeball.txt",
    "operator/runners/tasks/pyproject.toml",
    "operator/runners/tasks/hatch_build.py",
    "operator/runners/tasks/seat_shipped.py",
    "operator/templates/tasks-runtime.sh",
    "operator/adapter/cost_telemetry/anthropic_pricing.json",
)
#: Packages the tasks venv installs beside the runner: every kind's seat access
#: rides the Smokeball connector's client, so they are in every kind's hash.
SHARED_TREES = (
    "operator/connectors/_sdk",
    "operator/connectors/_contract",
    "operator/connectors/smokeball",
)
#: Modules that load a file by path from outside the runner package, from the IMAGE
#: (e.g. /opt/smd/operator/templates/drafting/), which no fingerprint covers; so only a
#: bundle-only release may pause a task (fleet ImageRollout._set_target).
FILE_LOADERS = frozenset()
_SKIP_DIRS = frozenset({"__pycache__", ".pytest_cache", ".ruff_cache", ".mypy_cache", ".venv", "build", "dist"})
_MODNAME = re.compile(r"^(?:tasks|document_deliverables|packs)(\.[A-Za-z_][A-Za-z0-9_]*)+$")
#: The kinds' folders of the Document Deliverables System, and the kind of work whose folder there has another name.
#: A folder that is no kind's here is shared, so every kind's hash holds it: a new name costs a wait, never a resume.
KINDS_AT = "document_deliverables/kinds"
KIND_FOLDER = {"medchron": "chronology"}
_DYNAMIC = frozenset({"import_module", "__import__"})


def _seat_shipped() -> Any:
    """``runners/tasks/seat_shipped.py``, by its file: CI's host and the wheel's build read it with nothing installed."""
    at = Path(__file__).resolve().parents[2] / "runners" / "tasks" / "seat_shipped.py"
    if "seat_shipped" not in sys.modules:
        spec = importlib.util.spec_from_file_location("seat_shipped", at)
        assert spec and spec.loader, at
        sys.modules["seat_shipped"] = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(sys.modules["seat_shipped"])
    return sys.modules["seat_shipped"]


seat_shipped = _seat_shipped()


def operator_of(pkg: Path) -> Path:
    """The operator folder the runner package ``pkg`` lies in."""
    return pkg.parents[2]


def beside(operator: Path) -> dict[str, Path]:
    """What the wheel carries beside the runner: each file, by its path from the operator folder."""
    seat = seat_shipped.walk(operator)
    if seat.missing:
        raise ValueError(f"a seat would import what is not in {operator}: {sorted(seat.missing)}")
    return {rel: operator / rel for rel in seat.files}


def rel_of(path: Path, pkg: Path) -> str:
    """A file's path as units and hashes name it: from the runner package, or from the operator folder for one the
    wheel carries beside it."""
    return path.relative_to(pkg if pkg in path.parents else operator_of(pkg)).as_posix()


def shipped_files(root: Path) -> list[Path]:
    """Every file under ``root`` a build ships, sorted: no caches, no bytecode."""
    out = []
    for p in root.rglob("*"):
        rel = p.relative_to(root).parts
        if any(part in _SKIP_DIRS or part.endswith(".egg-info") for part in rel):
            continue
        # The map this module writes is never an input to itself.
        if p.is_file() and p.suffix != ".pyc" and p.name != OUTPUT_NAME:
            out.append(p)
    return sorted(out, key=lambda p: p.relative_to(root).as_posix())


def module_index(pkg: Path) -> dict[str, Path]:
    """Dotted module name -> its file, for every .py of the runner package and of what the wheel carries beside it."""
    index = {}
    carried = beside(operator_of(pkg))
    for p in shipped_files(pkg):
        if p.suffix != ".py":
            continue
        parts = ("tasks", *p.relative_to(pkg).with_suffix("").parts)
        name = ".".join(parts[:-1] if parts[-1] == "__init__" else parts)
        index[name] = p
    operator = operator_of(pkg)
    for package in seat_shipped.SHIPPED:
        index.update({n: p for n, p in seat_shipped.modules_of(operator, package).items() if rel_of(p, pkg) in carried})
    return index


@lru_cache(maxsize=4096)
def _parse(source: str) -> ast.Module:
    """A module's tree, cached by its text (never mutated), so seven kinds'
    walks parse each module once and an edited file is parsed again."""
    return ast.parse(source)


def _tree(path: Path) -> ast.Module:
    return _parse(path.read_text(encoding="utf-8"))


def work_kind_block(repo: Path, work_kind: str) -> str:
    """The kind's own entry under ``work_kinds:`` in the kind table, as written."""
    lines = (repo / WORK_KIND_TABLE).read_text(encoding="utf-8").splitlines()
    out: list[str] = []
    in_work_kinds = False
    for line in lines:
        if re.match(r"^\S", line) and not line.startswith("#"):
            in_work_kinds = line.rstrip() in ("work_kinds:", "lanes:")  # the second: a release before 2026-12-30
            if out:
                break
            continue
        if in_work_kinds and re.match(r"^  \S", line) and not line.lstrip().startswith("#"):
            if out:
                break
            if line.strip() == f"{work_kind}:":
                out.append(line)
            continue
        if out:
            out.append(line)
    if not out:
        raise ValueError(f"{WORK_KIND_TABLE} has no kind of work {work_kind!r}")
    return "\n".join(out).rstrip() + "\n"


def owned_units(work_kinds: tuple[str, ...]) -> dict[str, str]:
    """Unit (a kind's folder of the runner, its ``<kind>_work_kind.py``, its folder of the Document Deliverables
    System), as ``rel_of`` names it -> its kind of work."""
    units = {}
    for work_kind in work_kinds:
        units[work_kind] = work_kind
        units[f"{work_kind}_work_kind.py"] = work_kind
        units[f"{KINDS_AT}/{KIND_FOLDER.get(work_kind, work_kind)}"] = work_kind
    return units


def unit_of(rel: str, units: dict[str, str]) -> str | None:
    """The kind-owned unit a package-relative path belongs to, else None (shared)."""
    if rel.startswith(f"{KINDS_AT}/"):
        folder = "/".join(rel.split("/")[:3])
        return folder if folder in units and folder != rel else None
    head = rel.split("/", 1)[0]
    if "/" in rel and head in units:
        return head
    return rel if rel in units else None


@dataclass
class _Parsed:
    """What one piece of a module imports: by name, by literal string, or by a
    name the code cannot see (``dynamic``), and whether it loads a file by path."""

    imports: set[str] = field(default_factory=set)
    dynamic: bool = False
    file_load: bool = False
    strings: set[str] = field(default_factory=set)

    def merge(self, other: _Parsed) -> None:
        self.imports |= other.imports
        self.strings |= other.strings
        self.dynamic |= other.dynamic
        self.file_load |= other.file_load


_FUNC = (ast.FunctionDef, ast.AsyncFunctionDef)


@dataclass(frozen=True)
class _Summary:
    """One module, read once: its module-level piece, each top-level function's
    piece, its argparse handlers, and which functions name which."""

    top: _Parsed
    funcs: dict[str, _Parsed]
    #: (handler function name, the subcommand it serves)
    handlers: list[tuple[str, str]]
    calls: dict[str, set[str]]
    top_names: set[str]
    exported: set[str]


def _handlers(nodes: list[ast.AST]) -> list[tuple[str, str]]:
    """Handler -> subcommand within one top-level statement, in source order: two
    functions may each name their parser ``dr`` (``__main__`` does)."""
    parsers: dict[str, str] = {}
    handlers: list[tuple[str, str]] = []
    for node in sorted(nodes, key=lambda n: (getattr(n, "lineno", 0), getattr(n, "col_offset", 0))):
        if isinstance(node, ast.Assign) and isinstance(node.value, ast.Call) and len(node.targets) == 1:
            call, target = node.value, node.targets[0]
            if getattr(call.func, "attr", "") == "add_parser" and isinstance(target, ast.Name) and call.args:
                if isinstance(call.args[0], ast.Constant) and isinstance(call.args[0].value, str):
                    parsers[target.id] = call.args[0].value
        if isinstance(node, ast.Call) and getattr(node.func, "attr", "") == "set_defaults":
            owner = getattr(node.func, "value", None)
            for kw in node.keywords:
                if kw.arg == "fn" and isinstance(kw.value, ast.Name) and isinstance(owner, ast.Name):
                    if owner.id in parsers:
                        handlers.append((kw.value.id, parsers[owner.id]))
    return handlers


def _piece(name: str, is_pkg: bool, nodes: list[ast.AST]) -> _Parsed:
    parsed = _Parsed()
    for node in nodes:
        if isinstance(node, ast.Import):
            parsed.imports.update(a.name for a in node.names)
        elif isinstance(node, ast.ImportFrom):
            base = seat_shipped.resolve_from(name, is_pkg, node)
            # ``from pkg import x``: x may be a submodule; a name no module has is dropped by the walk.
            parsed.imports.update({base, *(f"{base}.{a.name}" for a in node.names)})
        elif isinstance(node, ast.Call):
            _note_call(parsed, node)
        elif isinstance(node, ast.Constant) and isinstance(node.value, str) and _MODNAME.match(node.value):
            parsed.strings.add(node.value)
    return parsed


@lru_cache(maxsize=4096)
def _summary(source: str, name: str, is_pkg: bool) -> _Summary:
    """A module's summary, cached by its text (an edited file is read again)."""
    tree = ast.parse(source)
    walked = {id(top): list(ast.walk(top)) for top in tree.body}
    funcs = [top for top in tree.body if isinstance(top, _FUNC)]
    rest = [n for top in tree.body if not isinstance(top, _FUNC) for n in walked[id(top)]]
    names = {f.name: {n.id for n in walked[id(f)] if isinstance(n, ast.Name)} for f in funcs}
    return _Summary(
        top=_piece(name, is_pkg, rest),
        funcs={f.name: _piece(name, is_pkg, walked[id(f)]) for f in funcs},
        handlers=[pair for nodes in walked.values() for pair in _handlers(nodes)],
        calls={f: refs & names.keys() - {f} for f, refs in names.items()},
        top_names={n.id for n in rest if isinstance(n, ast.Name)},
        exported=names.keys() & _all(tree),
    )


def _dead(s: _Summary, other: frozenset[str]) -> set[str]:
    """The top-level functions only another subcommand's handler can call. A
    function is live when module-level code names it, ``__all__`` exports it,
    nothing in the module names it (an outside caller may), or a live function
    names it; the ``other`` handlers are never live."""
    if not other:
        return set()
    named = set().union(*s.calls.values())
    live = {f for f in s.funcs if f not in other and (f in s.top_names or f in s.exported or f not in named)}
    todo = list(live)
    while todo:
        for callee in s.calls[todo.pop()] - live - other:
            live.add(callee)
            todo.append(callee)
    return set(s.funcs) - live - other


def _all(tree: ast.Module) -> set[str]:
    for node in tree.body:
        if isinstance(node, ast.Assign) and any(getattr(t, "id", "") == "__all__" for t in node.targets):
            return {c.value for c in ast.walk(node.value) if isinstance(c, ast.Constant) and isinstance(c.value, str)}
    return set()


def parse_module(name: str, path: Path, cmd: str, skip: frozenset[str]) -> _Parsed:
    """The imports of one module as kind of work ``cmd``'s child runs it: every body but
    the functions in ``skip``, the argparse handlers of other subcommands, and
    the functions only those handlers call."""
    s = _summary(path.read_text(encoding="utf-8"), name, path.name == "__init__.py")
    other = frozenset(fn for fn, _ in s.handlers) - {fn for fn, sub in s.handlers if sub == cmd}
    dropped = skip | other | _dead(s, other)
    parsed = _Parsed()
    parsed.merge(s.top)
    for fn, piece in s.funcs.items():
        if fn not in dropped:
            parsed.merge(piece)
    return parsed


def _note_call(parsed: _Parsed, node: ast.Call) -> None:
    """A string import with a literal name is resolved on the spot (a name
    outside the wheel is not ours to walk); any other marks the module dynamic."""
    fname = getattr(node.func, "attr", None) or getattr(node.func, "id", "")
    parsed.file_load |= fname == "spec_from_file_location"
    if fname not in _DYNAMIC:
        return
    arg = node.args[0] if node.args else None
    if isinstance(arg, ast.Constant) and isinstance(arg.value, str):
        if arg.value.split(".")[0] in ("tasks", *seat_shipped.SHIPPED):
            parsed.imports.add(arg.value)
        return
    parsed.dynamic = True


@dataclass
class Reach:
    work_kind: str
    modules: set[str]
    units: set[str]
    unresolved: list[str]


def _parents(name: str) -> list[str]:
    parts = name.split(".")
    return [".".join(parts[:i]) for i in range(1, len(parts))]


def _subcommand(kind_mod: Path) -> str:
    """The subcommand a kind's child runs: the last word its ``*runner_cmd()`` returns or gives
    the launch line (``child.as_the_child("demand")``); "" for a kind of work
    with no ``*runner_cmd()`` at all, which starts no child (the chronology since 2026-12-12)."""
    tree = _tree(kind_mod)
    for node in tree.body:
        if isinstance(node, ast.FunctionDef) and node.name.endswith("runner_cmd"):
            for sub in ast.walk(node):
                if isinstance(sub, ast.Return) and isinstance(sub.value, (ast.List, ast.Call)):
                    words = sub.value.elts if isinstance(sub.value, ast.List) else sub.value.args
                    if words and isinstance(words[-1], ast.Constant) and isinstance(words[-1].value, str):
                        return words[-1].value
            raise ValueError(f"{kind_mod}: no *runner_cmd() ending in a literal subcommand")
    return ""


def _home(name: str, index: dict[str, Path]) -> str:
    """The module that answers when ``name`` is imported: itself, or the one a moved file's pointer puts in its place."""
    for node in ast.walk(_tree(index[name])):
        if isinstance(node, ast.Assign) and ast.unparse(node.targets[0]) == "sys.modules[__name__]":
            call = node.value
            if isinstance(call, ast.Call) and call.args and isinstance(call.args[0], ast.Constant):
                home = str(call.args[0].value)
                if home in index:
                    return _home(home, index)
            raise ValueError(f"{name} points at a module the wheel does not hold")
    return name


def work_kind_root(work_kind: str, index: dict[str, Path]) -> str:
    """The kind's daemon module: ``tasks.<kind>_work_kind``, or ``tasks.<kind>.work_kind``; its home where that file
    only points at one. Read at the pointer, a kind would seem to start no child, and its walk would end there."""
    for name in (f"tasks.{work_kind}_work_kind", f"tasks.{work_kind}.work_kind"):
        if name in index:
            return _home(name, index)
    raise ValueError(f"kind of work {work_kind!r} has no kind module")


def reach(work_kind: str, index: dict[str, Path], units: dict[str, str], pkg: Path) -> Reach:
    """Every module of the package the kind ``lane`` runs, from its daemon module and
    its child's entry, and the kind-owned units they sit in."""
    root = work_kind_root(work_kind, index)
    cmd = _subcommand(index[root])
    seen: set[str] = set()
    unresolved: list[str] = []
    todo = [root, "tasks.__main__"] if cmd else [root]  # a kind with no child runs no ``jobs`` command
    while todo:
        name = todo.pop()
        if name in seen or name not in index:
            continue
        seen.add(name)
        # tasks.work_kind_modules._module imports every kind, one branch each: the branches are the kind roots.
        skip = frozenset({"_module"}) if name == "tasks.work_kind_modules" else frozenset()
        parsed = parse_module(name, index[name], cmd, skip)
        targets = {s for s in parsed.strings if s in index} if parsed.dynamic else set()
        if parsed.dynamic and not targets:
            unresolved.append(f"{name}: imports by string, no tasks.* module named in it")
        if parsed.file_load and name not in FILE_LOADERS:
            unresolved.append(f"{name}: loads a file by path")
        todo.extend(m for found in parsed.imports | targets for m in (found, *_parents(found)))
    reached = {unit_of(rel_of(index[m], pkg), units) for m in seen}
    return Reach(work_kind, seen, {u for u in reached if u}, unresolved)


def _digest(h: hashlib._Hash, rel: str, data: bytes) -> None:
    h.update(rel.encode("utf-8") + b"\0" + str(len(data)).encode() + b"\0" + data)


def hashed(rel: str, r: Reach, units: dict[str, str], module_of: dict[str, str]) -> bool:
    """Whether a file (as ``rel_of`` names it) is in kind of work ``r.lane``'s hash: a shared file
    or one of its own units always; another kind's unit only where the kind of work runs
    it, and then every non-Python file of it (a module may read one beside it)
    and each of its modules the walk reached."""
    unit = unit_of(rel, units)
    if unit is None or units[unit] == r.work_kind or r.unresolved:
        return True
    if unit not in r.units:
        return False
    return not rel.endswith(".py") or module_of.get(rel) in r.modules


def fingerprint(repo: Path, r: Reach, units: dict[str, str], module_of: dict[str, str]) -> str:
    """sha256 over (path, bytes) in sorted path order: the files of the package
    and beside it that ``hashed`` keeps, the shared files and trees, the kind's table entry."""
    pkg = repo / PKG
    items: list[tuple[str, Path | bytes]] = []
    for p in shipped_files(pkg):
        rel = p.relative_to(pkg).as_posix()
        if hashed(rel, r, units, module_of):
            items.append((f"{PKG}/{rel}", p))
    carried = beside(operator_of(pkg))
    items.extend((f"operator/{rel}", p) for rel, p in carried.items() if hashed(rel, r, units, module_of))
    work_kind = r.work_kind
    items.extend((rel, repo / rel) for rel in SHARED_FILES)
    for tree in SHARED_TREES:
        items.extend((f"{tree}/{p.relative_to(repo / tree).as_posix()}", p) for p in shipped_files(repo / tree))
    items.append((f"{WORK_KIND_TABLE}#{work_kind}", work_kind_block(repo, work_kind).encode("utf-8")))
    h = hashlib.sha256()
    for rel, src in sorted(items, key=lambda it: it[0]):
        _digest(h, rel, src if isinstance(src, bytes) else src.read_bytes())
    return h.hexdigest()


def _table_names(repo: Path, table: str) -> tuple[str, ...]:
    """A tuple or dict-keys table of the tree's generated ``work_kinds.py``, read
    without executing it."""
    tree = _tree(repo / PKG / "work_kinds.py")
    for node in tree.body:
        if isinstance(node, ast.AnnAssign) and getattr(node.target, "id", "") == table and node.value is not None:
            return tuple(ast.literal_eval(node.value))
    raise ValueError(f"work_kinds.py has no {table}")


def compute(repo: Path) -> tuple[dict[str, str], dict[str, Reach], dict[str, str]]:
    """Every child-running kind's fingerprint, the reachability behind it, and the
    kind-owned units (every kind of work of the table owns its units, child or not)."""
    pkg = repo / PKG
    index = module_index(pkg)
    units = owned_units(_table_names(repo, "WORK_KINDS"))
    module_of = {rel_of(p, pkg): name for name, p in index.items()}
    prints, reaches = {}, {}
    # The kinds of work that run a task child: a queued kind of work has its child pid file.
    for work_kind in _table_names(repo, "KIND_CHILD_PID"):
        r = reach(work_kind, index, units, pkg)
        prints[work_kind] = fingerprint(repo, r, units, module_of)
        reaches[work_kind] = r
    return prints, reaches, units


def _owned_by(work_kind: str, module: str) -> bool:
    folders = (f"tasks.{work_kind}", f"{KINDS_AT.replace('/', '.')}.{KIND_FOLDER.get(work_kind, work_kind)}")
    return module in (*folders, f"tasks.{work_kind}_work_kind") or module.startswith(tuple(f"{f}." for f in folders))


def table(reaches: dict[str, Reach], units: dict[str, str], modules: list[str]) -> str:
    """Per kind of work, how many of each other kind's modules it runs, and anything
    unresolved: which releases can pause which kinds of work."""
    out = []
    for work_kind, r in reaches.items():
        others = []
        for other in sorted({units[u] for u in r.units} - {work_kind}):
            got = sum(_owned_by(other, m) for m in r.modules)
            others.append(f"{other} {got}/{sum(_owned_by(other, m) for m in modules)}")
        line = f"{work_kind:12} runs: {', '.join(others) or '-'}"
        if r.unresolved:
            line += "  UNRESOLVED (whole package): " + "; ".join(r.unresolved)
        out.append(line)
    return "\n".join(out)


def render(prints: dict[str, str]) -> str:
    return json.dumps(prints, indent=1, sort_keys=True) + "\n"


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=(__doc__ or "").split("\n")[0])
    ap.add_argument("--repo", default=".", help="the ss-console checkout to fingerprint")
    ap.add_argument("--out", help="write the {kind of work: sha256} map here")
    ap.add_argument("--table", action="store_true", help="print which kinds of work each kind of work reaches")
    args = ap.parse_args(argv)
    repo = Path(args.repo).resolve()
    prints, reaches, units = compute(repo)
    if args.out:
        Path(args.out).write_text(render(prints), encoding="utf-8")
    if args.table:
        print(table(reaches, units, list(module_index(repo / PKG))))
    if not args.out and not args.table:
        sys.stdout.write(render(prints))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
