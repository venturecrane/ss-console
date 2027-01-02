"""What of ``document_deliverables`` and ``packs`` a seat is shipped, and that it can run there (2027-01-01).

A seat's tasks python holds one wheel of ours and its pins: no checkout, no Broker, no ``core``. So a module the task
runner imports must be in that wheel, and so must everything that one imports. ``runners/tasks/seat_shipped.py`` works out
which files those are; here the answer is held to what the wheel takes, what a change to it publishes, and what a seat has."""

from __future__ import annotations

import ast
import os
import runpy
import shutil
import subprocess
import sys
import types
from pathlib import Path
from typing import Any

import pytest
from bin.lib.fleet.runner import CommandRunner
from bin.lib.fleet.work_kind_validate import WorkKindValidator
from bin.lib.work_kind_fingerprints import seat_shipped
from bin.tests.fleet_fakes import FakeR2
from document_deliverables.support.tasks_python import PINS

OPERATOR = Path(__file__).resolve().parents[2]
REPO = OPERATOR.parent
RUNNER = OPERATOR / "runners" / "tasks"
#: What the workflows read their lists of paths with.
WORKFLOWS = runpy.run_path(str(OPERATOR / "bin/substrate-paths-changed.py"))
BUNDLE_PATHS = WORKFLOWS["load_patterns"](REPO / ".github/operator-bundle-paths.txt")
#: What a seat's tasks python has of ours beside the wheel of the runner.
CONNECTORS = {"smokeball_connector", "operator_connector_sdk", "records_contract"}
#: The pins whose import name is not their own.
IMPORTED_AS = {
    "beautifulsoup4": "bs4",
    "pillow": "PIL",
    "python-dateutil": "dateutil",
    "python-docx": "docx",
    "pyyaml": "yaml",
    "rtfde": "RTFDE",
}
#: The runner's own reach for a module of a skill, whose folder it puts on the path itself (library_setup/stock.py).
FROM_A_SKILL = {("tasks.library_setup.stock", "establish_intake")}


def pins() -> set[str]:
    lines = WORKFLOWS["load_patterns"](PINS)
    names = {x.partition("==")[0].partition("[")[0].lower() for x in lines if "==" in x}
    return {IMPORTED_AS.get(n, n.replace("-", "_")) for n in names}


def not_on_a_seat(seat: Any) -> list[tuple[str, str]]:
    """Each import, by a module that runs on a seat, of something a seat's tasks python does not hold."""
    held = {"tasks", *seat_shipped.SHIPPED, *CONNECTORS, *pins(), *sys.stdlib_module_names}
    return sorted(e for e in seat.edges - FROM_A_SKILL if e[1].split(".")[0] not in held)


def unpublished(files: list[str], listed: list[str]) -> list[str]:
    """The folders shipped whose change would publish no bundle, by the workflow's list of paths."""
    return seat_shipped.folders([f for f in files if not WORKFLOWS["relevant_paths"]([f"operator/{f}"], listed)])


def taken_by_the_wheel(operator: Path, monkeypatch: pytest.MonkeyPatch, version: str = "standard") -> dict[str, str]:
    """What the wheel's own build adds to ``tasks``: ``hatch_build.py`` itself, with hatchling's base class stood in for."""
    names = "hatchling", "hatchling.builders", "hatchling.builders.hooks", "hatchling.builders.hooks.plugin"
    for name in names:
        monkeypatch.setitem(sys.modules, name, types.ModuleType(name))
    interface: Any = types.ModuleType("interface")
    interface.BuildHookInterface = object
    monkeypatch.setitem(sys.modules, "hatchling.builders.hooks.plugin.interface", interface)
    made: dict[str, Any] = {}
    exec(compile((RUNNER / "hatch_build.py").read_text(encoding="utf-8"), "hatch_build.py", "exec"), made)  # noqa: S102 - this repo's own build step
    hook = made["SeatShipped"]()
    hook.root = str(operator / "runners/tasks")
    data: dict[str, Any] = {"force_include": {}}
    hook.initialize(version, data)
    return data["force_include"]


#: What a seat is shipped today: the runner's own pointers lead there, so a copy of the runner is laid beside it.
AS_IT_IS = seat_shipped.walk(OPERATOR).files


def moved(at: Path, body: str = "", importer: str = "tasks/textcache.py") -> Path:
    """An operator folder whose runner has moved one module to ``document_deliverables/limits``, a pointer left behind."""
    here = ("__pycache__", ".venv", "*.pyc")
    shutil.copytree(RUNNER, at / "runners/tasks", ignore=shutil.ignore_patterns(*here, "tests"))
    limits = at / "document_deliverables/limits"
    (limits / "forms").mkdir(parents=True)
    (limits / "tests").mkdir()
    (limits / "screens").mkdir()
    (at / "packs").mkdir()
    for name in AS_IT_IS:
        (at / name).parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(OPERATOR / name, at / name)
    for name in ("limits/__init__.py", "limits/beside.py", "limits/tests/test_x.py", "tool.py"):
        (at / "document_deliverables" / name).write_text("")
    (limits / "screens/only_here.py").write_text("")
    (limits / "forms/table.json").write_text("{}")
    (limits / "hours.py").write_text(f"HOURS = 8\n\n\ndef late():\n    {body or 'return HOURS'}\n")
    (at / "runners/tasks" / importer).write_text(
        'if __name__ == "__main__":\n    import runpy\n\n'
        '    runpy.run_module("document_deliverables.limits.hours", run_name="__main__")\n'
        "else:\n    import importlib\n    import sys\n\n"
        '    sys.modules[__name__] = importlib.import_module("document_deliverables.limits.hours")\n'
    )
    return at


WHOLE = [
    "document_deliverables/limits/__init__.py",
    "document_deliverables/limits/beside.py",
    "document_deliverables/limits/forms/table.json",
    "document_deliverables/limits/hours.py",
]


# -- this tree --------------------------------------------------------------------------------------------------------


def test_all_a_seat_is_shipped_runs_on_what_a_seat_has() -> None:
    seat = seat_shipped.walk(OPERATOR)
    assert seat.missing == set()
    assert not_on_a_seat(seat) == []
    print("shipped:", seat_shipped.folders(seat.files) or "nothing yet")


def test_the_wheel_takes_every_file_shipped(monkeypatch: pytest.MonkeyPatch) -> None:
    files = seat_shipped.walk(OPERATOR).files
    assert taken_by_the_wheel(OPERATOR, monkeypatch) == {str(OPERATOR / f): f for f in files}


def test_a_change_to_what_is_shipped_publishes_a_bundle() -> None:
    """Without its line a fix there reaches the workspaces and no seat, and nothing says so."""
    assert unpublished(seat_shipped.walk(OPERATOR).files, BUNDLE_PATHS) == [], (
        "add `operator/<folder>/**` for each to .github/operator-bundle-paths.txt"
    )


@pytest.mark.parametrize(("module", "names"), sorted(seat_shipped.WORKSPACE_ONLY))
def test_an_import_only_a_workspace_runs_is_still_made_and_inside_a_function(module: str, names: str) -> None:
    """One made as the module loads would stop a seat; one gone is an excuse for nothing."""
    tree = ast.parse(seat_shipped.modules_of(OPERATOR, module.split(".")[0])[module].read_text(encoding="utf-8"))
    made = {id(n) for n in ast.walk(tree) if isinstance(n, ast.ImportFrom) and n.module == names}
    late = {id(n) for f in ast.walk(tree) if isinstance(f, ast.FunctionDef) for n in ast.walk(f)}
    assert made and made <= late


# -- a module moved ---------------------------------------------------------------------------------------------------


def test_a_moved_module_ships_its_folder_and_no_other(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Its own files, and a folder below that holds no code. Not a test, not a folder of code nothing asks for, not the
    package's other modules. FALSIFIER: an editable install, which takes none: a workspace reads its checkout."""
    operator = moved(tmp_path)
    seat = seat_shipped.walk(operator)
    assert seat.files == sorted([*AS_IT_IS, *WHOLE]) and not_on_a_seat(seat) == []
    assert sorted(taken_by_the_wheel(operator, monkeypatch).values()) == seat.files
    assert taken_by_the_wheel(operator, monkeypatch, "editable") == {}
    # FALSIFIER: the workflow's list as it is today names no such folder; with its line it does.
    assert unpublished(seat.files, BUNDLE_PATHS) == [
        "document_deliverables/limits",
        "document_deliverables/limits/forms",
    ]
    lines = ["operator/document_deliverables/limits/**"]
    assert unpublished(seat.files, [*BUNDLE_PATHS, *lines]) == []


@pytest.mark.parametrize(
    "body",
    [
        "from workspace_broker import handed",
        "import workspace_broker.handed",
        "from core.recorder import ledger",
        "from bin.lib import seat_names",
        "import dateparser",
    ],
)
def test_shipped_code_that_reaches_for_what_no_seat_has_is_found(tmp_path: Path, body: str) -> None:
    """FALSIFIER: a planted import of the Broker, inside a function, in code the runner only points at."""
    said = not_on_a_seat(seat_shipped.walk(moved(tmp_path, body)))
    assert [name for name, _ in said] == ["document_deliverables.limits.hours"]


def test_what_shipped_code_imports_is_shipped_too(tmp_path: Path) -> None:
    assert (
        "document_deliverables/tool.py"
        in seat_shipped.walk(moved(tmp_path / "a", "from document_deliverables import tool")).files
    )
    below = seat_shipped.walk(moved(tmp_path / "b", "from document_deliverables.limits.screens import only_here"))
    assert "document_deliverables/limits/screens/only_here.py" in below.files


@pytest.mark.parametrize(
    ("body", "gone"),
    [
        ("from document_deliverables.gone import x", "document_deliverables.gone"),
        ("from .gone import x", "document_deliverables.limits.gone"),
        ("from . import gone", "document_deliverables.limits.gone"),
    ],
)
def test_an_import_of_a_module_that_is_not_there_stops_the_build(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, body: str, gone: str
) -> None:
    """A module moved with its ``from . import x`` as it was asks its new folder for what stayed in the old one."""
    operator = moved(tmp_path, body)
    assert seat_shipped.walk(operator).missing == {("document_deliverables.limits.hours", gone)}
    with pytest.raises(RuntimeError, match="does not hold"):
        taken_by_the_wheel(operator, monkeypatch)


# -- the checks off the seat, which read import-roots -----------------------------------------------------------------


def _off_the_seat(repo: Path, module: str) -> subprocess.CompletedProcess[str]:
    """``module`` imported with what ``import-roots`` names on the path, as the publishers put it there."""
    roots = [str(repo / line) for line in WORKFLOWS["load_patterns"](repo / "operator/runners/tasks/import-roots")]
    return subprocess.run(  # noqa: S603 - this python, on this test's own tree
        [sys.executable, "-P", "-S", "-c", f"import {module} as m; print(m.HOURS)"],
        env={"PATH": "/usr/bin:/bin", "PYTHONPATH": os.pathsep.join(roots)},
        cwd="/",
        capture_output=True,
        text=True,
        check=False,
    )


def test_what_import_roots_adds_takes_the_name_of_nothing_a_kind_imports() -> None:
    """These roots come before the standard library and the pins, so a ``json.py`` at the top of one would be imported for
    the real one off the seat, and not on it. FALSIFIER: the runner's own root, whose ``tasks`` is such a name."""

    def taken(root: str) -> set[str]:
        names = {p.stem for p in (REPO / root).iterdir() if p.suffix == ".py" or p.is_dir()}
        return names & {"tasks", *CONNECTORS, *pins(), *sys.stdlib_module_names}

    assert taken("operator/runners/tasks") == {"tasks"}
    for root in ("operator/runners/tasks/beside", "operator/document_deliverables", "operator/packs"):
        assert taken(root) == set(), root


def test_a_moved_module_answers_off_the_seat_and_the_broker_does_not(tmp_path: Path) -> None:
    """FALSIFIER: the whole operator folder on the path, and a kind that imports the Broker passes here and fails there."""
    moved(tmp_path / "operator", "return 8")
    broker = tmp_path / "operator/workspace_broker"
    broker.mkdir()
    (broker / "__init__.py").write_text("")
    done = _off_the_seat(tmp_path, "tasks.textcache")
    assert done.stdout.strip() == "8", done.stderr
    with (tmp_path / "operator/document_deliverables/limits/hours.py").open("a") as fh:
        fh.write("import workspace_broker\n")
    done = _off_the_seat(tmp_path, "tasks.textcache")
    assert done.returncode and "No module named 'workspace_broker'" in done.stderr


@pytest.mark.parametrize("named", [True, False], ids=["as listed", "FALSIFIER: without the two folders' lines"])
def test_a_releases_own_validator_is_asked_when_it_has_moved(tmp_path: Path, named: bool) -> None:
    """The release's preflight takes the listed paths out of the release and runs the kind's validator from them alone."""
    operator = moved(tmp_path / "operator", importer="tasks/litigation/firm.py")
    home = operator / "document_deliverables/limits/hours.py"
    home.write_text("def validate(data):\n    return [] if data.get('good') else ['bad']\n")
    roots = operator / "runners/tasks/import-roots"
    if not named:
        last = ("operator/document_deliverables", "operator/packs")
        roots.write_text("\n".join(x for x in roots.read_text().splitlines() if x not in last) + "\n")
    git = [
        "git",
        "-C",
        str(tmp_path),
        "-c",
        "user.name=t",
        "-c",
        "user.email=t@example.test",
        "-c",
        "commit.gpgsign=false",
    ]
    for argv in (["init", "-q"], ["add", "-A"], ["commit", "-q", "--no-verify", "-m", "x"]):
        subprocess.run([*git, *argv], check=True, capture_output=True)  # noqa: S603 - fixed git argv, this test's own tree
    sha = subprocess.run([*git, "rev-parse", "HEAD"], check=True, capture_output=True, text=True).stdout.strip()  # noqa: S603 - fixed git argv, on this test's own tree
    r2 = FakeR2()
    asked = WorkKindValidator(CommandRunner(), tmp_path, r2)
    for said, answer in ((b"good: 1\n", True), (b"good: 0\n", False)):
        r2.objects["vaults/acme/litigation/litigation-firm.yaml"] = said
        assert asked.validates("acme", "litigation", sha) is (answer if named else None)
