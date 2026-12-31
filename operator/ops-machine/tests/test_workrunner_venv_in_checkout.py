"""A copy of ours in the jobs venv is found where the workspace keeps that venv: INSIDE the checkout.

On the firm's workspace (2026-12-08, after the copy check shipped) the jobs venv still held real
`workrunner/` and `document_deliverables/support/` folders and an `smd_operator` dist-info, yet ops-tasks-venv said
"jobs venv current" and the lane check passed. The venv is operator/runners/tasks/.venv, so everything
installed in it resolves inside the operator tree, and "inside the tree" was what the checks took for the
checkout's own source. The earlier tests built their venv beside the checkout, never in it.

A package's source is the folder its project builds it from (lane_python.our_sources), never merely a path
under the checkout. These build the real shape with real uv (a real wheel of a project that declares our packages, installed
into a venv at runners/tasks/.venv), then run the real lane check and the real ops-tasks-venv on it."""

from __future__ import annotations

import importlib.util
import shutil
import subprocess
import sys
from pathlib import Path

import pytest


def _helpers():  # type: ignore[no-untyped-def]
    """The real-venv helpers of test_workrunner_venv_copies.py (this suite imports by path, not by name)."""
    path = Path(__file__).with_name("test_workrunner_venv_copies.py")
    spec = importlib.util.spec_from_file_location("venv_copies_helpers", path)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


_h = _helpers()
_check, _checkout, jobs_venv_run = _h._check, _h._checkout, _h.jobs_venv_run
OURS = ("workrunner", "workrunner_adapters")  # what the workspace's venv held


def _uv(*args: str) -> None:
    uv = shutil.which("uv")
    if uv is None:
        pytest.skip("uv is not on PATH")  # CI's substrate job sets it up; the workspace has it
    subprocess.run([uv, *args], check=True, capture_output=True, text=True)  # noqa: S603 - the uv on PATH, with arguments this test fixes


def _venv_in_checkout(tmp: Path) -> tuple[Path, Path, Path]:
    """The jobs venv where ops-tasks-venv makes it (operator/runners/tasks/.venv), made by real uv, and a
    checkout around it whose root project builds a real wheel of our packages."""
    op = tmp / "repo" / "operator"
    venv = op / "runners" / "tasks" / ".venv"
    venv.parent.mkdir(parents=True)
    _uv("venv", "-q", "--python", sys.executable, str(venv))
    site = next((venv / "lib").glob("python3*/site-packages"))
    _checkout(tmp, site)
    listed = ", ".join(f'"{p}"' for p in ("workrunner", "workrunner_adapters", "packs"))
    (op / "pyproject.toml").write_text(
        '[project]\nname = "smd-operator"\nversion = "0.0.0"\n\n'
        '[build-system]\nrequires = ["hatchling"]\nbuild-backend = "hatchling.build"\n\n'
        f"[tool.hatch.build.targets.wheel]\npackages = [{listed}]\n"
    )
    return op, venv, site


@pytest.mark.parametrize("shape", ["installed", "left-behind"])
def test_a_copy_in_the_jobs_venv_inside_the_checkout_is_found_and_removed(tmp_path: Path, shape: str) -> None:
    """``installed``: a plain (not editable) install of the operator project, its dist-info owning the folders.
    ``left-behind``: that install, then an editable one (the dist-info now says editable and lists no folder),
    with the old folders back in site-packages as the workspace has them, owned by nothing. Either way the
    copies are listed, the lane check fails naming them, and ops-tasks-venv removes them; the checkout's own
    source still passes."""
    op, venv, site = _venv_in_checkout(tmp_path)
    py = str(venv / "bin" / "python")
    _uv("pip", "install", "-q", "--python", py, "--no-deps", str(op))
    assert all((site / name / "__init__.py").exists() for name in OURS)  # real folders, from a real wheel
    if shape == "left-behind":
        kept = tmp_path / "kept"
        for name in OURS:
            shutil.copytree(site / name, kept / name)
        _uv("pip", "install", "-q", "--python", py, "--no-deps", "-e", str(op))
        for name in OURS:
            shutil.copytree(kept / name, site / name)
        assert '"editable":true' in (site / "smd_operator-0.0.0.dist-info" / "direct_url.json").read_text()

    listed = _check(venv, op, "--copies").stdout.splitlines()
    if shape == "installed":  # its own distribution owns the folders: it is uninstalled
        assert listed == ["dist smd-operator"], listed
    else:  # owned by nothing: each folder goes
        assert listed == [f"path {site / name}" for name in OURS], listed
    check_all = _check(venv, op, "--check-all")
    assert check_all.returncode == 1
    assert all(f"{name} (a copy installed at {site / name}" in check_all.stderr for name in OURS)

    done = jobs_venv_run(tmp_path, venv, op)
    assert done.returncode == 0 and "jobs venv ready" in done.stdout, done.stdout + done.stderr
    assert "removed installed copy" in done.stdout
    assert not any((site / name).exists() for name in OURS)
    assert _check(venv, op, "--copies").stdout.strip() == ""
    assert _check(venv, op, "--check-all").returncode == 0
    assert _check(venv, op, "--check-kind", "medical_chronology", child=True).returncode == 0


def test_a_link_to_the_source_is_not_a_copy_and_a_link_elsewhere_in_the_checkout_is(tmp_path: Path) -> None:
    """In the venv inside the checkout: a link in site-packages whose target is the folder the project builds
    workrunner from is the checkout's own source, not a copy. A link to another folder under the checkout (a
    build tree, say) is not the source, so it is a copy, though it resolves inside the checkout."""
    op, venv, site = _venv_in_checkout(tmp_path)
    (site / "workrunner").symlink_to(op / "workrunner", target_is_directory=True)
    assert _check(venv, op, "--copies").stdout.strip() == ""
    assert _check(venv, op, "--check-all").returncode == 0
    built = op / "build" / "lib" / "document_deliverables" / "support"
    built.mkdir(parents=True)
    (built / "__init__.py").write_text("")
    (site / "document_deliverables" / "support").symlink_to(built, target_is_directory=True)
    assert _check(venv, op, "--copies").stdout.strip() == f"path {site / 'workrunner_adapters'}"
    assert _check(venv, op, "--check-all").returncode == 1


def _source_files(op: Path) -> list[Path]:
    """Every file of the checkout's own source of workrunner (what an uninstall must never reach)."""
    return sorted(p for p in (op / "workrunner").rglob("*") if p.is_file())


@pytest.mark.parametrize("linked", ["workrunner", "document_deliverables/runs/core"], ids=["top-level", "nested"])
def test_an_uninstall_that_would_delete_through_a_link_into_the_source_is_held(tmp_path: Path, linked: str) -> None:
    """The review's shape (2026-12-08): a plain install of the operator project, then a folder its record owns
    replaced by a link into the checkout's source (a hand "fix"), at the top or deeper. Uninstalling the
    distribution would delete every file its record lists through that link, the source among them. So it is
    listed as a conflict, never `dist`, ops-tasks-venv stops on it, and every source file is still there."""
    op, venv, site = _venv_in_checkout(tmp_path)
    for rel in ("core/__init__.py", "core/runner.py", "api.py"):
        (op / "workrunner" / rel).parent.mkdir(parents=True, exist_ok=True)
        (op / "workrunner" / rel).write_text("SOURCE = True\n")
    _uv("pip", "install", "-q", "--python", str(venv / "bin" / "python"), "--no-deps", str(op))
    shutil.rmtree(site / linked)
    (site / linked).symlink_to(op / linked, target_is_directory=True)
    before = _source_files(op)
    assert len(before) == 4

    listed = _check(venv, op, "--copies").stdout.splitlines()
    assert listed and all(line.startswith("conflict ") for line in listed), listed
    assert all(line.endswith(" smd-operator (its files reach outside site-packages)") for line in listed), listed

    done = jobs_venv_run(tmp_path, venv, op)
    assert done.returncode == 1 and "installed copies remain" in done.stderr, done.stdout + done.stderr
    uv_log = tmp_path / "uv.log"
    assert not uv_log.exists() or "uninstall" not in uv_log.read_text()  # uv was asked nothing to remove
    assert _source_files(op) == before
    assert all(path.read_text() == "SOURCE = True\n" for path in before if path.name != "__init__.py")
