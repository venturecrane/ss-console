"""The workspace's python on a client workspace (2026-12-07): every task runs in the tasks venv, made and kept
current by ops-tasks-venv, on a checkout brought to main, and is checked for its own kind of work before the driver
starts (bin/ops-coordinator-run, document_deliverables/support/tasks_python.py). No fallback to any other python, and a
failure that may pass is a wait the next offer retries, never a hold."""

from __future__ import annotations

import hashlib
import json
import os
import shutil
import subprocess
import sys
import threading
from pathlib import Path

import pytest

from document_deliverables.support import tasks_python

BIN = Path(__file__).resolve().parents[1] / "bin"
#: A checkout on main whose fetch and fast-forward land; --git-dir names HOME.
GIT_ON_MAIN = 'case "$*" in *symbolic-ref*) echo main ;; *--git-dir*) echo "$HOME" ;; *) echo abc1234 ;; esac'
TASK = "01HRJJJJJJJJJJJJJJJJJJJJJJ"


def _exe(path: Path, body: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(f"#!/bin/sh\n{body}\n")
    path.chmod(0o755)


def _claim(
    tmp: Path, case: str, *, python: str | None, venv_fix: str, kind: str = "records", adapters: bool = True
) -> Path:  # fmt: skip
    """A workspace for one task whose claim names ``kind``: ``python`` the venv's (None: no venv), ``venv_fix``
    what ops-tasks-venv does (a shell line), ``adapters`` whether the checkout holds
    document_deliverables/support/tasks_python.py, on a checkout the run brings to main (a stand-in git: the checkout's
    own cases are proven on real git in test_workrunner_checkout.py). Returns the case folder."""
    root = tmp / case
    home, repo, fake = root / "home", root / "repo", root / "bin"
    (home / "finisher" / "claims").mkdir(parents=True)
    (home / "finisher" / "claims" / f"{TASK}.json").write_text(json.dumps({"job": TASK, "kind": kind, "attempt": 1}))
    (home / ".ops-secrets").write_text("ANTHROPIC_API_KEY=k\nFLY_API_TOKEN=t\nOPS_SEAT_APP=hermes-x\n")
    (repo / "operator" / "runners" / "tasks" / ".venv" / "bin").mkdir(parents=True)
    if adapters:
        _exe(repo / "operator" / "document_deliverables" / "support" / "tasks_python.py", "")
        (repo / "operator" / "ops-machine").mkdir(parents=True, exist_ok=True)
        shutil.copy2(BIN.parent / "run", repo / "operator" / "ops-machine")  # every checkout holds its launcher
        (repo / "operator" / "document_deliverables" / "support" / "worker_cli.py").write_text("no_subscription\n")
    if python is not None:
        _exe(repo / "operator" / "runners" / "tasks" / ".venv" / "bin" / "python", python)
    _exe(fake / "ops-coordinator-take", f'echo "$@" >> {root}/claim.log')
    _exe(fake / "ops-tasks-venv", f"echo ran >> {root}/venv.log; {venv_fix}")
    _exe(fake / "git", GIT_ON_MAIN)
    return root


def _run(root: Path, **extra: str) -> list[str]:
    env = {**extra, "PATH": f"{root / 'bin'}:{os.environ['PATH']}", "HOME": str(root / "home"), "OPS_WORKRUNNER_AGENT": "true", "OPS_REPO": str(root / "repo"),
           "OPS_FINISHER_BIN": str(root / "bin")}  # fmt: skip
    subprocess.run([str(BIN / "ops-coordinator-run"), TASK, "1"], env=env, check=True, timeout=60)  # noqa: S603 - the script under test and a fixed task id
    return (root / "claim.log").read_text().split()[3:]


def test_a_missing_or_stale_tasks_venv_is_refreshed_and_otherwise_waits_for_smd_with_the_driver_never_started(
    tmp_path: Path,
) -> None:
    """A refresh that fails (a package index, the disk) is a passing failure: the task WAITS for SMD (no attempt,
    mailed once, offered again hourly, and every offer tries the refresh again), never a final hold."""
    ran = tmp_path / "driver-ran"
    stale = f'case "$*" in *--check-kind*) [ -e {tmp_path}/fixed ] && exit 0; exit 1 ;; esac\ntouch {ran}'
    none = _run(_claim(tmp_path, "none", python=None, venv_fix="exit 1"))
    assert none == ["waiting", "needs_smd:no_tasks_venv"]
    assert _run(_claim(tmp_path, "stale", python=stale, venv_fix="exit 0")) == [
        "waiting", "needs_smd:stale_install"
    ]  # fmt: skip
    assert not ran.exists()  # the driver never started
    assert (tmp_path / "none" / "venv.log").read_text().split() == ["ran"]  # once each
    assert (tmp_path / "stale" / "venv.log").read_text().split() == ["ran"]
    fixed = _run(_claim(tmp_path, "fixed", python=stale, venv_fix=f"touch {tmp_path}/fixed"))
    assert ran.exists() and fixed[0] == "held"  # refreshed once, then the driver ran (it printed no ending)


def test_the_check_asks_about_this_tasks_own_kind(tmp_path: Path) -> None:
    """The check is per kind of work: the claim's kind is what the venv is asked about, never a global module list."""
    asked = tmp_path / "asked"
    python = f'case "$*" in *--check-kind*) echo "$*" >> {asked}; exit 0 ;; esac'
    _run(_claim(tmp_path, "chron", python=python, venv_fix="exit 1", kind="medical_chronology"))
    assert asked.read_text().split()[-1] == "medical_chronology"


def test_two_claims_check_refresh_and_check_again_under_one_lock(tmp_path: Path) -> None:
    """Two claims on one tick: the first refreshes under the venv lock, the second waits for it and checks
    again there, so it never refreshes under the first one's task."""
    fixed = tmp_path / "fixed"
    python = f'case "$*" in *--check-kind*) [ -e {fixed} ] && exit 0; exit 1 ;; esac'
    one = _claim(tmp_path, "one", python=python, venv_fix=f"sleep 2; touch {fixed}")
    two = _claim(tmp_path, "two", python=python, venv_fix=f"sleep 2; touch {fixed}")
    # One venv for both claims, as on a workspace: the second checkout's venv and lock are the first's.
    target = two / "repo" / "operator" / "runners"
    shutil.rmtree(target)
    target.symlink_to(one / "repo" / "operator" / "runners")
    (two / "bin" / "ops-tasks-venv").write_text(f"#!/bin/sh\necho ran >> {one}/venv.log; sleep 2; touch {fixed}\n")
    threads = [threading.Thread(target=_run, args=(root,)) for root in (one, two)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert (one / "venv.log").read_text().split() == ["ran"]  # refreshed once, never under the other


def test_the_check_sees_the_venv_as_a_steps_child_does(tmp_path: Path) -> None:
    """A step's child gets PYTHONPATH the operator tree alone (document_deliverables/runs/core/executor.py CHILD_ENV), so the
    task runner it reads is the venv's install: the check is run the same way, never with the checkout's
    runners/tasks on the path, which would hide a stale installed copy of it."""
    seen = tmp_path / "seen"
    python = f'case "$*" in *--check-kind*) echo "$PYTHONPATH" > {seen}; exit 0 ;; esac'
    root = _claim(tmp_path, "path", python=python, venv_fix="exit 1")
    _run(root)
    assert seen.read_text().strip() == str(root / "repo" / "operator")


def test_a_refresh_that_runs_past_its_bound_is_stopped_and_the_task_waits(tmp_path: Path) -> None:
    """The refresh runs before the wall's watchdog: one that hangs (an index that never answers) is stopped at
    its bound, with everything it started, and the task waits like any refresh that failed."""
    import time

    child = tmp_path / "child"
    python = 'case "$*" in *--check-kind*) exit 1 ;; esac'
    root = _claim(tmp_path, "hang", python=python, venv_fix=f"sleep 60 & echo $! > {child}; wait")
    began = time.monotonic()
    assert _run(root, OPS_WORKRUNNER_REFRESH_SECONDS="1") == ["waiting", "needs_smd:stale_install"]
    assert time.monotonic() - began < 20
    try:
        os.kill(int(child.read_text()), 0)
        alive = True
    except ProcessLookupError:
        alive = False
    assert not alive  # its own children stopped with it


def test_a_lock_another_claim_holds_too_long_is_its_own_wait(tmp_path: Path) -> None:
    """A lock not had within its bound says nothing about this task's install: the task waits
    needs_smd:lock_timeout, never stale_install, and nothing is checked or refreshed."""
    import fcntl

    ran = tmp_path / "checked"
    root = _claim(tmp_path, "locked", python=f"touch {ran}; exit 0", venv_fix="exit 0")
    lock = root / "repo" / "operator" / "runners" / "tasks" / ".venv.lock"
    with lock.open("w") as fh:
        fcntl.flock(fh, fcntl.LOCK_EX)
        assert _run(root, OPS_WORKRUNNER_LOCK_SECONDS="1") == ["waiting", "needs_smd:lock_timeout"]
    assert not ran.exists() and not (root / "venv.log").exists()


def _real_claim(home: Path, *args: str, now: int) -> str:
    env = {"PATH": os.environ["PATH"], "HOME": str(home), "OPS_FINISHER_NOW": str(now), "OPS_FINISHER_FREE_MB": "99999",
           "OPS_FINISHER_BOOT_ID": "boot-a", "OPS_FINISHER_LAUNCH": "true"}  # fmt: skip
    argv = [str(BIN / "ops-coordinator-take"), *args]
    return subprocess.run(argv, env=env, capture_output=True, text=True, check=True).stdout  # noqa: S603 - the script under test


def test_the_workspaces_own_waits_are_mailed_once_whichever_cause_an_offer_meets(tmp_path: Path) -> None:
    """The checkout and python waits are one family to the claim: a cause that changes between hourly offers
    (a fetch, then a refresh, then the lock) is not mailed again, and the listed line names the cause."""
    t = 1_000_000
    _real_claim(tmp_path, "start", TASK, "medical_chronology", "workrunner", now=t)
    _real_claim(tmp_path, "end", TASK, "1", "waiting", "needs_smd:checkout_stuck", now=t + 1)
    listed = _real_claim(tmp_path, "report", now=t + 2).split()
    assert listed[:2] == ["WAITING", TASK] and listed[-2] == "needs_smd:checkout_stuck"
    _real_claim(tmp_path, "ack", TASK, now=t + 3)
    causes = ["needs_smd:stale_install", "needs_smd:lock_timeout",
              "needs_smd:no_tasks_venv", "needs_smd:checkout_stuck"]  # fmt: skip
    for i, cause in enumerate(causes, start=1):
        at = t + i * 3700
        assert _real_claim(tmp_path, "start", TASK, "medical_chronology", "workrunner", now=at).startswith("STARTED")
        _real_claim(tmp_path, "end", TASK, "1", "waiting", cause, now=at + 1)
        assert _real_claim(tmp_path, "report", now=at + 2) == "", cause  # not mailed again
        record = json.loads((tmp_path / "finisher" / "claims" / f"{TASK}.json").read_text())
        assert record["reason"] == cause and record["waiting_since"] == t + 1  # the cause kept; one wait
    # Another needs_smd code is still its own mail.
    _real_claim(tmp_path, "start", TASK, "medical_chronology", "workrunner", now=t + 30000)
    _real_claim(tmp_path, "end", TASK, "1", "waiting", "needs_smd:example_needed", now=t + 30001)
    assert _real_claim(tmp_path, "report", now=t + 30002).split()[-2] == "needs_smd:example_needed"


@pytest.mark.parametrize(
    ("recorded", "said"),
    [
        ("needs_smd:workrunner_environment", "needs_smd:stale_install"),
        ("needs_smd:workrunner_canary_failed", "needs_smd:canary_failed"),
        ("needs_smd:workrunner_no_subscription", "needs_smd:workrunner_no_subscription"),  # the checkout's own word
        ("needs_smd:workrunner_a_code_nobody_listed", "needs_smd:a_code_nobody_listed"),
    ],
)
def test_a_wait_the_image_before_recorded_is_the_same_wait(tmp_path: Path, recorded: str, said: str) -> None:
    """FALSIFIER: compare the two spellings as typed. A new image comes up over a claim that waits, and SMD is mailed
    of it anew with its age back at nothing."""
    t = 1_000_000
    _real_claim(tmp_path, "start", TASK, "medical_chronology", "workrunner", now=t)
    _real_claim(tmp_path, "end", TASK, "1", "waiting", said, now=t + 1)
    at = tmp_path / "finisher" / "claims" / f"{TASK}.json"
    before = json.loads(at.read_text()) | {
        "reason": recorded,
        "wait_code": recorded,
        "mailed": recorded,
        "mailed_at": t,
    }
    at.write_text(json.dumps(before))
    assert _real_claim(tmp_path, "report", now=t + 2) == ""
    assert _real_claim(tmp_path, "start", TASK, "medical_chronology", "workrunner", now=t + 3700).startswith("STARTED")
    _real_claim(tmp_path, "end", TASK, "1", "waiting", said, now=t + 3701)
    after = json.loads(at.read_text())
    assert _real_claim(tmp_path, "report", now=t + 3702) == ""
    assert after["waiting_since"] == t + 1 and "workrunner" not in after["reason"]
    # and another wait is another mail
    _real_claim(tmp_path, "start", TASK, "medical_chronology", "workrunner", now=t + 9000)
    _real_claim(tmp_path, "end", TASK, "1", "waiting", "needs_smd:example_needed", now=t + 9001)
    assert _real_claim(tmp_path, "report", now=t + 9002).split()[-2] == "needs_smd:example_needed"


#: The driver of a task, as far as its first step: the real executor's child, asked what it is and for a kind's modules.
FIRST_STEP = """import subprocess, sys
from document_deliverables.runs.core import executor
from document_deliverables.support.tasks_python import NEEDED
ask = "import importlib, sys; print(sys.executable); [importlib.import_module(n) for n in sys.argv[1:]]"
argv = [*executor.CHILD_ARGV[:2], "-c", ask, *NEEDED["handover"]]
done = subprocess.run(argv, env=dict(executor.CHILD_ENV), capture_output=True, text=True)
print(done.stdout.strip(), done.returncode, file=open(r"{out}", "w"))
"""


def _claim_on_the_old_venv(root: Path) -> Path:
    """A claim on a checkout that just pulled the move: no venv at the new place, no package index, and a real one whole
    at the old place, with the real launcher, kind check and executor. Returns the old venv."""
    repo, venv, fake = _venv_repo(root)
    op = repo / "operator"
    for part in ("core", "ports"):
        real = BIN.parents[1] / "document_deliverables" / "runs" / part
        shutil.copytree(real, op / "document_deliverables" / "runs" / part, dirs_exist_ok=True)
    (op / "document_deliverables/support/seat_task.py").write_text(FIRST_STEP.replace("{out}", str(root / "step")))
    (op / "document_deliverables/support/worker_cli.py").write_text("no_subscription\n")
    old = op / "runners" / "tasks" / ".venv"
    venv.rename(old)
    _stamped(repo, old)
    claims = root / "home" / "finisher" / "claims"
    claims.mkdir(parents=True)
    (claims / f"{TASK}.json").write_text(json.dumps({"job": TASK, "kind": "records", "attempt": 1}))
    (root / "home" / ".ops-secrets").write_text("FLY_API_TOKEN=t\nOPS_SEAT_APP=hermes-x\n")
    _exe(fake / "ops-coordinator-take", f'echo "$@" >> {root}/claim.log')
    _exe(fake / "ops-tasks-venv", f"echo ran >> {root}/venv.log; exit 1")
    _exe(fake / "git", GIT_ON_MAIN)
    return old


def test_a_new_request_starts_on_the_old_venv_and_the_check_judged_its_steps_own_python(tmp_path: Path) -> None:
    """FALSIFIER: check the new venv alone, and it waits an hour at a time for an install that keeps failing."""
    old = _claim_on_the_old_venv(tmp_path)
    assert _run(tmp_path)[0] == "held"  # the driver ran (this one prints no ending)
    assert (tmp_path / "step").read_text().split() == [f"{old}/bin/python", "0"]  # and its step had every module


def test_an_old_venv_its_steps_could_not_run_on_starts_nothing(tmp_path: Path) -> None:
    """The stamp is right and a module the steps import is gone. FALSIFIER: take the stamp for the answer."""
    old = _claim_on_the_old_venv(tmp_path)
    shutil.rmtree(tmp_path / "repo/operator/connectors/_contract/records_contract")
    assert _run(tmp_path) == ["waiting", "needs_smd:stale_install"]
    assert not (tmp_path / "step").exists() and (tmp_path / "venv.log").read_text().split() == ["ran"]
    log = next((tmp_path / "home/logs").glob("workrunner-*")).read_text()
    assert f"in {old}/bin/python: " in log  # the python it judged


# -- ops-tasks-venv itself ------------------------------------------------------------------------------


def _venv_repo(tmp: Path, *, outside: str = "", uv_rc: int = 0) -> tuple[Path, Path, Path]:
    """A checkout with our four packages, a pin file, the real kind check, and a real venv (its own
    site-packages, as the workspace's is) whose python reads them as editable installs do (one ``outside`` the
    checkout when named) and a stand-in for every other module a kind imports (in ``site``, beside the venv); a
    uv that records what it is asked, and exits ``uv_rc`` on an install. Never a wrapper around the python
    running the tests: that one's site-packages is the host's (CI's holds a plain install of
    connectors/_contract), and the kind check rightly reports a copy of ours there."""
    repo, venv, fake, site = tmp / "repo", tmp / "venv", tmp / "bin", tmp / "site"
    op = repo / "operator"
    (op / "requirements").mkdir(parents=True)
    (op / "requirements" / "jobs.txt").write_text("pyyaml==6.0.2 --hash=sha256:aa\n")
    (op / "document_deliverables" / "support").mkdir(parents=True)
    for package in ("", "runs", "support"):
        (op / "document_deliverables" / package).mkdir(exist_ok=True)
        (op / "document_deliverables" / package / "__init__.py").write_text("")
    shutil.copy2(tasks_python.__file__, op / "document_deliverables" / "support" / "tasks_python.py")
    (repo / "operator" / "ops-machine").mkdir(parents=True, exist_ok=True)
    shutil.copy2(BIN.parent / "run", repo / "operator" / "ops-machine")  # every checkout holds its launcher
    ours = {"tasks": "runners/tasks", "smokeball_connector": "connectors/smokeball",
            "records_contract": "connectors/_contract", "operator_connector_sdk": "connectors/_sdk"}  # fmt: skip
    paths = [str(site)]
    (op / "pyproject.toml").write_text('[tool.hatch.build.targets.wheel]\npackages = ["document_deliverables"]\n')
    for pkg, where in ours.items():
        (op / where).mkdir(parents=True, exist_ok=True)  # each project declares its package, as a checkout does
        (op / where / "pyproject.toml").write_text(f'[tool.hatch.build.targets.wheel]\npackages = ["{pkg}"]\n')
        base = tmp / "elsewhere" if pkg == outside else op / where
        (base / pkg).mkdir(parents=True)
        (base / pkg / "__init__.py").write_text("")
        paths.append(str(base))
    for name in {n for work_kind in tasks_python.NEEDED.values() for n in work_kind}:
        top, _, sub = name.partition(".")
        base = Path(paths[1 + list(ours).index(top)]) if top in ours else site
        (base / top).mkdir(parents=True, exist_ok=True)
        (base / top / (f"{sub}.py" if sub else "__init__.py")).write_text("")
    subprocess.run([sys.executable, "-m", "venv", "--without-pip", str(venv)], check=True)  # noqa: S603 - this python, fixed arguments
    venv_site = next((venv / "lib").glob("python3*/site-packages"))
    (venv_site / "_fixture_editable.pth").write_text("\n".join(paths) + "\n")  # read under -I too
    _exe(fake / "uv", f'echo "$@" >> {tmp}/uv.log\ncase "$*" in *install*) exit {uv_rc} ;; esac')
    return repo, venv, fake


def _tasks_venv(repo: Path, venv: Path, fake: Path, *, check: bool = True) -> str:
    env = {"PATH": f"{fake}:{os.environ['PATH']}", "OPS_TASKS_VENV": str(venv), "HOME": str(repo.parent)}
    done = subprocess.run(  # noqa: S603 - the script under test
        [str(BIN / "ops-tasks-venv"), str(repo)], env=env, capture_output=True, text=True, check=check
    )
    return done.stdout


def _stamped(repo: Path, venv: Path) -> None:
    """The venv's stamp names the checkout's pins, as a finished install leaves it."""
    pins = repo / "operator" / "requirements" / "jobs.txt"
    (venv / ".jobs-pins.sha256").write_text(hashlib.sha256(pins.read_bytes()).hexdigest() + "\n")


def test_a_venv_missing_a_pinned_module_a_work_kind_imports_is_repaired_not_reported_current(tmp_path: Path) -> None:
    """The pins and our own packages can be right while a pinned module a kind imports is gone (a removed
    wheel, a failed install): the kind lists (tasks_python.NEEDED) are checked too, so it is reinstalled."""
    repo, venv, fake = _venv_repo(tmp_path)
    _stamped(repo, venv)
    assert "tasks venv current" in _tasks_venv(repo, venv, fake)
    shutil.rmtree(tmp_path / "site" / "olefile")  # the chronology's mail reader's dependency
    assert "tasks venv ready" in _tasks_venv(repo, venv, fake)
    assert "--require-hashes" in (tmp_path / "uv.log").read_text()


def test_an_install_that_fails_leaves_no_stamp_saying_it_finished(tmp_path: Path) -> None:
    """The stamp is removed before an install begins: an install that fails part way (or is killed at the run's
    bound) leaves a venv that reads as stale, so the next offer installs again."""
    repo, venv, fake = _venv_repo(tmp_path, outside="smokeball_connector", uv_rc=1)  # needs a refresh
    _stamped(repo, venv)
    _tasks_venv(repo, venv, fake, check=False)
    assert "--require-hashes" in (tmp_path / "uv.log").read_text()  # it tried, and the install failed
    assert not (venv / ".jobs-pins.sha256").exists()


def test_a_healthy_venv_is_never_touched_and_a_changed_pin_or_a_copy_is_refreshed(tmp_path: Path) -> None:
    repo, venv, fake = _venv_repo(tmp_path / "a")
    pins = repo / "operator" / "requirements" / "jobs.txt"
    assert "tasks venv ready" in _tasks_venv(repo, venv, fake)  # no stamp yet: installed, and the stamp written
    assert (venv / ".jobs-pins.sha256").read_text().strip() == hashlib.sha256(pins.read_bytes()).hexdigest()
    calls = (tmp_path / "a" / "uv.log").read_text().count("\n")
    assert "tasks venv current" in _tasks_venv(repo, venv, fake)  # healthy: nothing reinstalled under a task
    assert (tmp_path / "a" / "uv.log").read_text().count("\n") == calls
    pins.write_text(pins.read_text() + "newdep==1.0 --hash=sha256:bb\n")  # a new pinned dependency
    assert "tasks venv ready" in _tasks_venv(repo, venv, fake)
    assert "--require-hashes" in (tmp_path / "a" / "uv.log").read_text().splitlines()[-2]
    repo2, venv2, fake2 = _venv_repo(tmp_path / "b", outside="smokeball_connector")  # an installed copy
    (venv2 / ".jobs-pins.sha256").write_text(
        hashlib.sha256((repo2 / "operator/requirements/jobs.txt").read_bytes()).hexdigest()
    )
    assert "tasks venv ready" in _tasks_venv(repo2, venv2, fake2)
    assert "-e" in (tmp_path / "b" / "uv.log").read_text()


def test_the_venv_lock_is_ignored_so_it_never_reads_as_a_change_in_the_checkout(tmp_path: Path) -> None:
    """The lock file sits in the checkout beside the venv; ignored by git (operator/.gitignore, read here in a
    throwaway repo so this holds wherever the suite runs), it is never a change a person could commit."""
    (tmp_path / "operator").mkdir()
    shutil.copy2(BIN.parents[1] / ".gitignore", tmp_path / "operator" / ".gitignore")
    subprocess.run(["git", "init", "-q", str(tmp_path)], check=True)  # noqa: S603 - git init of a throwaway repo, fixed arguments
    argv = ["git", "-C", str(tmp_path), "check-ignore", "-q", "operator/runners/tasks/.venv.lock"]
    assert subprocess.run(argv, check=False).returncode == 0  # noqa: S603 - git on a throwaway repo, fixed arguments


def test_the_bounds_before_the_driver_leave_the_wall_inside_the_claims_grace(tmp_path: Path) -> None:
    """The claim takes a task again as attempt 2 once its wall plus GRACE has passed since the claim started
    (ops-coordinator-take), but the runner's wall starts only after the fetch, the venv lock and the refresh,
    and stops the driver KILL_AFTER past it. So at the latest moment attempt 1 can still be running, with a
    margin, the claim must still answer BUSY, never start attempt 2 beside it."""
    env = {"PATH": os.environ["PATH"], "HOME": str(tmp_path)}
    argv = [str(BIN / "ops-coordinator-run"), "--bounds"]
    said = subprocess.run(argv, env=env, capture_output=True, text=True, check=True)  # noqa: S603 - the script under test
    b = {k: int(v) for k, v in (pair.split("=") for pair in said.stdout.split())}
    margin = 120  # the steps between the bounds (git, the claim's own writes): a minute or two at most
    latest = b["fetch"] + b["lock"] + b["refresh"] + b["wall"] + b["kill_after"] + margin
    t = 1_000_000
    assert _real_claim(tmp_path, "start", TASK, "discovery_response", "workrunner", now=t).startswith("STARTED")
    assert _real_claim(tmp_path, "start", TASK, "discovery_response", "workrunner", now=t + latest).split()[0] == "BUSY"
