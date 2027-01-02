"""The runner names nothing: no seat, no kind of work, no connector, no model vendor, no trade, and it imports
only what the dependency rule allows.

Terms are built at run time from data (seat directories, kind skills,
connector directories) plus one short hand list (forbidden_terms.toml), so a
new seat or kind of work is covered the day it is added. Each data source must yield
at least one term: an emptied source cannot pass silently.

Both scans read the code with ``ast``: names, attributes, definitions,
arguments and every string literal (docstrings included); and every import
wherever it sits, function-level ones included, plus ``importlib.import_module``
and ``__import__`` calls. Each check has a falsifier that plants a violation
in a temporary copy of the package and asserts the check names it.
"""

from __future__ import annotations

import ast
import re
import shutil
import sys
import tomllib
from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path

import pytest
import yaml

PKG = Path(__file__).resolve().parents[1]
OPERATOR = PKG.parents[1]
HAND_LIST = Path(__file__).resolve().parent / "forbidden_terms.toml"
DECOMMISSIONED = re.compile(r"\.decommissioned\..*$")

# Modules the plug-in loader and the step child must load by computed name; nowhere else may.
DYNAMIC_IMPORT_ALLOWED = frozenset({"core/registry.py", "core/child.py"})
DYNAMIC_LOADERS = frozenset({"import_module", "__import__", "spec_from_file_location"})
NEVER_IMPORTED = frozenset({"jobs", "workspace_broker", "connectors"})


# -- terms built from data ---------------------------------------------------------------------------


def seat_terms(operator: Path = OPERATOR) -> set[str]:
    """Every seat directory, live or decommissioned, by its slug."""
    names = {DECOMMISSIONED.sub("", d.name) for d in (operator / "customers").iterdir() if d.is_dir()}
    return names - {"_template"}


def work_kind_terms(operator: Path = OPERATOR) -> set[str]:
    """Every key in the work-kinds contract and every skill a kind of work names."""
    work_kinds = yaml.safe_load((operator / "contracts" / "work-kinds.yaml").read_text(encoding="utf-8"))["work_kinds"]
    return set(work_kinds) | {str(work_kind["skill"]) for work_kind in work_kinds.values() if work_kind.get("skill")}


def connector_terms(operator: Path = OPERATOR) -> set[str]:
    return {d.name for d in (operator / "connectors").iterdir() if d.is_dir() and not d.name.startswith("_")}


def _hand_list(path: Path = HAND_LIST) -> dict[str, object]:
    with path.open("rb") as fh:
        return tomllib.load(fh)


def hand_terms(path: Path = HAND_LIST) -> set[str]:
    data = _hand_list(path)
    return {str(term) for key, words in data.items() if key != "ordinary_words" for term in words}  # type: ignore[union-attr]


def ordinary_words(path: Path = HAND_LIST) -> dict[str, str]:
    """Data terms the runner may say because they are plain English it needs, each with its reason."""
    return {str(k): str(v) for k, v in dict(_hand_list(path).get("ordinary_words", {})).items()}  # type: ignore[arg-type]


def pack_terms(operator: Path = OPERATOR) -> set[str]:
    """Every pack directory and every kind a pack ships: the frame must never name a pack or its kinds."""
    packs = [d for d in (operator / "packs").iterdir() if d.is_dir() and not d.name.startswith(("_", "."))]
    kinds = {k.name for p in packs if (p / "kinds").is_dir() for k in (p / "kinds").iterdir() if k.is_dir()}
    return {p.name for p in packs} | {k for k in kinds if not k.startswith(("_", "."))}


def all_terms() -> set[str]:
    return (seat_terms() | work_kind_terms() | connector_terms() | pack_terms() | hand_terms()) - set(ordinary_words())


def connector_packages(operator: Path = OPERATOR) -> set[str]:
    """Every importable package a connector ships, so an import of any of them is caught by name."""
    return {p.parent.name for p in (operator / "connectors").glob("*/*/__init__.py")}


# -- reading the code -------------------------------------------------------------------------------


def _words(text: str) -> str:
    spaced = re.sub(r"([a-z0-9])([A-Z])", r"\1 \2", text)
    return re.sub(r"[-_./]", " ", spaced).lower()


def _texts(tree: ast.AST) -> Iterator[tuple[int, str]]:
    for node in ast.walk(tree):
        line = getattr(node, "lineno", 0)
        if isinstance(node, ast.Name):
            yield line, node.id
        elif isinstance(node, ast.Attribute):
            yield line, node.attr
        elif isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            yield line, node.name
        elif isinstance(node, ast.arg):
            yield line, node.arg
        elif isinstance(node, ast.alias):
            yield line, node.asname or node.name
        elif isinstance(node, ast.keyword) and node.arg:
            yield line, node.arg
        elif isinstance(node, ast.Constant) and isinstance(node.value, str):
            yield line, node.value


def scanned_files(pkg: Path) -> list[Path]:
    """The runner proper: core, ports, standins, the plug-in surface and the shared agent loop."""
    files = [p for d in ("core", "ports", "standins") for p in sorted((pkg / d).rglob("*.py"))]
    return files + [pkg / "api.py", pkg / "agent.py"]


def term_hits(pkg: Path, terms: set[str]) -> list[str]:
    patterns = {t: re.compile(r"\b" + re.escape(_words(t)) + r"\b") for t in terms}
    hits: list[str] = []
    for path in scanned_files(pkg):
        for line, text in _texts(ast.parse(path.read_text(encoding="utf-8"))):
            words = _words(text)
            hits += [f"{path.relative_to(pkg)}:{line}: {t!r}" for t, rx in patterns.items() if rx.search(words)]
    return hits


# -- imports ----------------------------------------------------------------------------------------


@dataclass(frozen=True)
class Imported:
    path: str  # relative to the package
    line: int
    module: str  # "" for a computed name


def _module_of(pkg: Path, path: Path) -> list[str]:
    rel = path.relative_to(pkg.parent).with_suffix("")
    parts = list(rel.parts)
    return parts[:-1] if parts[-1] == "__init__" else parts


def _resolve_from(pkg: Path, path: Path, node: ast.ImportFrom) -> list[str]:
    if node.level:
        module = _module_of(pkg, path)
        package = module if path.name == "__init__.py" else module[:-1]
        base = package[: len(package) - (node.level - 1)]
        stem = ".".join(base + ([node.module] if node.module else []))
    else:
        stem = node.module or ""
    out = []
    for alias in node.names:
        sub = f"{stem}.{alias.name}"
        is_module = (pkg.parent / sub.replace(".", "/")).with_suffix(".py").exists()
        out.append(sub if is_module or (pkg.parent / sub.replace(".", "/")).is_dir() else stem)
    return out


def imports_of(pkg: Path, path: Path) -> list[Imported]:
    rel = str(path.relative_to(pkg))
    out: list[Imported] = []
    for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
        if isinstance(node, ast.Import):
            out += [Imported(rel, node.lineno, a.name) for a in node.names]
        elif isinstance(node, ast.ImportFrom):
            out += [Imported(rel, node.lineno, m) for m in _resolve_from(pkg, path, node)]
        elif isinstance(node, ast.Call):
            func = node.func
            name = func.attr if isinstance(func, ast.Attribute) else getattr(func, "id", "")
            if name not in DYNAMIC_LOADERS:
                continue
            first = node.args[0] if node.args else None
            literal = (
                isinstance(first, ast.Constant) and isinstance(first.value, str) and name != "spec_from_file_location"
            )
            out.append(Imported(rel, node.lineno, str(first.value) if literal else ""))  # type: ignore[union-attr]
    return out


def _within(module: str, *prefixes: str) -> bool:
    return any(module == p or module.startswith(p + ".") for p in prefixes)


def allowed_prefixes(rel: str) -> tuple[str, ...] | None:
    """What a file may import from inside workrunner, beyond the standard library. None: not restricted."""
    if rel.startswith(("core/", "ports/")):
        extra = {
            "core/child.py": ("document_deliverables.runs.api",),
            "core/cli.py": ("document_deliverables.runs.standins",),
            "core/declaration.py": ("document_deliverables.coordinator.limit",),  # the one table of what may be spent
        }.get(rel, ())
        return ("document_deliverables.runs.core", "document_deliverables.runs.ports", *extra)
    if rel.startswith("standins/"):
        return ("document_deliverables.runs.ports", "document_deliverables.runs.standins")
    if rel == "api.py":
        return ("document_deliverables.runs.ports", "document_deliverables.runs.agent")
    if rel == "agent.py":
        return ("document_deliverables.runs.api",)
    if re.fullmatch(r"reference/kinds/[^/]+/[^/]+\.py", rel):
        return ("document_deliverables.runs.api",)
    return None


def _never(pkg: Path) -> frozenset[str]:
    return NEVER_IMPORTED | connector_packages(pkg.parent)


def import_problems(pkg: Path) -> list[str]:
    problems: list[str] = []
    never = _never(pkg)
    for path in sorted(pkg.rglob("*.py")):
        for imp in imports_of(pkg, path):
            where = f"{imp.path}:{imp.line}"
            if not imp.module:
                if imp.path not in DYNAMIC_IMPORT_ALLOWED:
                    problems.append(f"{where}: an import by computed name")
                continue
            root = imp.module.split(".")[0]
            if root in never:
                problems.append(f"{where}: imports {imp.module}, which nothing in workrunner may import")
                continue
            allowed = allowed_prefixes(imp.path)
            if allowed is None or root in sys.stdlib_module_names or _within(imp.module, *allowed):
                continue
            problems.append(f"{where}: imports {imp.module}; this file may import only {allowed} and the stdlib")
    return problems


# -- the checks -------------------------------------------------------------------------------------


@pytest.mark.parametrize(
    "source", [seat_terms, work_kind_terms, connector_terms, pack_terms, hand_terms], ids=lambda f: f.__name__
)
def test_every_source_yields_terms(source: object) -> None:
    assert source(), f"{source} yields no term: an emptied source would pass the scan silently"  # type: ignore[operator]


def test_every_ordinary_word_is_still_a_data_term() -> None:
    """The exemptions cannot rot: a word no longer a seat, kind of work or connector name leaves the list."""
    data = seat_terms() | work_kind_terms() | connector_terms() | pack_terms()
    stale = sorted(set(ordinary_words()) - data)
    assert stale == [], f"no longer a seat, lane or connector name, take out of ordinary_words: {stale}"
    assert all(reason.strip() for reason in ordinary_words().values())


def test_connector_packages_are_found() -> None:
    assert connector_packages(), "no connector package found: the import ban would name none"


def test_the_runner_names_nothing() -> None:
    assert term_hits(PKG, all_terms()) == []


def test_imports_keep_the_dependency_rule() -> None:
    assert import_problems(PKG) == []


# -- falsifiers --------------------------------------------------------------------------------------


@pytest.fixture
def planted(tmp_path: Path) -> Path:
    """A copy of the package beside copies of the data the terms are built from."""
    copy = tmp_path / "workrunner"
    shutil.copytree(PKG, copy, ignore=shutil.ignore_patterns("__pycache__", "*.pyc"))
    shutil.copytree(OPERATOR / "connectors", tmp_path / "connectors", ignore=shutil.ignore_patterns("tests", "tools"))
    return copy


def _append(path: Path, text: str) -> None:
    path.write_text(path.read_text(encoding="utf-8") + "\n\n" + text + "\n", encoding="utf-8")


def test_a_planted_function_import_and_term_are_named(planted: Path) -> None:
    seat = sorted(seat_terms())[0]
    vendor = sorted(hand_terms())[0]
    _append(
        planted / "core" / "store.py",
        f"def _planted():\n    import workspace_broker\n\n    return {seat!r}, workspace_broker\n",
    )
    _append(planted / "ports" / "clock.py", f"class {vendor.capitalize()}Clock:\n    pass\n")
    _append(planted / "agent.py", f"def _planted():\n    return {vendor!r}\n")
    pack_kind = sorted(pack_terms() - set(ordinary_words()))[-1]
    _append(planted / "core" / "kept.py", f"def _planted():\n    return {pack_kind!r}\n")
    hits = term_hits(planted, all_terms())
    assert any(h.startswith("agent.py:") and repr(vendor) in h for h in hits), hits
    assert any(h.startswith("core/kept.py:") and repr(pack_kind) in h for h in hits), hits
    assert any(h.startswith("core/store.py:") and repr(seat) in h for h in hits), hits
    assert any(h.startswith("ports/clock.py:") and repr(vendor) in h for h in hits), hits
    problems = import_problems(planted)
    assert any(p.startswith("core/store.py:") and "workspace_broker" in p for p in problems), problems


def test_planted_rule_breaks_are_named(planted: Path) -> None:
    connector = sorted(connector_packages())[0]
    _append(
        planted / "core" / "steps.py",
        "def _planted(name):\n    import importlib\n\n    return importlib.import_module(name)\n",
    )
    _append(
        planted / "ports" / "level.py",
        "def _planted():\n    from document_deliverables.runs.standins import kit\n\n    return kit\n",
    )
    _append(
        planted / "reference" / "kinds" / "quick_answer" / "plugin.py",
        "def _planted():\n    from document_deliverables.runs.core import store\n\n    return store\n",
    )
    _append(planted / "reference" / "harness.py", f"def _planted():\n    return __import__({connector!r})\n")
    _append(
        planted / "agent.py",
        "def _planted():\n    from document_deliverables.runs.core import spend\n\n    return spend\n",
    )
    problems = import_problems(planted)
    expected = {
        "agent.py": "document_deliverables.runs.core",
        "core/steps.py": "computed name",
        "ports/level.py": "document_deliverables.runs.standins",
        "reference/kinds/quick_answer/plugin.py": "document_deliverables.runs.core",
        "reference/harness.py": connector,
    }
    for path, needle in expected.items():
        assert any(p.startswith(path + ":") and needle in p for p in problems), (path, problems)


def test_a_one_word_seat_and_a_work_kind_key_are_named(planted: Path) -> None:
    """Finding 10: names with no hyphen were never collected, so these passed the scan."""
    work_kind = sorted(
        set(yaml.safe_load((OPERATOR / "contracts" / "work-kinds.yaml").read_text())["work_kinds"])
        - set(ordinary_words())
    )[0]
    seat = sorted(s for s in seat_terms() if "-" not in s and s not in ordinary_words())[0]
    _append(planted / "core" / "drain.py", f"def run_{work_kind}_lane():\n    return {seat!r}\n")
    hits = term_hits(planted, all_terms())
    assert any(h.startswith("core/drain.py:") and repr(work_kind) in h for h in hits), hits
    assert any(h.startswith("core/drain.py:") and repr(seat) in h for h in hits), hits
