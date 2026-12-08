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
from typing import Any

from workrunner_adapters import lane_python

BIN = Path(__file__).resolve().parents[2] / "bin"
JOB = "01HRJJJJJJJJJJJJJJJJJJJJJJ"


def _exe(path: Path, body: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(f"#!/bin/sh\n{body}\n")
    path.chmod(0o755)


def _claim(
    tmp: Path, case: str, *, python: str | None, venv_fix: str, kind: str = "records", branch: str = "main",
    fetch_ok: bool = True, ff_ok: bool = True, dirty: bool = False, adapters: bool = True,
) -> Path:  # fmt: skip
    """A workspace for one job whose claim names ``kind``: ``python`` the venv's (None: no venv), ``venv_fix``
    what ops-jobs-venv does (a shell line); the checkout on ``branch`` (empty: a detached HEAD), whose fetch
    of origin lands or fails (``fetch_ok``), whose fast-forward lands or is blocked (``ff_ok``), with changes
    not committed when ``dirty``, holding workrunner_adapters/lane_python.py when ``adapters``. Every git
    call is logged to git.log. Returns the case folder."""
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

    # git as the runner calls it: the branch, a fetch, a fast-forward, whether the tree is clean, a commit.
    # A pull, which the runner must never use (it would bring a feature branch up to its own upstream),
    # lands, so only the runner's own refusal can make such a checkout wait.
    def answer(ok: bool) -> str:
        return "exit 0" if ok else "echo refusing >&2; exit 1"

    head = f"echo {branch}; exit 0" if branch else "exit 1"
    _exe(
        fake / "git",
        # The subcommand, not the whole line, is matched: the checkout's path is the test's own name.
        f'[ "$1" = -C ] && shift 2\necho "$*" >> {root}/git.log\ncase "$1" in\n  symbolic-ref) {head} ;;\n'
        f"  fetch) {answer(fetch_ok)} ;;\n  merge) {answer(ff_ok)} ;;\n  diff) {answer(not dirty)} ;;\n"
        "  pull) exit 0 ;;\nesac\necho abc1234",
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
    """A checkout on another branch (even one whose own pull would land), a fast-forward blocked by changes, a
    failed fetch on a changed tree or off main, or one without the lane check (older than this change), is
    never run on: the job waits needs_smd:workrunner_checkout_stuck, and neither the venv nor the driver is
    touched."""
    ran = tmp_path / "driver-ran"
    python = f'case "$*" in *--check-kind*) exit 0 ;; esac\ntouch {ran}'
    cases: dict[str, dict[str, Any]] = {
        "feature": {"branch": "wip-revisions"},  # its upstream would pull cleanly: still not main
        "detached": {"branch": ""},
        "blocked": {"ff_ok": False},
        "offline-dirty": {"fetch_ok": False, "dirty": True},
        "offline-feature": {"fetch_ok": False, "branch": "wip-revisions"},
        "older": {"adapters": False},
    }
    for case, how in cases.items():
        root = _claim(tmp_path, case, python=python, venv_fix="exit 0", **how)
        assert _run(root) == ["waiting", "needs_smd:workrunner_checkout_stuck"], case
        assert not (root / "venv.log").exists(), case
        assert "pull" not in (root / "git.log").read_text(), case
    assert not ran.exists()


def test_main_is_fetched_and_fast_forwarded_and_a_failed_fetch_on_a_clean_main_runs_on_its_commit(
    tmp_path: Path,
) -> None:
    """On main the checkout takes origin's main by a fetch and a fast-forward. A fetch that fails (the network,
    GitHub) on a clean main does not stop the job: it runs on the commit it has, and the log says so."""
    python = 'case "$*" in *--check-kind*) exit 0 ;; esac'
    online = _claim(tmp_path, "online", python=python, venv_fix="exit 1")
    assert _run(online)[0] == "held"  # the driver ran (it printed no ending)
    calls = (online / "git.log").read_text()
    assert "fetch -q origin main" in calls and "merge --ff-only -q origin/main" in calls
    offline = _claim(tmp_path, "offline", python=python, venv_fix="exit 1", fetch_ok=False)
    assert _run(offline)[0] == "held"
    assert "merge" not in (offline / "git.log").read_text()
    log = next((offline / "home" / "logs").glob("workrunner-*.log")).read_text()
    assert "fetch failed, running on abc1234" in log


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


def test_a_lock_another_claim_holds_too_long_is_its_own_wait(tmp_path: Path) -> None:
    """A lock not had within its bound says nothing about this job's install: the job waits
    needs_smd:workrunner_lock_timeout, never stale_install, and nothing is checked or refreshed."""
    import fcntl

    ran = tmp_path / "checked"
    root = _claim(tmp_path, "locked", python=f"touch {ran}; exit 0", venv_fix="exit 0")
    lock = root / "repo" / "operator" / "runners" / "jobs" / ".venv.lock"
    with lock.open("w") as fh:
        fcntl.flock(fh, fcntl.LOCK_EX)
        assert _run(root, OPS_WORKRUNNER_LOCK_SECONDS="1") == ["waiting", "needs_smd:workrunner_lock_timeout"]
    assert not ran.exists() and not (root / "venv.log").exists()


def _real_claim(home: Path, *args: str, now: int) -> str:
    env = {"PATH": os.environ["PATH"], "HOME": str(home), "OPS_FINISHER_NOW": str(now), "OPS_FINISHER_FREE_MB": "99999",
           "OPS_FINISHER_BOOT_ID": "boot-a", "OPS_FINISHER_LAUNCH": "true"}  # fmt: skip
    argv = [str(BIN / "ops-finisher-claim"), *args]
    return subprocess.run(argv, env=env, capture_output=True, text=True, check=True).stdout  # noqa: S603 - the script under test


def test_the_workspaces_own_waits_are_mailed_once_whichever_cause_an_offer_meets(tmp_path: Path) -> None:
    """The checkout and python waits are one family to the claim: a cause that changes between hourly offers
    (a fetch, then a refresh, then the lock) is not mailed again, and the listed line names the cause."""
    t = 1_000_000
    _real_claim(tmp_path, "start", JOB, "medical_chronology", "workrunner", now=t)
    _real_claim(tmp_path, "end", JOB, "1", "waiting", "needs_smd:workrunner_checkout_stuck", now=t + 1)
    listed = _real_claim(tmp_path, "report", now=t + 2).split()
    assert listed[:2] == ["WAITING", JOB] and listed[-2] == "needs_smd:workrunner_checkout_stuck"
    _real_claim(tmp_path, "ack", JOB, now=t + 3)
    causes = ["needs_smd:workrunner_stale_install", "needs_smd:workrunner_lock_timeout",
              "needs_smd:workrunner_no_jobs_venv", "needs_smd:workrunner_checkout_stuck"]  # fmt: skip
    for i, cause in enumerate(causes, start=1):
        at = t + i * 3700
        assert _real_claim(tmp_path, "start", JOB, "medical_chronology", "workrunner", now=at).startswith("STARTED")
        _real_claim(tmp_path, "end", JOB, "1", "waiting", cause, now=at + 1)
        assert _real_claim(tmp_path, "report", now=at + 2) == "", cause  # not mailed again
        record = json.loads((tmp_path / "finisher" / "claims" / f"{JOB}.json").read_text())
        assert record["reason"] == cause and record["waiting_since"] == t + 1  # the cause kept; one wait
    # Another needs_smd code is still its own mail.
    _real_claim(tmp_path, "start", JOB, "medical_chronology", "workrunner", now=t + 30000)
    _real_claim(tmp_path, "end", JOB, "1", "waiting", "needs_smd:example_needed", now=t + 30001)
    assert _real_claim(tmp_path, "report", now=t + 30002).split()[-2] == "needs_smd:example_needed"


# -- ops-jobs-venv itself ------------------------------------------------------------------------------


def _venv_repo(tmp: Path, *, outside: str = "", uv_rc: int = 0) -> tuple[Path, Path, Path]:
    """A checkout with our four packages, a pin file, the real lane check, and a venv whose python reads them
    (one ``outside`` the checkout when named) and a stand-in for every other module a lane imports (in
    ``site``, beside the venv); a uv that records what it is asked, and exits ``uv_rc`` on an install."""
    repo, venv, fake, site = tmp / "repo", tmp / "venv", tmp / "bin", tmp / "site"
    op = repo / "operator"
    (op / "requirements").mkdir(parents=True)
    (op / "requirements" / "jobs.txt").write_text("pyyaml==6.0.2 --hash=sha256:aa\n")
    (op / "workrunner_adapters").mkdir(parents=True)
    (op / "workrunner_adapters" / "__init__.py").write_text("")
    shutil.copy2(lane_python.__file__, op / "workrunner_adapters" / "lane_python.py")
    ours = {"jobs": "runners/jobs", "smokeball_connector": "connectors/smokeball",
            "records_contract": "connectors/_contract", "operator_connector_sdk": "connectors/_sdk"}  # fmt: skip
    paths = [str(site)]
    for pkg, where in ours.items():
        base = tmp / "elsewhere" if pkg == outside else op / where
        (base / pkg).mkdir(parents=True)
        (base / pkg / "__init__.py").write_text("")
        paths.append(str(base))
    for name in {n for lane in lane_python.NEEDED.values() for n in lane}:
        top, _, sub = name.partition(".")
        base = Path(paths[1 + list(ours).index(top)]) if top in ours else site
        (base / top).mkdir(parents=True, exist_ok=True)
        (base / top / (f"{sub}.py" if sub else "__init__.py")).write_text("")
    # The venv's python reads the packages as an editable install would (-I is dropped: a stand-in only).
    _exe(venv / "bin" / "python", f'[ "$1" = -I ] && shift\nPYTHONPATH={":".join(paths)} exec python3 "$@"')
    _exe(fake / "uv", f'echo "$@" >> {tmp}/uv.log\ncase "$*" in *install*) exit {uv_rc} ;; esac')
    return repo, venv, fake


def _jobs_venv(repo: Path, venv: Path, fake: Path, *, check: bool = True) -> str:
    env = {"PATH": f"{fake}:{os.environ['PATH']}", "OPS_JOBS_VENV": str(venv), "HOME": str(repo.parent)}
    done = subprocess.run([str(BIN / "ops-jobs-venv"), str(repo)], env=env, capture_output=True, text=True, check=check)  # noqa: S603 - the script under test
    return done.stdout


def _stamped(repo: Path, venv: Path) -> None:
    """The venv's stamp names the checkout's pins, as a finished install leaves it."""
    pins = repo / "operator" / "requirements" / "jobs.txt"
    (venv / ".jobs-pins.sha256").write_text(hashlib.sha256(pins.read_bytes()).hexdigest() + "\n")


def test_a_venv_missing_a_pinned_module_a_lane_imports_is_repaired_not_reported_current(tmp_path: Path) -> None:
    """The pins and our own packages can be right while a pinned module a lane imports is gone (a removed
    wheel, a failed install): the lane lists (lane_python.NEEDED) are checked too, so it is reinstalled."""
    repo, venv, fake = _venv_repo(tmp_path)
    _stamped(repo, venv)
    assert "jobs venv current" in _jobs_venv(repo, venv, fake)
    shutil.rmtree(tmp_path / "site" / "olefile")  # the chronology's mail reader's dependency
    assert "jobs venv ready" in _jobs_venv(repo, venv, fake)
    assert "--require-hashes" in (tmp_path / "uv.log").read_text()


def test_an_install_that_fails_leaves_no_stamp_saying_it_finished(tmp_path: Path) -> None:
    """The stamp is removed before an install begins: an install that fails part way (or is killed at the run's
    bound) leaves a venv that reads as stale, so the next offer installs again."""
    repo, venv, fake = _venv_repo(tmp_path, outside="smokeball_connector", uv_rc=1)  # needs a refresh
    _stamped(repo, venv)
    _jobs_venv(repo, venv, fake, check=False)
    assert "--require-hashes" in (tmp_path / "uv.log").read_text()  # it tried, and the install failed
    assert not (venv / ".jobs-pins.sha256").exists()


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


def test_the_venv_lock_is_ignored_so_it_never_reads_as_a_change_in_the_checkout() -> None:
    """The lock file sits in the checkout beside the venv; ignored by git, it is never a change that keeps the
    checkout from being brought to main, nor one a person could commit."""
    operator = BIN.parents[1]
    argv = ["git", "-C", str(operator), "check-ignore", "-q", "runners/jobs/.venv.lock"]
    assert subprocess.run(argv, check=False).returncode == 0  # noqa: S603 - git on this checkout, fixed arguments
