"""No copy of our own packages may sit in the tasks venv: found by the kind check, removed by ops-tasks-venv.

On the firm's workspace (2026-12-07) the tasks venv held real, NOT editable copies of workrunner and
document_deliverables.support in its site-packages, older than the checkout. The runner's PYTHONPATH puts the checkout
first, so they were shadowed, but a child started without it would have run the old code, and nothing said
so. A plain install of the operator project (operator/pyproject.toml builds workrunner, packs and the rest)
leaves exactly that. These tests use a real venv (python -m venv) with a stale copy planted in it."""

from __future__ import annotations

import hashlib
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from document_deliverables.support import tasks_python

BIN = Path(__file__).resolve().parents[1] / "bin"
OPERATOR = Path(__file__).resolve().parents[2]
PROJECTS = {  # pyproject folder under operator: (its distribution's name, its packages), as a checkout declares
    ".": ("smd-operator", ["document_deliverables", "workrunner", "packs"]),
    "runners/tasks": ("tasks", ["tasks"]),
    "runners/jobs": ("jobs", ["jobs"]),
    "connectors/_sdk": ("operator-connector-sdk", ["operator_connector_sdk"]),
    "connectors/_contract": ("operator-records-contract", ["records_contract"]),
    "connectors/smokeball": ("smokeball-connector", ["smokeball_connector"]),
}


def _venv(tmp: Path) -> tuple[Path, Path]:
    venv = tmp / "venv"
    subprocess.run([sys.executable, "-m", "venv", "--without-pip", str(venv)], check=True)  # noqa: S603 - this python, fixed arguments
    site = next((venv / "lib").glob("python3*/site-packages"))
    return venv, site


def _checkout(tmp: Path, site: Path) -> Path:
    """A checkout whose projects declare our packages, read by the venv as editable installs read them (one
    .pth line per source folder), with the real kind check and a stand-in for every other module a kind
    imports."""
    op = tmp / "repo" / "operator"
    roots = []
    for folder, (dist, packages) in PROJECTS.items():
        root = op / folder
        root.mkdir(parents=True, exist_ok=True)
        listed = ", ".join(f'"{p}"' for p in packages)
        wheel = f"[tool.hatch.build.targets.wheel]\npackages = [{listed}]\n"
        (root / "pyproject.toml").write_text(f'[project]\nname = "{dist}"\n\n{wheel}')
        for package in packages:
            (root / package).mkdir(exist_ok=True)
            (root / package / "__init__.py").write_text("")
        for needed in {
            n for work_kind in tasks_python.NEEDED.values() for n in work_kind
        }:  # a module a kind of work needs in one
            top, _, rest = needed.partition(".")
            if top in packages and rest:
                (root / top / f"{rest.replace('.', '/')}.py").write_text("")
        if folder != ".":
            roots.append(str(root))
    for package in ("runs", "support"):
        (op / "document_deliverables" / package).mkdir()
        (op / "document_deliverables" / package / "__init__.py").write_text("")
    shutil.copy2(tasks_python.__file__, op / "document_deliverables" / "support" / "tasks_python.py")
    (op.parent / "operator" / "ops-machine").mkdir(parents=True, exist_ok=True)
    shutil.copy2(BIN.parent / "run", op.parent / "operator" / "ops-machine")  # every checkout holds its launcher
    (op / "requirements").mkdir()
    pins = op / "requirements" / "jobs.txt"
    pins.write_text("pyyaml==6.0.2 --hash=sha256:aa\n")
    venv = site.parents[2]
    (venv / tasks_python.PINS_STAMP).write_text(hashlib.sha256(pins.read_bytes()).hexdigest() + "\n")
    (site / "_ours_editable.pth").write_text("\n".join(roots) + "\n")
    for name in {n.split(".")[0] for work_kind in tasks_python.NEEDED.values() for n in work_kind} - {
        p for _, ps in PROJECTS.values() for p in ps
    }:
        (site / name).mkdir()
        (site / name / "__init__.py").write_text("")
    return op


def _plant(site: Path, owned: bool) -> Path:
    """A stale copy of workrunner in site-packages; ``owned`` puts it under an installed distribution's record,
    as a plain install of the operator project does."""
    stale = site / "workrunner"
    stale.mkdir()
    (stale / "__init__.py").write_text("")
    (stale / "api.py").write_text("OLD = True\n")
    if owned:
        info = site / "smd_operator-0.0.0.dist-info"
        info.mkdir()
        (info / "METADATA").write_text("Metadata-Version: 2.1\nName: smd-operator\nVersion: 0.0.0\n")
        (info / "RECORD").write_text(
            "workrunner/__init__.py,,\nworkrunner/api.py,,\nsmd_operator-0.0.0.dist-info/RECORD,,\n"
        )
        (info / "INSTALLER").write_text("pip\n")
    return stale


def _check(venv: Path, op: Path, *args: str, child: bool = False) -> subprocess.CompletedProcess[str]:
    """The kind check as the runner runs it (child: PYTHONPATH the operator tree, the checkout first), or as
    ops-tasks-venv does (isolated, by file)."""
    py = str(venv / "bin" / "python")
    if child:
        env = {"PATH": os.environ["PATH"], "PYTHONPATH": str(op)}
        argv = [py, "-m", "document_deliverables.support.tasks_python", *args]
        return subprocess.run(argv, cwd=op, env=env, capture_output=True, text=True, check=False)  # noqa: S603 - the venv's python, fixed arguments
    argv = [py, "-I", str(op / "document_deliverables" / "support" / "tasks_python.py"), *args]
    return subprocess.run(argv, capture_output=True, text=True, check=False)  # noqa: S603 - the venv's python, fixed arguments


def test_a_shadowed_copy_of_ours_fails_the_work_kind_check_naming_it(tmp_path: Path) -> None:
    venv, site = _venv(tmp_path)
    op = _checkout(tmp_path, site)
    assert _check(venv, op, "--check-kind", "medical_chronology", child=True).returncode == 0
    stale = _plant(site, owned=False)
    done = _check(venv, op, "--check-kind", "medical_chronology", child=True)  # the checkout comes first
    assert done.returncode == 1
    assert f"workrunner (a copy installed at {stale}" in done.stderr
    assert f"workrunner (a copy installed at {stale}" in _check(venv, op, "--check-all").stderr


def _tasks_venv(tmp: Path, venv: Path, op: Path) -> str:
    """ops-tasks-venv on the real venv, which must succeed; what it printed."""
    done = tasks_venv_run(tmp, venv, op)
    assert done.returncode == 0, done.stdout + done.stderr
    return done.stdout


def tasks_venv_run(tmp: Path, venv: Path, op: Path) -> subprocess.CompletedProcess[str]:
    """ops-tasks-venv on the real venv; uv stands in for installs, and uninstalls with the real one."""
    real = shutil.which("uv")
    if real is None:
        pytest.skip("uv is not on PATH")  # CI's substrate job sets it up; the workspace has it
    fake = tmp / "bin"
    fake.mkdir(exist_ok=True)
    (fake / "uv").write_text(
        f'#!/bin/sh\necho "$@" >> {tmp}/uv.log\ncase "$*" in *"pip uninstall"*) exec {real} "$@" ;; esac\n'
    )
    (fake / "uv").chmod(0o755)
    env = {"PATH": f"{fake}:{os.environ['PATH']}", "OPS_TASKS_VENV": str(venv), "HOME": str(tmp)}
    argv = [str(BIN / "ops-tasks-venv"), str(op.parent)]
    return subprocess.run(argv, env=env, capture_output=True, text=True, check=False)  # noqa: S603 - the script under test


@pytest.mark.parametrize("owned", [False, True], ids=["a-loose-folder", "an-installed-distribution"])
def test_ops_tasks_venv_removes_a_copy_and_a_healthy_venv_with_one_is_not_current(tmp_path: Path, owned: bool) -> None:
    venv, site = _venv(tmp_path)
    op = _checkout(tmp_path, site)
    assert "jobs venv current" in _tasks_venv(tmp_path, venv, op)  # healthy: nothing touched
    stale = _plant(site, owned)
    said = _tasks_venv(tmp_path, venv, op)
    assert "tasks venv ready" in said and "removed installed copy" in said  # not "current" with a copy in it
    assert not stale.exists()
    assert _check(venv, op, "--copies").stdout.strip() == ""
    assert _check(venv, op, "--check-kind", "medical_chronology", child=True).returncode == 0
