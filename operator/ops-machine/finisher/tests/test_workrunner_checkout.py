"""The work runner's checkout on a client workspace (bin/ops-workrunner-run, checkout_to_main), against real git:
a bare origin and a clone of it, so what is proven is git's own answer, not the strings the script sends. A
job runs only on a commit main had: on main, no tracked change, no commit of its own, fetched and
fast-forwarded; a fetch that fails runs on the commit it has only while a fetch worked within a day."""

from __future__ import annotations

import os
import shutil
import subprocess
import time
from pathlib import Path

BIN = Path(__file__).resolve().parents[2] / "bin"
JOB = "01HRCCCCCCCCCCCCCCCCCCCCCC"
STUCK = ["waiting", "needs_smd:workrunner_checkout_stuck"]
GIT_ENV = {"GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@example.invalid", "GIT_COMMITTER_NAME": "t",
           "GIT_COMMITTER_EMAIL": "t@example.invalid", "GIT_CONFIG_GLOBAL": "/dev/null", "GIT_CONFIG_NOSYSTEM": "1"}  # fmt: skip


def _exe(path: Path, body: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(f"#!/bin/sh\n{body}\n")
    path.chmod(0o755)


def _git(cwd: Path, *args: str) -> str:
    env = {**os.environ, **GIT_ENV}
    done = subprocess.run(["git", *args], cwd=cwd, env=env, capture_output=True, text=True, check=True)  # noqa: S603 - git on a throwaway repo, fixed arguments
    return done.stdout.strip()


def _commit(repo: Path, name: str, text: str) -> str:
    (repo / name).parent.mkdir(parents=True, exist_ok=True)
    (repo / name).write_text(text)
    _git(repo, "add", name)
    _git(repo, "commit", "-q", "-m", name)
    return _git(repo, "rev-parse", "HEAD")


def _workspace(tmp: Path, case: str) -> tuple[Path, Path, Path]:
    """A bare origin whose main holds the lane check, a second clone to push from, and the workspace's clone at
    <case>/repo with a venv whose check passes and a driver that prints no ending (so a run reads ``held``).
    Returns (case folder, the workspace's clone, the pushing clone)."""
    root = tmp / case
    origin, seed, repo, home, fake = root / "origin.git", root / "seed", root / "repo", root / "home", root / "bin"
    root.mkdir(parents=True)
    _git(root, "init", "-q", "--bare", "-b", "main", str(origin))
    _git(root, "clone", "-q", str(origin), str(seed))
    _commit(seed, "operator/workrunner_adapters/lane_python.py", "")
    _commit(seed, "operator/workrunner_adapters/worker_cli.py", "no_subscription\n")
    _commit(seed, ".gitignore", "operator/runners/jobs/.venv/\noperator/runners/jobs/.venv.lock\n")
    _git(seed, "push", "-q", "origin", "main")
    _git(root, "clone", "-q", str(origin), str(repo))
    _exe(repo / "operator" / "runners" / "jobs" / ".venv" / "bin" / "python", "exit 0")  # check passes; no ending
    (home / "finisher" / "claims").mkdir(parents=True)
    (home / "finisher" / "claims" / f"{JOB}.json").write_text(f'{{"job": "{JOB}", "kind": "records", "attempt": 1}}')
    (home / ".ops-secrets").write_text("ANTHROPIC_API_KEY=k\nFLY_API_TOKEN=t\nOPS_SEAT_APP=hermes-x\n")
    _exe(fake / "ops-finisher-claim", f'echo "$@" >> {root}/claim.log')
    _exe(fake / "ops-jobs-venv", "exit 1")
    return root, repo, seed


def _ran(root: Path, **extra: str) -> list[str]:
    """One run of the script under test, as the claim starts it; the claim's ending as (state, reason)."""
    env = {**GIT_ENV, **extra, "PATH": f"{root / 'bin'}:{os.environ['PATH']}", "HOME": str(root / "home"),
           "OPS_REPO": str(root / "repo"), "OPS_FINISHER_BIN": str(root / "bin"),
           "OPS_WORKRUNNER_AGENT": "true", **extra}  # fmt: skip
    subprocess.run([str(BIN / "ops-workrunner-run"), JOB, "1"], env=env, check=True, timeout=120)  # noqa: S603 - the script under test and a fixed job id
    return (root / "claim.log").read_text().splitlines()[-1].split()[3:]  # this run's ending


def _log(root: Path) -> str:
    return next((root / "home" / "logs").glob("workrunner-*.log")).read_text()


def _break_origin(repo: Path) -> None:
    _git(repo, "remote", "set-url", "origin", str(repo.parent / "gone.git"))


def test_an_up_to_date_main_runs_and_a_main_behind_origin_is_fast_forwarded_then_runs(tmp_path: Path) -> None:
    root, repo, _ = _workspace(tmp_path, "current")
    assert _ran(root)[0] == "held"  # the driver ran (it printed no ending)
    root, repo, seed = _workspace(tmp_path, "behind")
    newer = _commit(seed, "operator/later.py", "x = 1\n")
    _git(seed, "push", "-q", "origin", "main")
    assert _ran(root)[0] == "held"
    assert _git(repo, "rev-parse", "HEAD") == newer


def test_a_main_with_a_commit_of_its_own_waits_whether_the_fetch_works_or_not(tmp_path: Path) -> None:
    """``merge --ff-only`` says "Already up to date" for a main ahead of origin: the job would run on a commit
    main never had. Its HEAD must be an ancestor of origin/main."""
    for case, offline in (("ahead", False), ("ahead-offline", True)):
        root, repo, _ = _workspace(tmp_path, case)
        assert _ran(root)[0] == "held"  # a fetch that worked, just now
        _commit(repo, "operator/local.py", "y = 2\n")
        if offline:
            _break_origin(repo)
        assert _ran(root) == STUCK, case
        assert "commits origin/main does not" in _log(root), case


def test_a_changed_tracked_file_waits_even_when_the_fetch_works_and_an_untracked_file_does_not(tmp_path: Path) -> None:
    root, repo, _ = _workspace(tmp_path, "modified")
    (repo / "operator" / "workrunner_adapters" / "lane_python.py").write_text("# edited by hand\n")
    assert _ran(root) == STUCK
    assert "changes to tracked files" in _log(root)
    root, repo, _ = _workspace(tmp_path, "untracked")
    (repo / "operator" / "notes.txt").write_text("a person's scratch file\n")
    assert _ran(root)[0] == "held"


def test_a_failed_fetch_runs_on_a_clean_current_main_only_while_a_fetch_worked_within_a_day(tmp_path: Path) -> None:
    """The last fetch that worked is the runner's own mark: git rewrites FETCH_HEAD on a failed fetch too."""
    root, repo, _ = _workspace(tmp_path, "offline")
    assert _ran(root)[0] == "held"  # online: fetched, and the good fetch recorded
    _break_origin(repo)
    assert _ran(root)[0] == "held"
    assert f"fetch failed, running on {_git(repo, 'rev-parse', '--short', 'HEAD')}" in _log(root)
    root, repo, _ = _workspace(tmp_path, "offline-a-day")
    assert _ran(root)[0] == "held"
    old = time.time() - 25 * 3600
    os.utime(repo / ".git" / "smd-workrunner-fetched", (old, old))
    _break_origin(repo)
    assert _ran(root) == STUCK
    assert "no fetch has worked for a day" in _log(root)
    root, repo, _ = _workspace(tmp_path, "never-fetched")
    _break_origin(repo)
    assert _ran(root) == STUCK


def test_a_detached_head_or_a_feature_branch_with_an_upstream_waits(tmp_path: Path) -> None:
    root, repo, _ = _workspace(tmp_path, "detached")
    _git(repo, "checkout", "-q", "--detach")
    assert _ran(root) == STUCK
    root, repo, _ = _workspace(tmp_path, "feature")
    _git(repo, "checkout", "-q", "-b", "wip-revisions", "--track", "origin/main")  # its own pull would land
    assert _ran(root) == STUCK
    assert "not main" in _log(root)


def test_a_fetch_that_hangs_is_stopped_at_its_bound_and_counts_as_failed(tmp_path: Path) -> None:
    root, repo, _ = _workspace(tmp_path, "hang")
    assert _ran(root)[0] == "held"  # a fetch that worked, just now
    hang = root / "hang-upload-pack"
    _exe(hang, "sleep 60")
    _git(repo, "config", "remote.origin.uploadpack", str(hang))
    began = time.monotonic()
    assert _ran(root, OPS_WORKRUNNER_FETCH_SECONDS="2")[0] == "held"  # ran on its commit, as for any failed fetch
    assert time.monotonic() - began < 30
    assert "fetch stopped after 2s" in _log(root) and "fetch failed, running on" in _log(root)


def test_the_good_fetch_mark_is_made_with_a_git_older_than_path_format(tmp_path: Path) -> None:
    """A git before 2.31 does not know ``rev-parse --path-format``: like any rev-parse option it does not know,
    it prints it back and exits 0. The mark is named from ``--git-dir``, so such a git still records a good
    fetch, and a fetch that then fails still runs on main's commit."""
    root, repo, _ = _workspace(tmp_path, "old-git")
    real = shutil.which("git")
    # As a git before 2.31 answers: an unknown rev-parse option is printed back, with exit 0.
    _exe(
        root / "bin" / "git",
        f'case "$*" in *--path-format=*) echo --path-format=absolute; exit 0 ;; esac\nexec {real} "$@"',
    )
    assert _ran(root)[0] == "held"
    assert (repo / ".git" / "smd-workrunner-fetched").exists()
    _break_origin(repo)
    assert _ran(root)[0] == "held"
    assert "fetch failed, running on" in _log(root)


def _agent(root: Path, passes: bool) -> str:
    """A stand-in for the walled agent's wrapper: its canary passes (and is marked) only when ``passes``."""
    mark, calls = root / "canary-passed", root / "agent.log"
    on_canary = f"touch {mark}; echo PASS" if passes else "echo FAIL workrunner-agent: canary"
    _exe(
        root / "bin" / "agent",
        f'echo "$1" >> {calls}\ncase "$1" in --canary-passed) [ -f {mark} ] ;; --canary) {on_canary} ;; esac',
    )
    return str(root / "bin" / "agent")


def test_no_job_runs_until_the_walled_agents_canary_has_passed_on_this_image(tmp_path: Path) -> None:
    root, _, _ = _workspace(tmp_path, "canary-fails")
    failed = _ran(root, OPS_WORKRUNNER_AGENT=_agent(root, passes=False))
    assert failed == ["waiting", "needs_smd:workrunner_canary_failed"]
    assert (root / "agent.log").read_text().split() == ["--canary-passed", "--canary", "--canary-passed"]
    assert "FAIL workrunner-agent" in _log(root)  # the canary's own lines are in the run's log
    root, _, _ = _workspace(tmp_path, "canary-passes")
    assert _ran(root, OPS_WORKRUNNER_AGENT=_agent(root, passes=True))[0] == "held"  # it ran the driver
    assert _ran(root, OPS_WORKRUNNER_AGENT=_agent(root, passes=True))[0] == "held"
    calls = (root / "agent.log").read_text().split()
    assert calls == ["--canary-passed", "--canary", "--canary-passed", "--canary-passed"]  # run once, then kept


def test_a_checkout_whose_worker_predates_the_subscription_wrapper_waits(tmp_path: Path) -> None:
    root, _, seed = _workspace(tmp_path, "old-worker")
    _commit(seed, "operator/workrunner_adapters/worker_cli.py", "def walled_command(task): ...\n")
    _git(seed, "push", "-q", "origin", "main")
    assert _ran(root) == STUCK
    assert "older than this image's subscription wrapper" in _log(root)
