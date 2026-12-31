"""The work runner's checkout on a client workspace (bin/ops-coordinator-run, checkout_to_main), against real git:
a bare origin and a clone of it, so what is proven is git's own answer, not the strings the script sends. A
job runs only on a commit main had: on main, no tracked change, no commit of its own, fetched and
fast-forwarded; a fetch that fails runs on the commit it has only while a fetch worked within a day."""

from __future__ import annotations

import fcntl
import os
import shutil
import subprocess
import sys
import time
from pathlib import Path

import pytest

BIN = Path(__file__).resolve().parents[1] / "bin"
TASK = "01HRCCCCCCCCCCCCCCCCCCCCCC"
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


def _launcher(seed: Path) -> None:
    (seed / "operator" / "ops-machine").mkdir(parents=True, exist_ok=True)
    shutil.copy2(BIN.parent / "run", seed / "operator" / "ops-machine")  # every checkout holds its launcher
    _git(seed, "add", "operator/ops-machine/run")
    _git(seed, "commit", "-q", "-m", "the launcher")


def _workspace(tmp: Path, case: str) -> tuple[Path, Path, Path]:
    """A bare origin whose main holds the lane check, a second clone to push from, and the workspace's clone at
    <case>/repo with a venv whose check passes and a driver that prints no ending (so a run reads ``held``).
    Returns (case folder, the workspace's clone, the pushing clone)."""
    root = tmp / case
    origin, seed, repo, home, fake = root / "origin.git", root / "seed", root / "repo", root / "home", root / "bin"
    root.mkdir(parents=True)
    _git(root, "init", "-q", "--bare", "-b", "main", str(origin))
    _git(root, "clone", "-q", str(origin), str(seed))
    _commit(seed, "operator/document_deliverables/support/tasks_python.py", "")
    _commit(seed, "operator/document_deliverables/support/worker_cli.py", "no_subscription\n")
    _launcher(seed)
    _commit(seed, ".gitignore", "operator/runners/tasks/.venv/\noperator/runners/tasks/.venv.lock\n")
    _git(seed, "push", "-q", "origin", "main")
    _git(root, "clone", "-q", str(origin), str(repo))
    _exe(repo / "operator" / "runners" / "tasks" / ".venv" / "bin" / "python", "exit 0")  # check passes; no ending
    (home / "finisher" / "claims").mkdir(parents=True)
    (home / "finisher" / "claims" / f"{TASK}.json").write_text(f'{{"job": "{TASK}", "kind": "records", "attempt": 1}}')
    (home / ".ops-secrets").write_text("ANTHROPIC_API_KEY=k\nFLY_API_TOKEN=t\nOPS_SEAT_APP=hermes-x\n")
    _exe(fake / "ops-coordinator-take", f'echo "$@" >> {root}/claim.log')
    _exe(fake / "ops-tasks-venv", "exit 1")
    return root, repo, seed


def _ran(root: Path, **extra: str) -> list[str]:
    """One run of the script under test, as the claim starts it; the claim's ending as (state, reason)."""
    env = {**GIT_ENV, **extra, "PATH": f"{root / 'bin'}:{os.environ['PATH']}", "HOME": str(root / "home"),
           "OPS_REPO": str(root / "repo"), "OPS_FINISHER_BIN": str(root / "bin"),
           "OPS_WORKRUNNER_AGENT": "true", **extra}  # fmt: skip
    subprocess.run([str(BIN / "ops-coordinator-run"), TASK, "1"], env=env, check=True, timeout=120)  # noqa: S603 - the script under test and a fixed job id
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


#: The kernel's lock, on a machine with no flock.
FLOCK = f"""#!{sys.executable}
import fcntl, sys
try:
    fcntl.flock(int(sys.argv[2]), fcntl.LOCK_EX | fcntl.LOCK_NB)
except OSError:
    sys.exit(1)
"""
RUNNING = ("state/monitor/eight/01HRRRRRRRRRRRRRRRRRRRRRRR/lock", "workrunner/01HRRRRRRRRRRRRRRRRRRRRRRR/ready/lock")


def _behind_with_a_lock(tmp_path: Path, lock: str) -> tuple[Path, Path, str, str, Path]:
    """A workspace one commit behind main, and another request's lock file: (case, clone, its commit, main's, lock)."""
    root, repo, seed = _workspace(tmp_path, "beside")
    (root / "bin" / "flock").write_text(FLOCK)
    (root / "bin" / "flock").chmod(0o755)
    newer = _commit(seed, "operator/later.py", "x = 1\n")
    _git(seed, "push", "-q", "origin", "main")
    at = root / "home" / lock
    at.parent.mkdir(parents=True)
    at.touch()
    (repo / ".git" / "smd-workrunner-fetched").touch()  # it was at main a moment ago
    return root, repo, _git(repo, "rev-parse", "HEAD"), newer, at


@pytest.mark.parametrize("lock", RUNNING)
def test_a_request_that_starts_beside_a_running_one_leaves_its_code_where_it_is(tmp_path: Path, lock: str) -> None:
    """2026-12-28: every start moved the checkout, so a second request changed the pages and code the first one was
    reading. FALSIFIER: move it whenever the fetch works; or never move it again once the first one has ended."""
    root, repo, older, newer, at = _behind_with_a_lock(tmp_path, lock)
    with at.open("w") as held:
        fcntl.flock(held, fcntl.LOCK_EX)
        assert _ran(root)[0] == "held"  # it ran, on the commit it had
        assert _git(repo, "rev-parse", "HEAD") == older
        assert "not moved: a request runs from this checkout" in _log(root)
    assert _ran(root)[0] == "held"  # the first request ended; its lock file is still there
    assert _git(repo, "rev-parse", "HEAD") == newer


def test_a_hung_run_cannot_keep_the_workspace_on_old_code(tmp_path: Path) -> None:
    """Its lock is held for good. Requests that start beside it do not renew the day. FALSIFIER: hold the checkout for
    as long as any lock is held, or count a good fetch as the checkout having moved."""
    root, repo, older, newer, at = _behind_with_a_lock(tmp_path, RUNNING[0])
    mark = repo / ".git" / "smd-workrunner-fetched"
    with at.open("w") as held:
        fcntl.flock(held, fcntl.LOCK_EX)
        for hours, commit in ((23, older), (25, newer)):
            then = time.time() - hours * 3600
            os.utime(mark, (then, then))
            assert _ran(root)[0] == "held"
            assert _git(repo, "rev-parse", "HEAD") == commit
            assert (mark.stat().st_mtime > then + 3600) == (commit == newer)


def test_a_checkout_that_may_not_be_run_on_still_waits_while_a_request_runs(tmp_path: Path) -> None:
    root, repo, _, _, at = _behind_with_a_lock(tmp_path, RUNNING[0])
    _commit(repo, "operator/local.py", "y = 2\n")
    with at.open("w") as held:
        fcntl.flock(held, fcntl.LOCK_EX)
        assert _ran(root) == STUCK


def test_a_person_opening_a_session_leaves_the_code_of_a_running_request_where_it_is(tmp_path: Path) -> None:
    root, repo, older, newer, at = _behind_with_a_lock(tmp_path, RUNNING[0])
    home, fake = root / "home", root / "bin"
    (home / "dev" / "engagements" / ".git").mkdir(parents=True)
    (home / "dev" / "ss-console").symlink_to(repo)
    _exe(home / ".venvs" / "tools" / "bin" / "python", "exit 0")
    _exe(fake / "gh", "exit 0")
    _exe(fake / "claude", "exit 0")
    env = {
        **GIT_ENV,
        "PATH": f"{fake}:{os.environ['PATH']}",
        "HOME": str(home),
        "OPS_CLAUDE_SHIM": str(fake / "claude"),
    }

    def opened() -> str:
        subprocess.run(["bash", str(BIN / "ops-start")], env=env, timeout=60, check=False, stdin=subprocess.DEVNULL)  # noqa: S603 - the script under test
        return _git(repo, "rev-parse", "HEAD")

    with at.open("w") as held:
        fcntl.flock(held, fcntl.LOCK_EX)
        assert opened() == older
    assert opened() == newer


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
    (repo / "operator" / "document_deliverables" / "support" / "tasks_python.py").write_text("# edited by hand\n")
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


def test_a_client_workspace_that_lost_its_key_waits_on_smd_under_its_own_reason(tmp_path: Path) -> None:
    root, _, _ = _workspace(tmp_path, "no-key")
    agent = root / "bin" / "agent"
    _exe(agent, 'case "$1" in --accounts) echo "NO_CLIENT_KEY no key"; exit 5 ;; --canary) echo FAIL ;; esac; exit 1')
    assert _ran(root, OPS_WORKRUNNER_AGENT=str(agent)) == ["waiting", "needs_smd:workrunner_no_client_key"]


def test_no_task_runs_until_the_walled_agents_canary_has_passed_on_this_image(tmp_path: Path) -> None:
    root, _, _ = _workspace(tmp_path, "canary-fails")
    failed = _ran(root, OPS_WORKRUNNER_AGENT=_agent(root, passes=False))
    assert failed == ["waiting", "needs_smd:workrunner_canary_failed"]
    assert (root / "agent.log").read_text().split() == ["--canary-passed", "--canary", "--canary-passed", "--accounts"]
    assert "FAIL workrunner-agent" in _log(root)  # the canary's own lines are in the run's log
    root, _, _ = _workspace(tmp_path, "canary-passes")
    assert _ran(root, OPS_WORKRUNNER_AGENT=_agent(root, passes=True))[0] == "held"  # it ran the driver
    assert _ran(root, OPS_WORKRUNNER_AGENT=_agent(root, passes=True))[0] == "held"
    calls = (root / "agent.log").read_text().split()
    assert calls == ["--canary-passed", "--canary", "--canary-passed", "--canary-passed"]  # run once, then kept


def test_a_checkout_whose_worker_predates_the_subscription_wrapper_waits(tmp_path: Path) -> None:
    root, _, seed = _workspace(tmp_path, "old-worker")
    _commit(seed, "operator/document_deliverables/support/worker_cli.py", "def walled_command(task): ...\n")
    _git(seed, "push", "-q", "origin", "main")
    assert _ran(root) == STUCK
    assert "older than this image's subscription wrapper" in _log(root)


# The finisher tick on smd-ops (bin/ops-coordinator-tick) brings its own checkout to origin's main with the same
# helper (bin/ops-checkout-lib.sh) before it reads workspaces.json and runs candidates.py. Unlike the runner it
# also moves a detached HEAD on main's history (bin/ops-triage keeps smd-ops's checkout detached at
# origin/main), and a checkout it may not move, or a fetch that fails, never stops the tick: it runs on it.
REG = "operator/ops-machine/workspaces.json"
CANDIDATES = "operator/document_deliverables/pickup/candidates.py"


def _spaces(kinds: list[str]) -> str:
    on = ", ".join(f'"{k}"' for k in kinds)
    return f'{{"workspaces": {{"acme": {{"app": "ops-acme", "workrunner": {{"enabled_kinds": [{on}]}}}}}}}}\n'


def _smd_ops(tmp: Path, case: str) -> tuple[Path, Path, Path]:
    """smd-ops for one tick: a bare origin whose main holds workspaces.json with no kind on, smd-ops's clone at
    <case>/repo, and a home whose ss-env records the workspaces.json candidates.py was given. Returns (case
    folder, smd-ops's clone, the pushing clone)."""
    root = tmp / case
    origin, seed, repo, home = root / "origin.git", root / "seed", root / "repo", root / "home"
    root.mkdir(parents=True)
    _git(root, "init", "-q", "--bare", "-b", "main", str(origin))
    _git(root, "clone", "-q", str(origin), str(seed))
    _commit(seed, REG, _spaces([]))
    _commit(seed, CANDIDATES, "")
    _launcher(seed)
    _git(seed, "push", "-q", "origin", "main")
    _git(root, "clone", "-q", str(origin), str(repo))
    _exe(home / "bin" / "ss-env", f'case "${{1##*/}} $2" in "run candidates") cp "$4" {root}/read.json ;; esac')
    _exe(root / "path" / "fly", "echo '[]'")  # no workspace is running, so no claim is asked about
    return root, repo, seed


def _ticked(root: Path) -> str:
    """One tick, as cron runs it; the workspaces.json it read (empty: candidates.py never ran)."""
    read = root / "read.json"
    read.unlink(missing_ok=True)
    env = {**GIT_ENV, "PATH": f"{root / 'path'}:{os.environ['PATH']}", "HOME": str(root / "home"),
           "OPS_REPO": str(root / "repo"), "OPS_FINISHER_SLEEP": "0"}  # fmt: skip
    subprocess.run([str(BIN / "ops-coordinator-tick")], env=env, check=True, timeout=120)  # noqa: S603 - the script under test
    return read.read_text() if read.exists() else ""


def _tick_log(root: Path) -> str:
    return (root / "home" / "logs" / "finisher-tick.log").read_text()


def _switch_on(seed: Path) -> str:
    """A merged change that switches a kind on; returns its commit."""
    newer = _commit(seed, REG, _spaces(["memo"]))
    _git(seed, "push", "-q", "origin", "main")
    return newer


def test_the_tick_brings_a_main_behind_origin_forward_then_reads_the_newer_workspaces_json(tmp_path: Path) -> None:
    root, repo, seed = _smd_ops(tmp_path, "tick-behind")
    old = _git(repo, "rev-parse", "--short", "HEAD")
    newer = _switch_on(seed)
    assert _ticked(root) == _spaces(["memo"])
    assert _git(repo, "rev-parse", "HEAD") == newer
    assert f"checkout {old} -> {newer[:7]}" in _tick_log(root)


def test_the_tick_moves_the_detached_head_triage_leaves_and_reads_the_newer_workspaces_json(tmp_path: Path) -> None:
    root, repo, seed = _smd_ops(tmp_path, "tick-detached")
    _git(repo, "checkout", "-q", "--detach", "origin/main")  # as bin/ops-triage leaves it, hourly
    newer = _switch_on(seed)
    assert _ticked(root) == _spaces(["memo"])
    assert _git(repo, "rev-parse", "HEAD") == newer
    assert _git(repo, "rev-parse", "--abbrev-ref", "HEAD") == "HEAD"  # still detached, as triage keeps it


def test_the_tick_never_moves_a_checkout_with_a_changed_tracked_file_and_still_runs_on_it(tmp_path: Path) -> None:
    root, repo, seed = _smd_ops(tmp_path, "tick-dirty")
    before = _git(repo, "rev-parse", "HEAD")
    (repo / CANDIDATES).write_text("# a person's edit\n")
    _switch_on(seed)
    assert _ticked(root) == _spaces([])  # ran, on the checkout as it is
    assert _git(repo, "rev-parse", "HEAD") == before
    assert (repo / CANDIDATES).read_text() == "# a person's edit\n"
    assert "checkout not moved (checkout has changes to tracked files), running on" in _tick_log(root)


def _on_a_branch(repo: Path) -> None:
    _git(repo, "checkout", "-q", "-b", "wip", "--track", "origin/main")  # its own pull would land


def _main_ahead(repo: Path) -> None:
    _commit(repo, "operator/local.py", "y = 2\n")


def _detached_off_main(repo: Path) -> None:
    _git(repo, "checkout", "-q", "--detach")
    _commit(repo, "operator/x.py", "z = 3\n")


def test_the_tick_never_moves_a_branch_a_commit_of_its_own_or_a_head_off_main_and_still_runs(tmp_path: Path) -> None:
    for case, change, why in (("tick-branch", _on_a_branch, "checkout is on wip, not main"),
                              ("tick-ahead", _main_ahead, "main has commits origin/main does not"),
                              ("tick-off-main", _detached_off_main, "detached HEAD has commits origin/main does not")):  # fmt: skip
        root, repo, seed = _smd_ops(tmp_path, case)
        change(repo)
        before = _git(repo, "rev-parse", "HEAD")
        _switch_on(seed)
        assert _ticked(root) == _spaces([]), case
        assert _git(repo, "rev-parse", "HEAD") == before, case
        assert f"checkout not moved ({why}), running on" in _tick_log(root), case


def test_a_failed_fetch_never_stops_the_tick(tmp_path: Path) -> None:
    """Within a day of a good fetch it runs on main's commit (the helper's note); past a day, or never fetched,
    it says so and still runs: the tick never stops finishing jobs because GitHub cannot be reached."""
    root, repo, _ = _smd_ops(tmp_path, "tick-offline")
    assert _ticked(root) == _spaces([])  # online: fetched, and the good fetch recorded
    _break_origin(repo)
    assert _ticked(root) == _spaces([])
    assert f"fetch failed, running on {_git(repo, 'rev-parse', '--short', 'HEAD')}" in _tick_log(root)
    root, repo, _ = _smd_ops(tmp_path, "tick-never-fetched")
    _break_origin(repo)
    assert _ticked(root) == _spaces([])
    assert "checkout not moved (fetch failed, and no fetch has worked for a day), running on" in _tick_log(root)
