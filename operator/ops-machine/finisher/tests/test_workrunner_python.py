"""The work runner's python on a client workspace (2026-12-07): every job runs in the jobs venv, made and kept
current by ops-jobs-venv, on a checkout brought to main, and is checked for its own lane before the driver
starts (bin/ops-workrunner-run, workrunner_adapters/lane_python.py). No fallback to any other python, and a
failure that may pass is a wait the next offer retries, never a hold."""

from __future__ import annotations

import hashlib
import json
import os
import shutil
import subprocess
import threading
from pathlib import Path

BIN = Path(__file__).resolve().parents[2] / "bin"
JOB = "01HRJJJJJJJJJJJJJJJJJJJJJJ"


def _exe(path: Path, body: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(f"#!/bin/sh\n{body}\n")
    path.chmod(0o755)


def _claim(
    tmp: Path, case: str, *, python: str | None, venv_fix: str, kind: str = "records", pull_ok: bool = True,
    adapters: bool = True,
) -> Path:  # fmt: skip
    """A workspace for one job whose claim names ``kind``: ``python`` the venv's (None: no venv), ``venv_fix``
    what ops-jobs-venv does (a shell line), ``pull_ok`` whether the checkout can be brought to main,
    ``adapters`` whether the checkout holds workrunner_adapters/lane_python.py. Returns the case folder."""
    root = tmp / case
    home, repo, fake = root / "home", root / "repo", root / "bin"
    (home / "finisher" / "claims").mkdir(parents=True)
    (home / "finisher" / "claims" / f"{JOB}.json").write_text(json.dumps({"job": JOB, "kind": kind, "attempt": 1}))
    (home / ".ops-secrets").write_text("ANTHROPIC_API_KEY=k\nFLY_API_TOKEN=t\nOPS_SEAT_APP=hermes-x\n")
    (repo / "operator" / "runners" / "jobs" / ".venv" / "bin").mkdir(parents=True)
    if adapters:
        _exe(repo / "operator" / "workrunner_adapters" / "lane_python.py", "")
    if python is not None:
        _exe(repo / "operator" / "runners" / "jobs" / ".venv" / "bin" / "python", python)
    _exe(fake / "ops-finisher-claim", f'echo "$@" >> {root}/claim.log')
    _exe(fake / "ops-jobs-venv", f"echo ran >> {root}/venv.log; {venv_fix}")
    # git as the runner calls it: a pull that lands or fails, and the commit it names.
    _exe(
        fake / "git",
        f'case "$*" in *pull*) {"exit 0" if pull_ok else "echo refusing >&2; exit 1"} ;; esac\necho abc1234',
    )
    return root


def _run(root: Path, **extra: str) -> list[str]:
    env = {**extra, "PATH": f"{root / 'bin'}:{os.environ['PATH']}", "HOME": str(root / "home"), "OPS_REPO": str(root / "repo"),
           "OPS_FINISHER_BIN": str(root / "bin")}  # fmt: skip
    subprocess.run([str(BIN / "ops-workrunner-run"), JOB, "1"], env=env, check=True, timeout=60)  # noqa: S603 - the script under test and a fixed job id
    return (root / "claim.log").read_text().split()[3:]


def test_a_missing_or_stale_jobs_venv_is_refreshed_and_otherwise_waits_for_smd_with_the_driver_never_started(
    tmp_path: Path,
) -> None:
    """A refresh that fails (a package index, the disk) is a passing failure: the job WAITS for SMD (no attempt,
    mailed once, offered again hourly, and every offer tries the refresh again), never a final hold."""
    ran = tmp_path / "driver-ran"
    stale = f'case "$*" in *--check-kind*) [ -e {tmp_path}/fixed ] && exit 0; exit 1 ;; esac\ntouch {ran}'
    none = _run(_claim(tmp_path, "none", python=None, venv_fix="exit 1"))
    assert none == ["waiting", "needs_smd:workrunner_no_jobs_venv"]
    assert _run(_claim(tmp_path, "stale", python=stale, venv_fix="exit 0")) == [
        "waiting", "needs_smd:workrunner_stale_install"
    ]  # fmt: skip
    assert not ran.exists()  # the driver never started
    assert (tmp_path / "none" / "venv.log").read_text().split() == ["ran"]  # once each
    assert (tmp_path / "stale" / "venv.log").read_text().split() == ["ran"]
    fixed = _run(_claim(tmp_path, "fixed", python=stale, venv_fix=f"touch {tmp_path}/fixed"))
    assert ran.exists() and fixed[0] == "held"  # refreshed once, then the driver ran (it printed no ending)


def test_the_check_asks_about_this_jobs_own_kind(tmp_path: Path) -> None:
    """The check is per lane: the claim's kind is what the venv is asked about, never a global module list."""
    asked = tmp_path / "asked"
    python = f'case "$*" in *--check-kind*) echo "$*" >> {asked}; exit 0 ;; esac'
    _run(_claim(tmp_path, "chron", python=python, venv_fix="exit 1", kind="medical_chronology"))
    assert asked.read_text().split()[-1] == "medical_chronology"


def test_a_checkout_that_cannot_be_brought_to_main_runs_nothing_and_waits(tmp_path: Path) -> None:
    """A checkout left on another branch, or with changes blocking the fast-forward, or one without the lane
    check (older than this change), is never run on: the job waits needs_smd:workrunner_checkout_stuck, and
    neither the venv nor the driver is touched."""
    ran = tmp_path / "driver-ran"
    python = f'case "$*" in *--check-kind*) exit 0 ;; esac\ntouch {ran}'
    stuck = _claim(tmp_path, "pull", python=python, venv_fix="exit 0", pull_ok=False)
    assert _run(stuck) == ["waiting", "needs_smd:workrunner_checkout_stuck"]
    older = _claim(tmp_path, "older", python=python, venv_fix="exit 0", adapters=False)
    assert _run(older) == ["waiting", "needs_smd:workrunner_checkout_stuck"]
    assert not ran.exists() and not (stuck / "venv.log").exists() and not (older / "venv.log").exists()


def test_two_claims_check_refresh_and_check_again_under_one_lock(tmp_path: Path) -> None:
    """Two claims on one tick: the first refreshes under the venv lock, the second waits for it and checks
    again there, so it never refreshes under the first one's job."""
    fixed = tmp_path / "fixed"
    python = f'case "$*" in *--check-kind*) [ -e {fixed} ] && exit 0; exit 1 ;; esac'
    one = _claim(tmp_path, "one", python=python, venv_fix=f"sleep 2; touch {fixed}")
    two = _claim(tmp_path, "two", python=python, venv_fix=f"sleep 2; touch {fixed}")
    # One venv for both claims, as on a workspace: the second checkout's venv and lock are the first's.
    target = two / "repo" / "operator" / "runners"
    shutil.rmtree(target)
    target.symlink_to(one / "repo" / "operator" / "runners")
    (two / "bin" / "ops-jobs-venv").write_text(f"#!/bin/sh\necho ran >> {one}/venv.log; sleep 2; touch {fixed}\n")
    threads = [threading.Thread(target=_run, args=(root,)) for root in (one, two)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert (one / "venv.log").read_text().split() == ["ran"]  # refreshed once, never under the other


def test_the_check_sees_the_venv_as_a_steps_child_does(tmp_path: Path) -> None:
    """A step's child gets PYTHONPATH the operator tree alone (workrunner/core/executor.py CHILD_ENV), so the
    jobs runner it reads is the venv's install: the check is run the same way, never with the checkout's
    runners/jobs on the path, which would hide a stale installed copy of it."""
    seen = tmp_path / "seen"
    python = f'case "$*" in *--check-kind*) echo "$PYTHONPATH" > {seen}; exit 0 ;; esac'
    root = _claim(tmp_path, "path", python=python, venv_fix="exit 1")
    _run(root)
    assert seen.read_text().strip() == str(root / "repo" / "operator")


def test_a_refresh_that_runs_past_its_bound_is_stopped_and_the_job_waits(tmp_path: Path) -> None:
    """The refresh runs before the wall's watchdog: one that hangs (an index that never answers) is stopped at
    its bound, with everything it started, and the job waits like any refresh that failed."""
    import time

    child = tmp_path / "child"
    python = 'case "$*" in *--check-kind*) exit 1 ;; esac'
    root = _claim(tmp_path, "hang", python=python, venv_fix=f"sleep 60 & echo $! > {child}; wait")
    began = time.monotonic()
    assert _run(root, OPS_WORKRUNNER_REFRESH_SECONDS="1") == ["waiting", "needs_smd:workrunner_stale_install"]
    assert time.monotonic() - began < 20
    try:
        os.kill(int(child.read_text()), 0)
        alive = True
    except ProcessLookupError:
        alive = False
    assert not alive  # its own children stopped with it


# -- ops-jobs-venv itself ------------------------------------------------------------------------------


def _venv_repo(tmp: Path, *, outside: str = "") -> tuple[Path, Path, Path]:
    """A checkout with our four packages, a pin file, a venv whose python reads them (one ``outside`` the
    checkout when named), and a uv that records what it is asked."""
    repo, venv, fake = tmp / "repo", tmp / "venv", tmp / "bin"
    op = repo / "operator"
    (op / "requirements").mkdir(parents=True)
    (op / "requirements" / "jobs.txt").write_text("pyyaml==6.0.2 --hash=sha256:aa\n")
    paths = []
    for pkg, where in (("jobs", "runners/jobs"), ("smokeball_connector", "connectors/smokeball"),
                       ("records_contract", "connectors/_contract"), ("operator_connector_sdk", "connectors/_sdk")):  # fmt: skip
        base = tmp / "elsewhere" if pkg == outside else op / where
        (base / pkg).mkdir(parents=True)
        (base / pkg / "__init__.py").write_text("")
        paths.append(str(base))
    # The venv's python reads the packages as an editable install would (-I is dropped: a stand-in only).
    _exe(venv / "bin" / "python", f'[ "$1" = -I ] && shift\nPYTHONPATH={":".join(paths)} exec python3 "$@"')
    _exe(fake / "uv", f'echo "$@" >> {tmp}/uv.log')
    return repo, venv, fake


def _jobs_venv(repo: Path, venv: Path, fake: Path) -> str:
    env = {"PATH": f"{fake}:{os.environ['PATH']}", "OPS_JOBS_VENV": str(venv), "HOME": str(repo.parent)}
    done = subprocess.run([str(BIN / "ops-jobs-venv"), str(repo)], env=env, capture_output=True, text=True, check=True)  # noqa: S603 - the script under test
    return done.stdout


def test_a_healthy_venv_is_never_touched_and_a_changed_pin_or_a_copy_is_refreshed(tmp_path: Path) -> None:
    repo, venv, fake = _venv_repo(tmp_path / "a")
    pins = repo / "operator" / "requirements" / "jobs.txt"
    assert "jobs venv ready" in _jobs_venv(repo, venv, fake)  # no stamp yet: installed, and the stamp written
    assert (venv / ".jobs-pins.sha256").read_text().strip() == hashlib.sha256(pins.read_bytes()).hexdigest()
    calls = (tmp_path / "a" / "uv.log").read_text().count("\n")
    assert "jobs venv current" in _jobs_venv(repo, venv, fake)  # healthy: nothing reinstalled under a job
    assert (tmp_path / "a" / "uv.log").read_text().count("\n") == calls
    pins.write_text(pins.read_text() + "newdep==1.0 --hash=sha256:bb\n")  # a new pinned dependency
    assert "jobs venv ready" in _jobs_venv(repo, venv, fake)
    assert "--require-hashes" in (tmp_path / "a" / "uv.log").read_text().splitlines()[-2]
    repo2, venv2, fake2 = _venv_repo(tmp_path / "b", outside="smokeball_connector")  # an installed copy
    (venv2 / ".jobs-pins.sha256").write_text(
        hashlib.sha256((repo2 / "operator/requirements/jobs.txt").read_bytes()).hexdigest()
    )
    assert "jobs venv ready" in _jobs_venv(repo2, venv2, fake2)
    assert "-e" in (tmp_path / "b" / "uv.log").read_text()
