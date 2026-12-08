"""The work runner's python on a client workspace (2026-12-07): every job runs in the jobs venv, made and kept
current by ops-jobs-venv, and is checked for its own lane before the driver starts (bin/ops-workrunner-run,
workrunner_adapters/lane_python.py). No fallback to any other python."""

from __future__ import annotations

import json
import os
import subprocess
from pathlib import Path


def _run_claim(tmp: Path, case: str, *, python: str | None, venv_fix: str, kind: str = "records") -> list[str]:
    """ops-workrunner-run for one job whose claim names ``kind``: ``python`` the venv's (None: no venv),
    ``venv_fix`` what ops-jobs-venv does (a shell line). Returns the claim's end line."""
    bin_dir = Path(__file__).resolve().parents[2] / "bin"
    job = "01HRJJJJJJJJJJJJJJJJJJJJJJ"
    home, repo, fake = tmp / case / "home", tmp / case / "repo", tmp / case / "bin"
    (home / "finisher" / "claims").mkdir(parents=True)
    (home / "finisher" / "claims" / f"{job}.json").write_text(json.dumps({"job": job, "kind": kind, "attempt": 1}))
    (home / ".ops-secrets").write_text("ANTHROPIC_API_KEY=k\nFLY_API_TOKEN=t\nOPS_SEAT_APP=hermes-x\n")
    py = repo / "operator" / "runners" / "jobs" / ".venv" / "bin" / "python"
    py.parent.mkdir(parents=True)
    if python is not None:
        py.write_text(python)
        py.chmod(0o755)
    fake.mkdir()
    for name, body in (
        ("ops-finisher-claim", f'echo "$@" >> {tmp / case}/claim.log'),
        ("ops-jobs-venv", f"echo ran >> {tmp / case}/venv.log; {venv_fix}"),
    ):
        (fake / name).write_text(f"#!/bin/sh\n{body}\n")
        (fake / name).chmod(0o755)
    env = {"PATH": os.environ["PATH"], "HOME": str(home), "OPS_REPO": str(repo), "OPS_FINISHER_BIN": str(fake)}
    subprocess.run([str(bin_dir / "ops-workrunner-run"), job, "1"], env=env, check=True, timeout=25)  # noqa: S603 - the script under test and a fixed job id
    return (tmp / case / "claim.log").read_text().split()[3:]


def test_a_missing_or_stale_jobs_venv_is_made_once_and_then_held_with_the_driver_never_started(tmp_path: Path) -> None:
    """A step sees only its python's site-packages: with no jobs venv, or one that cannot import what this
    job's lane needs, ops-jobs-venv runs once; still not so, the job is held before the driver starts."""
    ran = tmp_path / "driver-ran"
    stale = f'#!/bin/sh\ncase "$*" in *--check-kind*) [ -e {tmp_path}/fixed ] && exit 0; exit 1 ;; esac\ntouch {ran}\n'
    assert _run_claim(tmp_path, "none", python=None, venv_fix="exit 1") == ["held", "workrunner_no_jobs_venv"]
    assert _run_claim(tmp_path, "stale", python=stale, venv_fix="exit 0") == ["held", "workrunner_stale_install"]
    assert not ran.exists()  # the driver never started
    assert (tmp_path / "none" / "venv.log").read_text().split() == ["ran"]  # once each
    assert (tmp_path / "stale" / "venv.log").read_text().split() == ["ran"]
    fixed = _run_claim(tmp_path, "fixed", python=stale, venv_fix=f"touch {tmp_path}/fixed")
    assert ran.exists() and fixed[0] == "held"  # refreshed once, then the driver ran (it printed no ending)


def test_the_check_asks_about_this_jobs_own_kind(tmp_path: Path) -> None:
    """The check is per lane: the claim's kind is what the venv is asked about, never a global module list."""
    asked = tmp_path / "asked"
    python = f'#!/bin/sh\ncase "$*" in *--check-kind*) echo "$*" >> {asked}; exit 0 ;; esac\n'
    _run_claim(tmp_path, "chron", python=python, venv_fix="exit 1", kind="medical_chronology")
    assert asked.read_text().split()[-1] == "medical_chronology"
