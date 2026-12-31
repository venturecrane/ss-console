"""What was begun before a workspace pulled the move of these folders goes on after it, by the names it was begun with.

An agent's session was told `python -m eight.tool`; a run whose driver is still going starts its next step with
`-m workrunner.core.child`; a page written down before says `workrunner_adapters`. Each old package is one call of
``support/old_names.py``. FALSIFIER: empty any one of the three ``__init__`` files.

A whole request and a whole run begun by the code before the move, killed at each step and finished by this code, were
run by hand on 2026-12-30: what they keep on disk says no module's name, which the last two tests here hold.
"""

from __future__ import annotations

import importlib.util
import os
import shutil
import subprocess
import sys
import time
from pathlib import Path

import pytest

from document_deliverables.plumbing import take
from document_deliverables.runs.core import executor, store
from document_deliverables.runs.tests import _support
from document_deliverables.tests.stand import Stand

OPERATOR = Path(__file__).resolve().parents[3]
SYSTEM = OPERATOR / "document_deliverables"
OLD = {"eight": SYSTEM, "workrunner": SYSTEM / "runs", "workrunner_adapters": SYSTEM / "support"}
#: What an agent, a script or a saved page started by its old name: a program of each package, and one deep in it.
PROGRAMS = ("eight.tool", "eight.coordinator", "eight.supervisor", "workrunner_adapters.row_tools",
            "workrunner_adapters.stock_keeper", "workrunner_adapters.prepare_matter")  # fmt: skip


def _python(*args: str, at: Path = OPERATOR, **env: str) -> subprocess.CompletedProcess[str]:
    path = f"{at}:{at / 'runners' / 'tasks'}:{os.environ.get('PYTHONPATH', '')}"
    return subprocess.run(  # noqa: S603 - this interpreter, with arguments a test fixes
        [sys.executable, "-P", *args], cwd=at, env={**os.environ, "PYTHONPATH": path, **env},
        capture_output=True, text=True, timeout=120, check=False,
    )  # fmt: skip


@pytest.mark.parametrize("old", sorted(OLD))
def test_every_module_is_found_by_its_old_name_and_is_the_one_file(old: str) -> None:
    __import__(old)
    moved = [p for p in OLD[old].rglob("*.py") if "tests" not in p.parts and p.name != "__init__.py"]
    inside = [p for p in moved if old != "eight" or not {"runs", "support", "pickup"} & set(p.parts)]
    assert len(inside) > 5
    for path in inside:
        name = ".".join([old, *path.relative_to(OLD[old]).with_suffix("").parts])
        spec = importlib.util.find_spec(name)
        assert spec is not None and spec.origin == str(path), name


def test_one_module_under_both_names_so_a_patch_or_a_class_of_one_is_the_others() -> None:
    said = _python(
        "-c",
        "from workrunner_adapters import handed; import workrunner.core.states as s; from eight.plumbing import ops\n"
        "import document_deliverables.support.handed as h, document_deliverables.runs.core.states as t\n"
        "from document_deliverables.plumbing import ops as o\nprint(handed is h, s is t, ops is o, s.__spec__.name)",
    )
    assert said.stdout.split() == ["True", "True", "True", "document_deliverables.runs.core.states"], said.stderr


@pytest.mark.parametrize("name", PROGRAMS)
def test_a_program_started_by_its_old_name_says_what_the_new_one_says(name: str) -> None:
    old, _, rest = name.partition(".")
    now = ".".join(["document_deliverables", *OLD[old].relative_to(SYSTEM).parts, rest])
    said, same = _python("-m", name, "--help"), _python("-m", now, "--help")
    assert said.returncode == same.returncode and "No module" not in said.stderr, said.stderr
    assert said.stdout.replace(name, now) == same.stdout and (said.stdout or said.stderr)


def test_a_name_that_was_never_there_is_still_an_error() -> None:
    said = _python("-m", "eight.no_such_thing")
    assert said.returncode == 1 and "No module named" in said.stderr


def test_what_a_pull_leaves_in_an_old_folder_is_never_read(tmp_path: Path) -> None:
    """git leaves the ignored ``__pycache__`` of a moved folder. A source file left there by hand is not read either."""
    at = tmp_path / "operator"
    for old in OLD:
        shutil.copytree(OPERATOR / old, at / old)
        (at / old / "__pycache__").mkdir(exist_ok=True)
        (at / old / "__pycache__" / "tool.cpython-313.pyc").write_bytes(b"not code")
    (at / "eight" / "tool.py").write_text("raise SystemExit('the old file ran')\n")
    (at / "document_deliverables").symlink_to(SYSTEM, target_is_directory=True)
    for rest in ("packs", "runners"):
        (at / rest).symlink_to(OPERATOR / rest, target_is_directory=True)
    said = _python("-m", "eight.tool", "--help", at=at)
    assert "the old file ran" not in said.stderr and "usage" in said.stdout, said.stderr


def test_a_run_whose_driver_began_before_the_pull_starts_its_next_step_by_the_old_name(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from document_deliverables.runs.core.runner import Runner

    old = tuple(
        "workrunner.core.child" if a == "document_deliverables.runs.core.child" else a for a in executor.CHILD_ARGV
    )
    assert old != executor.CHILD_ARGV
    monkeypatch.setattr(executor, "CHILD_ARGV", old)
    rt = _support.make_runtime(tmp_path)
    task = _support.submit(rt, "scripted", {"label": "a"})
    runner = Runner(rt, slots=1)
    runner.start()
    try:
        for _ in range(600):
            runner.tick()
            time.sleep(0.05)
            if store.task(rt.store.conn, task)["state"] == "finished":
                break
        assert store.task(rt.store.conn, task)["state"] == "finished"
    finally:
        runner.close()
    _says_no_module(tmp_path, but="kinds")


def test_what_a_request_keeps_says_no_modules_name(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    stand = Stand(tmp_path, monkeypatch)
    stand.makes()
    assert stand.go() == "filed" and (stand.rec.dir / "state.json").exists() and take.route(stand.row_home)
    _says_no_module(stand.home)


def _says_no_module(at: Path, but: str = "") -> None:
    names = [b"workrunner_adapters", b"workrunner.core", b"eight.", b"document_deliverables"]
    held = [p for p in at.rglob("*") if p.is_file() and (not but or but not in p.relative_to(at).parts)]
    assert held
    assert [(p.name, n) for p in held for n in names if n in p.read_bytes()] == []
