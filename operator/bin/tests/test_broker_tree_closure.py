"""Every import the Broker can reach is in the Broker's own tree on the seat, or in its pins.

The Broker runs in a venv of its own from ``/opt/workspace-broker``, which the image fills file by file: its own
package, the Core package, and single files of the overlay and of the connector SDK. In the repo every one of those
packages is whole and on the path, so an import of a file the image does not carry passes every other test and stops
the Broker at boot, or at the one act that reaches it. This reads the image's own COPY lines for what is there, and
walks every import reachable from ``workspace_broker.server`` (inside functions too, and one made by a call that
names its module in the text: ``import_module("x")``, ``__import__("x")``).

An import under ``if TYPE_CHECKING:`` never runs. One tried under ``except ImportError`` may be absent when the
handler's own imports are there. ``UNCALLED`` is the one import that is reachable by file and not by call.
"""

from __future__ import annotations

import ast
import functools
import re
import sys
from collections.abc import Iterator, Mapping
from pathlib import Path, PurePosixPath

import pytest

REPO = Path(__file__).resolve().parents[3]
DOCKERFILE = REPO / "operator" / "templates" / "Dockerfile"
PINS = REPO / "operator" / "requirements" / "broker.txt"
TREE = PurePosixPath("/opt/workspace-broker")
ROOT = "workspace_broker.server"
#: The records contract is installed in the Broker's venv from this folder, not copied beside it.
CONTRACT = ("COPY operator/connectors/_contract/ /app/broker-contract-src/", "operator/connectors/_contract")
#: What a pinned distribution is imported as, where that is not its own name.
IMPORTED_AS = {
    "google.oauth2": "google-auth",
    "google.auth": "google-auth",
    "googleapiclient": "google-api-python-client",
    "yaml": "pyyaml",
}

#: (module, import) -> the public function that alone leads to it, which the Broker never names
#: (``test_what_is_waived_is_never_called``): it asks ``core.gatekeeper.sender_auth`` only to ``evaluate`` verdicts it already
#: holds, and ``sender_authenticated`` is the router's, which reads missing ones back through the overlay's own client.
UNCALLED = {("core.gatekeeper.sender_auth", "shared.agentmail_broker"): "sender_authenticated"}


def _instructions(dockerfile: str) -> list[str]:
    lines = [ln for ln in dockerfile.splitlines() if not ln.lstrip().startswith("#")]
    return [" ".join(i.split()) for i in re.sub(r"\\\n", " ", "\n".join(lines)).splitlines() if i.strip()]


def modules_in_the_tree(dockerfile: str, repo: Path = REPO) -> dict[str, str]:
    """Module name -> its source, for every Python file the image puts under the Broker's tree."""
    found: dict[str, str] = {}

    def put(dest: PurePosixPath, text: str) -> None:
        parts = dest.with_suffix("").parts
        if "tests" not in parts:
            found[".".join(parts[:-1] if parts[-1] == "__init__" else parts)] = text

    def put_folder(source: Path, at: PurePosixPath) -> None:
        for path in sorted(source.rglob("*.py")):
            put(at / path.relative_to(source).as_posix(), path.read_text(encoding="utf-8"))

    for line in _instructions(dockerfile):
        words = line.split()
        if words[0] == "COPY" and not words[1].startswith("--from") and words[-1].startswith(f"{TREE}/"):
            dest = PurePosixPath(words[-1]).relative_to(TREE)
            for name in (w for w in words[1:-1] if not w.startswith("--")):
                source = repo / name
                if source.is_dir():
                    put_folder(source, dest)
                else:
                    put(dest / source.name if words[-1].endswith("/") else dest, source.read_text(encoding="utf-8"))
        elif words[0] == "RUN":
            # `touch <tree>/<package>/__init__.py`: the empty package files over the single copied ones.
            for made in re.findall(rf"{TREE}/(\S+/__init__\.py)", line) if words[1] == "touch" else []:
                put(PurePosixPath(made), "")
    if CONTRACT[0] in _instructions(dockerfile):
        put_folder(repo / CONTRACT[1] / "records_contract", PurePosixPath("records_contract"))
    return found


def _is_type_checking(node: ast.If) -> bool:
    return ast.unparse(node.test) in {"TYPE_CHECKING", "typing.TYPE_CHECKING"}


def _catches_import_error(node: ast.Try) -> bool:
    return any(
        h.type is not None and re.search(r"ImportError|ModuleNotFound", ast.unparse(h.type)) for h in node.handlers
    )


#: One import that runs: (module, the name taken from it or "", the alternatives its `except ImportError` tries).
Import = tuple[str, str, list["Import"]]


def _imported_by_call(node: ast.Call, package: str) -> str:
    """The module a call imports by a name written out in it, or "". A moved module's pointer names its home this way."""
    if ast.unparse(node.func).rsplit(".", 1)[-1] not in {"import_module", "__import__"}:
        return ""
    given = [*node.args[:1], *(k.value for k in node.keywords if k.arg == "name")]
    if not given or not isinstance(given[0], ast.Constant) or not isinstance(given[0].value, str):
        return ""
    name = given[0].value
    below = name.lstrip(".")
    if below == name:
        return name
    level = len(name) - len(below)
    return ".".join([*package.split(".")[: len(package.split(".")) - level + 1], below])


def _imports(nodes: list[ast.stmt] | list[ast.AST], package: str) -> Iterator[Import]:
    for node in nodes:
        if isinstance(node, ast.Import):
            yield from ((alias.name, "", []) for alias in node.names)
        elif isinstance(node, ast.ImportFrom):
            base = package.split(".")[: len(package.split(".")) - node.level + 1] if node.level else []
            source = ".".join([*base, *([node.module] if node.module else [])])
            yield from ((source, alias.name, []) for alias in node.names)
        elif isinstance(node, ast.If) and _is_type_checking(node):
            yield from _imports(node.orelse, package)
        elif isinstance(node, ast.Try) and _catches_import_error(node):
            instead = list(_imports([s for h in node.handlers for s in h.body], package))
            yield from ((m, n, [*alts, *instead]) for m, n, alts in _imports(node.body, package))
            yield from _imports([*node.orelse, *node.finalbody], package)
        else:
            if isinstance(node, ast.Call) and (called := _imported_by_call(node, package)):
                yield (called, "", [])
            yield from _imports(list(ast.iter_child_nodes(node)), package)


@functools.cache
def _imports_of(source: str, package: str) -> tuple[Import, ...]:
    return tuple(_imports(list(ast.parse(source).body), package))


@functools.cache
def _gives(source: str, name: str) -> bool:
    """Whether a package's own ``__init__`` binds this name."""
    for node in ast.walk(ast.parse(source)):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)) and node.name == name:
            return True
        if isinstance(node, (ast.Import, ast.ImportFrom)) and any((a.asname or a.name) == name for a in node.names):
            return True
        if isinstance(node, ast.Name) and isinstance(node.ctx, ast.Store) and node.id == name:
            return True
    return False


def _pinned(module: str, pins: set[str]) -> bool:
    for name, dist in IMPORTED_AS.items():
        if module == name or module.startswith(f"{name}."):
            return dist in pins
    return module.split(".")[0].replace("_", "-").lower() in pins


def _missing(wanted: Import, tree: Mapping[str, str], pins: set[str], packages: set[str]) -> bool:
    module, name, _ = wanted
    top = module.split(".")[0]
    if module == "__future__" or top in sys.stdlib_module_names:
        return False
    if top not in packages:
        return not _pinned(f"{module}.{name}" if module == "google" else module, pins)
    if module not in tree:
        return True
    is_package = any(m.startswith(f"{module}.") for m in tree)
    return bool(
        name and name != "*" and is_package and f"{module}.{name}" not in tree and not _gives(tree[module], name)
    )


def unresolved(
    tree: Mapping[str, str], pins: set[str], root: str = ROOT, waived: Mapping[tuple[str, str], str] = UNCALLED
) -> tuple[list[str], set[str]]:
    """(each reachable import the tree and the pins do not hold, every module reached)."""
    packages = {m.split(".")[0] for m in tree}
    faults: set[str] = set()
    seen: set[str] = set()
    waiting = [root]
    while waiting:
        module = waiting.pop()
        if module in seen or module not in tree:
            continue
        seen.add(module)
        if "." in module:
            waiting.append(module.rsplit(".", 1)[0])
        is_package = any(m.startswith(f"{module}.") for m in tree)
        package = module if is_package else module.rpartition(".")[0]
        for wanted in _imports_of(tree[module], package):
            used = [wanted]
            if _missing(wanted, tree, pins, packages):
                used = wanted[2]
                if not used or any(_missing(alt, tree, pins, packages) for alt in used):
                    said = f"{wanted[0]}.{wanted[1]}" if wanted[1] else wanted[0]
                    if (module, said) not in waived:
                        faults.add(f"{module}: {said}")
                    continue
            waiting += [n for m, name, _ in used for n in (m, f"{m}.{name}") if n in tree]
    return sorted(faults), seen


def _pins() -> set[str]:
    return {m.lower() for m in re.findall(r"^([A-Za-z0-9._-]+)==", PINS.read_text(encoding="utf-8"), re.MULTILINE)}


@pytest.fixture(scope="module")
def dockerfile() -> str:
    return DOCKERFILE.read_text(encoding="utf-8")


@pytest.fixture(scope="module")
def tree(dockerfile: str) -> dict[str, str]:
    return modules_in_the_tree(dockerfile)


def test_every_import_the_broker_reaches_is_on_the_seat(tree: dict[str, str]) -> None:
    faults, seen = unresolved(tree, _pins())
    assert not faults, (
        "the Broker would stop on these imports on a seat: copy the file to /opt/workspace-broker in "
        f"operator/templates/Dockerfile, or move what it needs: {faults}"
    )
    # It walked the Broker, and through a moved module's pointer to its home.
    assert {ROOT, "workspace_broker.verbs", "workspace_broker.audit_ledger", "core.recorder.ledger"} <= seen


def test_every_broker_module_can_be_run_there_too(tree: dict[str, str]) -> None:
    """The runbooks run some of them by name (``python -m workspace_broker.<tool>``), which the server never imports."""
    faults = {m: f for m in tree if m.startswith("workspace_broker.") and (f := unresolved(tree, _pins(), m)[0])}
    assert not faults, faults


def _names(source: str) -> set[str]:
    """Every name a module uses or takes from another."""
    found: set[str] = set()
    for node in ast.walk(ast.parse(source)):
        if isinstance(node, ast.Name):
            found.add(node.id)
        elif isinstance(node, ast.Attribute):
            found.add(node.attr)
        elif isinstance(node, ast.alias):
            found.add(node.name)
        elif isinstance(node, ast.Constant) and isinstance(node.value, str):
            found.add(node.value)
    return found


def test_what_is_waived_is_never_called(tree: dict[str, str]) -> None:
    """The waiver is needed (without it the walk finds exactly these), and nothing the Broker reaches names the function."""
    faults, _ = unresolved(tree, _pins(), waived={})
    assert faults == sorted(f"{module}: {said}" for module, said in UNCALLED)
    _, reached = unresolved(tree, _pins())
    callers = [(m, f) for (at, _), f in UNCALLED.items() for m in reached if m != at and f in _names(tree[m])]
    assert not callers, f"the seat's Broker can now call what needs a file it does not hold: {callers}"


@pytest.mark.parametrize(
    ("planted", "said"),
    [
        ("from shared import inbound", "shared.inbound"),
        ("def act():\n    from shared import inbound", "shared.inbound"),
        ("import shared.inbound", "shared.inbound"),
        ("import core.recorder.nowhere", "core.recorder.nowhere"),
        ("from . import no_such_module", "workspace_broker.no_such_module"),
        ("import sentry_sdk", "sentry_sdk"),
        ("try:\n    from shared import inbound\nexcept ImportError:\n    from tasks import inbound", "shared.inbound"),
        ("import importlib\nimportlib.import_module('shared.inbound')", "shared.inbound"),
        ("from importlib import import_module\nimport_module('shared.inbound')", "shared.inbound"),
        ("def act():\n    return __import__('shared.inbound', fromlist=['x'])", "shared.inbound"),
        ("import importlib\nimportlib.import_module(name='shared.inbound')", "shared.inbound"),
        ("import importlib\nimportlib.import_module('.gone', __package__)", "workspace_broker.gone"),
    ],
)
def test_a_planted_import_is_seen(tree: dict[str, str], planted: str, said: str) -> None:
    at = "workspace_broker.verbs"
    faults, _ = unresolved({**tree, at: f"{tree[at]}\n{planted}\n"}, _pins())
    assert faults == [f"{at}: {said}"]


@pytest.mark.parametrize(
    "fine",
    [
        "from typing import TYPE_CHECKING\nif TYPE_CHECKING:\n    from shared import inbound",
        "try:\n    from shared import inbound\nexcept ImportError:\n    from shared import reply_text",
        "from google.oauth2 import service_account",
        "from shared import smd_addresses",
        "import importlib\nimportlib.import_module('.verbs', __package__)",
        "__import__('shared.smd_addresses')",
    ],
)
def test_an_import_that_is_there_or_never_runs_is_not_a_fault(tree: dict[str, str], fine: str) -> None:
    at = "workspace_broker.verbs"
    faults, _ = unresolved({**tree, at: f"{tree[at]}\n{fine}\n"}, _pins())
    assert faults == []


def test_the_tree_is_read_from_the_image(dockerfile: str) -> None:
    """Take the line that copies the Core package away, and the Broker's Record has no home to find."""
    line = "COPY operator/core/ /opt/workspace-broker/core/\n"
    faults, _ = unresolved(modules_in_the_tree(dockerfile.replace(line, "")), _pins())
    assert "workspace_broker.audit_ledger: core.recorder.ledger" in faults
    assert all(": core." in fault for fault in faults), faults
