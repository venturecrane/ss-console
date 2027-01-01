"""How removing a copy of ours from the tasks venv can go wrong, each made to happen (the review of the change,
2026-12-07): a removal that fails is never swallowed, a third party's folder that shares one of our names is
never removed, nothing outside a package folder is ever listed, and a project file that says something odd adds
nothing. Real venvs, built as in test_workrunner_venv_copies.py."""

from __future__ import annotations

import os
import stat
from pathlib import Path

import importlib.util

import pytest

from document_deliverables.support import tasks_python


def _helpers():  # type: ignore[no-untyped-def]
    """The real-venv helpers of test_workrunner_venv_copies.py (this suite imports by path, not by name)."""
    path = Path(__file__).with_name("test_workrunner_venv_copies.py")
    spec = importlib.util.spec_from_file_location("venv_copies_helpers", path)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


_h = _helpers()
_check, _checkout, _tasks_venv, _plant, _venv, tasks_venv_run = (
    _h._check, _h._checkout, _h._tasks_venv, _h._plant, _h._venv, _h.tasks_venv_run
)  # fmt: skip
STAMP = tasks_python.PINS_STAMP


def _uv_log(tmp: Path) -> str:
    """What uv was asked (no file when it was asked nothing)."""
    log = tmp / "uv.log"
    return log.read_text() if log.exists() else ""


def _dist(site: Path, dist: str, files: dict[str, str]) -> None:
    """A non-editable distribution installed in site-packages, its record listing ``files``."""
    for rel, body in files.items():
        (site / rel).parent.mkdir(parents=True, exist_ok=True)
        (site / rel).write_text(body)
    info = site / f"{dist}-1.0.dist-info"
    info.mkdir()
    (info / "METADATA").write_text(f"Metadata-Version: 2.1\nName: {dist}\nVersion: 1.0\n")
    records = [*files, f"{info.name}/RECORD", f"{info.name}/METADATA"]
    (info / "RECORD").write_text("".join(f"{r},,\n" for r in records))
    (info / "INSTALLER").write_text("pip\n")


def _unremovable(folder: Path) -> Path:
    """A folder rm -rf cannot empty: a file inside a subfolder this user may not write."""
    sub = folder / "held"
    sub.mkdir(parents=True)
    (sub / "x.py").write_text("")
    sub.chmod(stat.S_IRUSR | stat.S_IXUSR)
    return sub


@pytest.fixture(autouse=True)
def _writable_again(tmp_path: Path):  # type: ignore[no-untyped-def]
    yield
    for root, dirs, _ in os.walk(tmp_path):
        for d in dirs:
            os.chmod(os.path.join(root, d), 0o755)


@pytest.mark.parametrize("first", [True, False], ids=["unremovable-first", "unremovable-last"])
def test_a_copy_that_cannot_be_removed_stops_the_refresh_named_before_any_install(tmp_path: Path, first: bool) -> None:
    """R3, R3b: wherever the unremovable copy is listed, the refresh exits 1 naming it and installs nothing;
    the copy that could go, goes. The pins' stamp is left as it was: removing copies never changes which pins
    are installed, so the venv is not reported as holding other pins."""
    venv, site = _venv(tmp_path)
    op = _checkout(tmp_path, site)
    held = site / ("packs" if first else "workrunner")  # sorted: packs is listed before workrunner
    (held / "__init__.py").parent.mkdir(parents=True, exist_ok=True)
    (held / "__init__.py").write_text("")
    _unremovable(held)
    stamped = (venv / STAMP).read_text()
    other = _plant(site, owned=False) if first else site / "packs"
    if not first:
        other.mkdir()
        (other / "__init__.py").write_text("")
    done = tasks_venv_run(tmp_path, venv, op)
    assert done.returncode == 1, done.stdout
    assert f"could not remove installed copy: {held}" in done.stdout
    assert f"path {held}" in done.stderr and "not refreshed" in done.stderr
    assert (venv / STAMP).read_text() == stamped and "tasks venv ready" not in done.stdout
    assert not other.exists()  # the one that could go, went
    assert "--require-hashes" not in _uv_log(tmp_path)  # nothing installed


def test_a_file_an_uninstall_leaves_behind_is_removed_too(tmp_path: Path) -> None:
    """R2: the distribution's record does not list every file in the copy; the folder still goes."""
    venv, site = _venv(tmp_path)
    op = _checkout(tmp_path, site)
    stale = _plant(site, owned=True)
    (stale / "leftover_cache.json").write_text("{}")
    said = _tasks_venv(tmp_path, venv, op)
    assert "tasks venv ready" in said and not stale.exists()
    assert _check(venv, op, "--check-kind", "medical_chronology", child=True).returncode == 0


def test_a_third_partys_folder_with_one_of_our_names_is_never_removed(tmp_path: Path) -> None:
    """R1: a distribution that is not one of our projects ships a top-level `packs`. It is reported as a
    conflict naming both, the check fails, and the refresh stops without uninstalling anything of it."""
    venv, site = _venv(tmp_path)
    op = _checkout(tmp_path, site)
    _dist(site, "sloppy", {"packs/__init__.py": "", "sloppy/__init__.py": "REAL = 1\n"})
    assert _check(venv, op, "--copies").stdout.strip() == f"conflict {site / 'packs'} sloppy"
    check = _check(venv, op, "--check-kind", "medical_chronology", child=True)
    assert check.returncode == 1 and "owned by the distribution sloppy" in check.stderr
    done = tasks_venv_run(tmp_path, venv, op)
    assert done.returncode == 1 and "conflict" in done.stderr
    assert (site / "sloppy" / "__init__.py").exists() and (site / "packs").exists()  # nothing of it removed
    assert "uninstall" not in _uv_log(tmp_path)


def test_a_refresh_stopped_by_a_conflict_leaves_the_held_task_naming_only_the_conflict(tmp_path: Path) -> None:
    """The refresh stops on a conflict before it installs anything, so the pins installed are still this
    checkout's: the kind check the task is held on names the conflict and not requirements/jobs.txt, which would
    send SMD to the pins first."""
    venv, site = _venv(tmp_path)
    op = _checkout(tmp_path, site)
    _dist(site, "sloppy", {"packs/__init__.py": "", "sloppy/__init__.py": ""})
    assert tasks_venv_run(tmp_path, venv, op).returncode == 1
    check = _check(venv, op, "--check-kind", "medical_chronology", child=True)
    assert check.returncode == 1 and "owned by the distribution sloppy" in check.stderr
    assert "requirements/jobs.txt" not in check.stderr, check.stderr


def test_a_project_file_naming_no_package_folder_lists_nothing_outside_one(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A packages entry of "." or a path, or a string where a list belongs, names no package: site-packages
    itself, or a folder that is not its direct child, is never listed for removal."""
    op = tmp_path / "operator"
    (op / "runners" / "odd").mkdir(parents=True)
    (op / "pyproject.toml").write_text('[tool.hatch.build.targets.wheel]\npackages = [".", "", "../x", "a/b"]\n')
    (op / "runners" / "odd" / "pyproject.toml").write_text('[tool.hatch.build.targets.wheel]\npackages = "jobs"\n')
    site = tmp_path / "site"
    (site / "b").mkdir(parents=True)
    monkeypatch.setattr(tasks_python, "OPERATOR", op)
    monkeypatch.setattr(tasks_python, "_sites", lambda: [site])
    assert tasks_python.our_packages() == {"b", "x"}  # a path names its last folder; ".", "" and "tasks" none
    assert tasks_python.installed_copies() == [("b", site / "b")]
    assert all(path.parent == site and path.name for _, path in tasks_python.installed_copies())


def test_only_a_direct_child_of_site_packages_is_ever_listed(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """The names installed_copies looks for come only from our_projects, which keeps a plain identifier: a
    project that names site-packages itself ("", "."), its parent (".."), or a folder below a child, lists
    nothing for removal, whatever is installed there."""
    op = tmp_path / "operator"
    op.mkdir()
    (op / "pyproject.toml").write_text('[tool.hatch.build.targets.wheel]\npackages = ["", ".", "..", "sub/.."]\n')
    site = tmp_path / "site"
    (site / "sub").mkdir(parents=True)
    monkeypatch.setattr(tasks_python, "OPERATOR", op)
    monkeypatch.setattr(tasks_python, "_sites", lambda: [site])
    assert tasks_python.installed_copies() == []


def test_a_pin_that_ships_one_of_our_names_is_found_and_a_clean_venv_is_not(tmp_path: Path) -> None:
    """CI's check on the venv it builds from the pins (--pin-collisions): a distribution that is not one of our
    projects and ships a top-level `packs` folder, or a `jobs.py` module, fails it naming both; our own
    distributions, an editable one and stand-ins that are no distribution pass."""
    venv, site = _venv(tmp_path)
    op = _checkout(tmp_path, site)
    _plant(site, owned=True)  # ours: smd-operator ships workrunner
    clean = _check(venv, op, "--pin-collisions")
    assert clean.returncode == 0 and clean.stdout == "", clean.stdout + clean.stderr
    _dist(site, "sloppy", {"packs/__init__.py": "", "jobs.py": "", "sloppy/__init__.py": ""})
    found = _check(venv, op, "--pin-collisions")
    assert found.returncode == 1
    assert found.stdout.splitlines() == [
        "jobs is shipped by the distribution sloppy, not one of this checkout's projects",
        "packs is shipped by the distribution sloppy, not one of this checkout's projects",
    ]


def test_a_distribution_whose_record_cannot_be_read_is_never_passed_over(tmp_path: Path) -> None:
    """importlib.metadata raises TypeError on a RECORD row with too many fields. Such a distribution may own
    anything: a copy lists as its conflict (never a loose folder to delete), and the pin check names it."""
    venv, site = _venv(tmp_path)
    op = _checkout(tmp_path, site)
    stale = _plant(site, owned=False)
    _dist(site, "garbled", {"garbled/__init__.py": ""})
    (site / "garbled-1.0.dist-info" / "RECORD").write_text("garbled/__init__.py,,,extra\n")
    listed = _check(venv, op, "--copies")
    assert listed.returncode == 0 and listed.stdout.strip() == f"conflict {stale} garbled", listed.stderr
    clashes = _check(venv, op, "--pin-collisions")
    assert clashes.returncode == 1 and "? is shipped by the distribution garbled" in clashes.stdout


def test_a_project_file_that_cannot_be_read_or_says_something_odd_adds_nothing(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    op = tmp_path / "operator"
    for name, body in {
        "runners/bad_utf8": b"\xff\xfe not text",
        "runners/bad_toml": b"[project\nname = ",
        "runners/wheel_not_table": b'[tool.hatch.build.targets]\nwheel = "x"\n',
        "runners/tool_not_table": b'tool = "x"\n',
        "runners/project_not_table": b'project = 3\n[tool.hatch.build.targets.wheel]\npackages = [1, "ok"]\n',
    }.items():
        (op / name).mkdir(parents=True)
        (op / name / "pyproject.toml").write_bytes(body)
    monkeypatch.setattr(tasks_python, "OPERATOR", op)
    assert tasks_python.our_projects() == ({"ok"}, set())


def test_a_malformed_install_record_is_looked_at_not_trusted(tmp_path: Path) -> None:
    """A direct_url.json that is not JSON does not show the copy editable: the copy is still found and its
    owner named; a distribution with no name is passed over."""
    venv, site = _venv(tmp_path)
    op = _checkout(tmp_path, site)
    stale = _plant(site, owned=True)
    (site / "smd_operator-0.0.0.dist-info" / "direct_url.json").write_text("{not json")
    _dist(site, "nameless", {"nameless/__init__.py": ""})
    (site / "nameless-1.0.dist-info" / "METADATA").write_text("Metadata-Version: 2.1\n")
    listed = _check(venv, op, "--copies")
    assert listed.returncode == 0 and listed.stdout.strip() == "dist smd-operator", listed.stderr
    assert stale.exists()


def test_the_real_trees_projects_are_the_ones_the_venv_check_knows() -> None:
    """Read from this checkout's own pyprojects: a project that adds or renames a package fails here, in CI,
    and not first on a workspace."""
    packages, names = tasks_python.our_projects()
    assert packages == {
        "adapter", "bin", "document_deliverables", "eight", "jobs", "packs", "rehearsal", "safety_substrate", "tasks", "workrunner",
        "workrunner_adapters", "workspace_broker", "operator_connector_sdk", "records_contract", "reference_connector", "ga4_connector",
        "msgraph_mail_connector", "smokeball_connector", "wordpress_connector", "youtube_public_connector",
    }  # fmt: skip
    assert names == {
        "smd-operator", "jobs", "tasks", "operator-connector-sdk", "operator-records-contract", "reference-connector",
        "ga4-connector", "msgraph-mail-connector", "smokeball-connector", "wordpress-connector",
        "youtube-public-connector",
    }  # fmt: skip
