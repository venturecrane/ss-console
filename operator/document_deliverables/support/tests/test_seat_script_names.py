"""The programs written as text say only names there are: what a workspace sends its seat, and what the image's build, the
boot, the release and the workflows run.

No import check and no type check sees inside them, and the Operator's image hears no name from before: a chronology's
facts program asked its seat ``medchron_job_`` + ``status`` after every other call said today's name, and the image's
own build imported a module the same change had deleted.
"""

from __future__ import annotations

import ast
import importlib
import itertools
import pkgutil
import re
import subprocess
from pathlib import Path

import pytest
from document_deliverables.seat.wire import seat, workspace_seat
from workspace_broker import verbs

from document_deliverables import support
from document_deliverables.coordinator import scripts
from document_deliverables.seat import calls

#: Our own packages: what a program imports from anywhere else is the library's business.
OURS = ("tasks", "workspace_broker", "records_contract", "smokeball_connector")
REPO = Path(__file__).resolve().parents[4]
#: Where the packages a shell program names are kept.
ROOTS = [
    REPO / "operator" / at
    for at in (
        "",
        "runners/tasks",
        "connectors/_contract",
        "connectors/_sdk",
        "connectors/smokeball",
        "hermes-smd-overlay",
    )
]


def _scripts() -> dict[str, ast.Module]:
    """Each program sent to a seat, as it is sent."""
    here = [
        importlib.import_module(f"{package.__name__}.{m.name}")
        for package in (support, calls)
        for m in pkgutil.iter_modules(package.__path__)
        if not m.ispkg
    ]
    out = {f"PROGRAMS.{name}": ast.parse(text) for name, text in scripts.PROGRAMS.items()}
    for module in (*here, seat, workspace_seat):
        said = {k: v for k, v in vars(module).items() if k.endswith("SCRIPT") and isinstance(v, str)}
        out.update({f"{module.__name__.split('.')[-1]}.{name}": ast.parse(text) for name, text in said.items()})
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


def _shell_files() -> dict[str, str]:
    """Each Dockerfile, shell program, workflow and contract in the repo, its broken lines joined."""
    listed = subprocess.run(
        ["git", "ls-files"], cwd=REPO, capture_output=True, text=True, check=True
    ).stdout.splitlines()
    out = {}
    for name in listed:
        at = REPO / name
        if "/tests/" in name or name.startswith(("docs/", "tests/", "operator/customers/")) or not at.is_file():
            continue
        by_name = re.search(r"Dockerfile|\.(sh|ya?ml)$", at.name)
        if by_name or ("." not in at.name and re.match(rb"#!.*\b(ba)?sh\b", at.read_bytes()[:60])):
            out[name] = re.sub(r"\\\n\s*", " ", at.read_text(errors="replace"))
    return out


PACKAGES = sorted(
    {p.name for root in ROOTS for p in root.iterdir() if (p / "__init__.py").is_file()}
    | {"jobs", "eight", "workrunner", "workrunner_adapters"}
)
_NAMED = rf"(?:{'|'.join(PACKAGES)})(?:\.\w+)*"


def _named(text: str) -> set[str]:
    """Each module of ours a shell program runs or imports, and each name it takes from one, dotted."""
    said = set(re.findall(rf"-m\s+({_NAMED})\b", text))
    for listed in re.findall(r"(?:^|[;\"'])\s*import\s+([\w., ]+)", text, re.M):
        said |= {one.split()[0] for one in listed.split(",") if re.match(rf"\s*{_NAMED}(\s|$)", one)}
    for module, listed in re.findall(rf"\bfrom\s+({_NAMED})\s+import\s+([\w, ]+)", text):
        said |= {f"{module}.{one.split()[0]}" for one in listed.split(",") if one.strip()}
    return said


def _top_names(home: Path) -> set[str]:
    """Each name a module makes at its top."""
    out: set[str] = set()
    for node in ast.parse(home.read_bytes()).body if home.is_file() else []:
        if isinstance(node, (ast.FunctionDef, ast.ClassDef)):
            out.add(node.name)
        out |= {n.id for n in ast.walk(node) if isinstance(n, ast.Name) and isinstance(n.ctx, ast.Store)}
        if isinstance(node, (ast.Import, ast.ImportFrom)):
            out |= {a.asname or a.name for a in node.names}
    return out


def _resolves(name: str) -> bool:
    """A module we keep, or a name made at the top of one."""
    for root in ROOTS:
        at = root.joinpath(*name.split("."))
        if at.is_dir() or at.with_suffix(".py").is_file():
            return True
        if "." in name and at.name in _top_names(at.parent.with_suffix(".py")) | _top_names(at.parent / "__init__.py"):
            return True
    return False


SHELL = {name: said for name, text in _shell_files().items() if (said := _named(text))}


def test_the_shell_programs_are_found() -> None:
    assert {
        "operator/templates/Dockerfile",
        "operator/templates/entrypoint.sh",
        "operator/templates/tasks-runtime.sh",
        "operator/bin/boot-smoke-test.sh",
        "operator/bin/work-kind-proof.sh",
        "operator/ops-machine/run",
        "scripts/lib/kind-proofs-publish.sh",
    } <= set(SHELL)
    assert len(SHELL["operator/templates/Dockerfile"]) >= 8


@pytest.mark.parametrize("name", sorted(SHELL))
def test_a_shell_program_names_only_modules_there_are(name: str) -> None:
    assert sorted(itertools.filterfalse(_resolves, SHELL[name])) == []
