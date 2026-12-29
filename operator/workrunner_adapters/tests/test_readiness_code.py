"""A sweep whose job children run another checkout's code says so and never passes (readiness_code.py).

The workspace's jobs venv installs ``jobs``, ``records_contract`` and ``operator_connector_sdk`` editable from the
main checkout, so a sweep from a PR branch's clone ran main's job code with no sign of it. A fake interpreter here
answers the probe as such a venv would. Each location is placed by its own git top-level: a worktree nested in the
checkout (.claude/worktrees/X) is another checkout. Every repo and path here is invented, in a temporary folder.
"""

from __future__ import annotations

import json
import stat
import subprocess
from pathlib import Path

import pytest

from workrunner_adapters import readiness_sweep
from workrunner_adapters.readiness_code import code_roots

REPO = Path(__file__).resolve().parents[3]


def _git(folder: Path) -> Path:
    """A git checkout at ``folder`` holding a package ``jobs`` (and ``records_contract``)."""
    for pkg in ("tasks", "records_contract"):
        (folder / "operator" / pkg).mkdir(parents=True, exist_ok=True)
        (folder / "operator" / pkg / "__init__.py").write_text("")
    subprocess.run(["git", "init", "-q", str(folder)], check=True)  # noqa: S603 - git init on a folder this test made
    return folder


def _fake_python(tmp: Path, where: dict[str, str | None]) -> str:
    """An interpreter that answers the probe with ``where``, whatever it is asked."""
    tmp.mkdir(parents=True, exist_ok=True)
    script = tmp / "python"
    script.write_text("#!/bin/sh\necho '" + json.dumps(where) + "'\n")
    script.chmod(script.stat().st_mode | stat.S_IEXEC)
    return str(script)


def test_a_worktree_nested_in_the_checkout_is_another_checkout(tmp_path: Path) -> None:
    main = _git(tmp_path / "main")
    nested = _git(main / ".claude" / "worktrees" / "x")
    python = _fake_python(tmp_path / "bin", {"tasks": str(nested / "operator" / "tasks" / "__init__.py"),
                                             "records_contract": str(main / "operator" / "records_contract" / "__init__.py")})  # fmt: skip
    roots = code_roots(main, python)
    assert roots["outside_repo"] == ["isolated_child:tasks", "litigation_child:tasks", "runner_child:tasks"]
    assert roots["unknown_root"] == []  # the main checkout's own records_contract: this checkout


def test_every_way_a_job_child_runs_is_reported(tmp_path: Path) -> None:
    main = _git(tmp_path / "main")
    roots = code_roots(
        main, _fake_python(tmp_path / "bin", {"tasks": str(main / "operator" / "tasks" / "__init__.py")})
    )
    assert {"runner_child", "isolated_child", "litigation_child"} <= set(roots)  # the litigation lane's plain child too
    assert roots["outside_repo"] == [] and roots["unknown_root"] == []


def test_a_sweep_on_another_checkouts_code_is_marked_loudly_and_never_passes(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    other = _git(tmp_path / "other")
    got = readiness_sweep.code_from(
        _fake_python(tmp_path / "bin", {"tasks": str(other / "operator" / "tasks" / "__init__.py")})
    )
    assert got["code_from"] == "other_checkout"
    assert "CODE_FROM=OTHER_CHECKOUT" in capsys.readouterr().out
    assert not readiness_sweep.passed({"kinds": {"memo": {"verdict": "reached_filing"}}, **got})


def test_this_checkouts_code_passes_and_a_place_git_cannot_say_or_a_failed_probe_never_does(tmp_path: Path) -> None:
    mine = _fake_python(
        tmp_path / "a", {"tasks": str(REPO / "operator" / "runners" / "tasks" / "tasks" / "__init__.py")}
    )
    assert readiness_sweep.code_from(mine)["code_from"] == "this_checkout"
    loose = tmp_path / "not-a-checkout" / "tasks"
    loose.mkdir(parents=True)
    unplaced = readiness_sweep.code_from(_fake_python(tmp_path / "b", {"tasks": str(loose / "__init__.py")}))
    assert unplaced["code_from"] == "unknown"
    failed = readiness_sweep.code_from(str(tmp_path / "absent-python"))
    assert failed["code_from"] == "unknown"
    assert not readiness_sweep.passed({"kinds": {"memo": {"verdict": "reached_filing"}}, **failed})
