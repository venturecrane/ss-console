"""The monitor agent's keep-alive (bin/ops-monitor) and the work runner's hand-off of a firm job request
(bin/ops-workrunner-run ``to_monitor``): one agent when work waits, none when none does, one page when it ends
with the same work waiting, and the runner's one task under the monitor-* name a person's attach never takes.
Every value is invented."""

from __future__ import annotations

import json
import os
import subprocess
import time
from pathlib import Path

BIN = Path(__file__).resolve().parents[2] / "bin"
ROW = "01HMMMMMMMMMMMMMMMMMMMMMMM"


def _exe(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text)
    path.chmod(0o755)


def _monitor(tmp_path: Path, *, enabled: bool = True, lock_free: bool = True, agent: str = "") -> dict:
    home, repo, fake = tmp_path / "home", tmp_path / "repo", tmp_path / "bin"
    (home / "inbox").mkdir(parents=True, exist_ok=True)
    (home / ".ops-secrets").write_text("OPS_SEAT_APP=hermes-x\nOPS_HC_URL=https://hc.invalid/x\n")
    ws = {"workspaces": {"x": {"seat_app": "hermes-x", "monitor": {"enabled": enabled}}}}
    (repo / "operator" / "ops-machine").mkdir(parents=True, exist_ok=True)
    (repo / "operator" / "ops-machine" / "workspaces.json").write_text(json.dumps(ws))
    _exe(fake / "flock", f"#!/bin/sh\nexit {0 if lock_free else 1}\n")
    _exe(fake / "curl", f'#!/bin/sh\necho "$@" >> {tmp_path}/pages\n')
    _exe(fake / "ops-job", '#!/bin/sh\nexec "$@"\n')
    _exe(fake / "claude", f'#!/bin/sh\necho "$@" >> {tmp_path}/agents\n{agent}\n')
    return {
        "PATH": f"{fake}:{os.environ['PATH']}",
        "HOME": str(home),
        "OPS_REPO": str(repo),
        "OPS_JOB": str(fake / "ops-job"),
        "OPS_CLAUDE_SHIM": str(fake / "claude"),
    }


def _run(env: dict) -> None:
    subprocess.run([str(BIN / "ops-monitor")], env=env, check=True, timeout=20)  # noqa: S603 - the script under test


def _lines(path: Path) -> list[str]:
    return path.read_text().splitlines() if path.exists() else []


def test_no_work_starts_no_agent(tmp_path: Path) -> None:
    env = _monitor(tmp_path)
    (Path(env["HOME"]) / "inbox" / f"pending-20261215T000000-{ROW}.md").write_text("SMD's\n")
    _run(env)
    assert _lines(tmp_path / "agents") == [] and _lines(tmp_path / "pages") == []


def test_a_waiting_task_starts_one_agent_with_its_spend_limit(tmp_path: Path) -> None:
    """FALSIFIER: drop the monitor-* glob from waiting() and nothing starts; drop --max-budget-usd and the
    agent runs with no limit of Claude Code's."""
    inbox = tmp_path / "home" / "inbox"
    claim = f"mv {inbox}/monitor-20261215T000000-{ROW}.md {inbox}/closed-monitor-20261215T000000-{ROW}.md"
    env = _monitor(tmp_path, agent=claim)
    (inbox / f"monitor-20261215T000000-{ROW}.md").write_text("task\n")
    _run(env)
    (args,) = _lines(tmp_path / "agents")
    assert args.startswith("-p ") and ROW in args and "--max-budget-usd 10 --permission-mode auto" in args
    assert _lines(tmp_path / "pages") == []


def test_an_ended_worker_with_no_outcome_line_starts_the_agent(tmp_path: Path) -> None:
    env = _monitor(tmp_path, agent="true")
    (Path(env["HOME"]) / "inbox" / f"task-monitor-20261215T000000-{ROW}.md").write_text("task\n")
    _run(env)
    assert len(_lines(tmp_path / "agents")) == 1


def test_the_same_work_still_waiting_pages_once_and_starts_nothing_more(tmp_path: Path) -> None:
    env = _monitor(tmp_path, agent="true")
    (Path(env["HOME"]) / "inbox" / f"monitor-20261215T000000-{ROW}.md").write_text("task\n")
    _run(env)
    _run(env)
    (page,) = _lines(tmp_path / "pages")
    assert ROW in page and "agent_ended_work_waiting" in page and "/fail" in page
    assert len(_lines(tmp_path / "agents")) == 1


def test_the_agent_is_not_given_the_lock(tmp_path: Path) -> None:
    """FALSIFIER: take 9>&- off the launch and fd 9 is open in the agent, so a worker it leaves running keeps
    the lock and no new request starts until that worker ends (the 2026-12-07 ops-lock-run incident)."""
    agent = f"if (: >&9) 2>/dev/null; then echo open; else echo closed; fi > {tmp_path}/fd9"
    env = _monitor(tmp_path, agent=agent)
    (Path(env["HOME"]) / "inbox" / f"monitor-20261215T000000-{ROW}.md").write_text("task\n")
    _run(env)
    assert _lines(tmp_path / "fd9") == ["closed"]


def test_every_worker_on_a_request_shares_its_one_cap(tmp_path: Path) -> None:
    """FALSIFIER: pass the cap file's number each time and a request sent back spends its cap again."""
    env = _monitor(tmp_path)
    home = Path(env["HOME"])
    task = home / "inbox" / f"task-monitor-20261215T000000-{ROW}.md"
    task.write_text("task\n")
    runs = home / "workrunner" / ROW / "worker-runs"
    runs.parent.mkdir(parents=True)
    (home / "workrunner" / ROW / "cap_usd").write_text("5.00\n")

    def start() -> str:
        cmd = [str(BIN / "ops-monitor-worker"), str(task)]
        got = subprocess.run(cmd, env=env, capture_output=True, text=True, timeout=20, check=False)  # noqa: S603 - the script under test
        pid = home / "state" / "monitor" / f"worker-{ROW}.pid"
        for _ in range(100):
            try:
                os.kill(int(pid.read_text()), 0)
            except (OSError, ValueError):  # no pid file, or the worker has ended
                break
            time.sleep(0.05)
        return got.stdout

    assert start().startswith(f"WORKER {ROW} ")  # the first worker: nothing spent yet, the whole cap
    assert "--max-budget-usd 5.00 " in _lines(tmp_path / "agents")[-1]
    (runs / "a.json").write_text('{"total_cost_usd": 3.25}\n')
    assert start().startswith(f"WORKER {ROW} ")
    assert "--max-budget-usd 1.75 " in _lines(tmp_path / "agents")[-1]
    (runs / "b.json").write_text('{"total_cost_usd": 1.5}\n')
    assert start().strip() == f"WORKER {ROW} cap_spent"
    assert len(_lines(tmp_path / "agents")) == 2


def test_off_or_already_running_starts_nothing(tmp_path: Path) -> None:
    for i, kw in enumerate(({"enabled": False}, {"lock_free": False})):
        env = _monitor(tmp_path / str(i), **kw)
        (Path(env["HOME"]) / "inbox" / f"monitor-20261215T000000-{ROW}.md").write_text("task\n")
        _run(env)
        assert _lines(tmp_path / str(i) / "agents") == []


def test_the_runner_leaves_a_request_one_monitor_task_and_runs_no_model(tmp_path: Path) -> None:
    """A ``to_monitor`` ending: the claim ends done, one ~/inbox/monitor-<stamp>-<row>.md is left (never a
    pending-* a person's attach takes), and a second ending leaves no second task."""
    home, repo, fake = tmp_path / "home", tmp_path / "repo", tmp_path / "bin"
    home.mkdir()
    (home / ".ops-secrets").write_text("FLY_API_TOKEN=t\nOPS_SEAT_APP=hermes-x\n")
    (home / "workrunner" / ROW).mkdir(parents=True)
    (home / "workrunner" / ROW / "cap_usd").write_text("20.00\n")
    _exe(
        repo / "operator" / "runners" / "jobs" / ".venv" / "bin" / "python",
        f'#!/bin/sh\ncase "$*" in *--check-kind*) exit 0 ;; esac\necho "WORKRUNNER_END {ROW} to_monitor"\n',
    )
    _exe(fake / "ops-finisher-claim", f'#!/bin/sh\necho "$@" >> {tmp_path}/claim.log\n')
    _exe(
        fake / "git",
        '#!/bin/sh\ncase "$*" in *symbolic-ref*) echo main ;; *--git-dir*) echo "$HOME" ;; *) echo abc1234 ;; esac\n',
    )
    _exe(repo / "operator" / "workrunner_adapters" / "lane_python.py", "")
    (repo / "operator" / "workrunner_adapters" / "worker_cli.py").write_text("no_subscription\n")
    env = {
        "PATH": f"{fake}:{os.environ['PATH']}",
        "HOME": str(home),
        "OPS_WORKRUNNER_AGENT": "true",
        "OPS_REPO": str(repo),
        "OPS_FINISHER_BIN": str(fake),
    }
    for _ in range(2):
        subprocess.run([str(BIN / "ops-workrunner-run"), ROW, "1"], env=env, check=True, timeout=25)  # noqa: S603 - the script under test and a fixed row id
    tasks = sorted(p.name for p in (home / "inbox").iterdir())
    assert len(tasks) == 1 and tasks[0].startswith("monitor-") and tasks[0].endswith(f"-{ROW}.md")
    assert "20.00" in (home / "inbox" / tasks[0]).read_text()
    assert _lines(tmp_path / "claim.log") == [f"end {ROW} 1 done to_monitor"] * 2


def _runner(tmp_path: Path, line: str) -> tuple[Path, dict]:
    """bin/ops-workrunner-run with a fake checkout whose driver prints ``line``."""
    home, repo, fake = tmp_path / "home", tmp_path / "repo", tmp_path / "bin"
    home.mkdir(exist_ok=True)
    (home / ".ops-secrets").write_text("FLY_API_TOKEN=t\nOPS_SEAT_APP=hermes-x\n")
    (home / "workrunner" / ROW).mkdir(parents=True, exist_ok=True)
    (home / "workrunner" / ROW / "cap_usd").write_text("20.00\n")
    _exe(
        repo / "operator" / "runners" / "jobs" / ".venv" / "bin" / "python",
        f'#!/bin/sh\ncase "$*" in *--check-kind*) exit 0 ;; esac\necho "{line}"\n',
    )
    _exe(fake / "ops-finisher-claim", f'#!/bin/sh\necho "$@" >> {tmp_path}/claim.log\n')
    _exe(
        fake / "git",
        '#!/bin/sh\ncase "$*" in *symbolic-ref*) echo main ;; *--git-dir*) echo "$HOME" ;; *) echo abc1234 ;; esac\n',
    )
    _exe(repo / "operator" / "workrunner_adapters" / "lane_python.py", "")
    (repo / "operator" / "workrunner_adapters" / "worker_cli.py").write_text("no_subscription\n")
    run_env = {
        "PATH": f"{fake}:{os.environ['PATH']}",
        "HOME": str(home),
        "OPS_WORKRUNNER_AGENT": "true",
        "OPS_REPO": str(repo),
        "OPS_FINISHER_BIN": str(fake),
    }
    return home, run_env


def test_the_monitors_task_names_the_prepared_matter_and_never_the_raw_files(tmp_path: Path) -> None:
    """FALSIFIER: put inputs/matter back in the task's work line and the worker is told to read the raw files."""
    home, run_env = _runner(tmp_path, f"WORKRUNNER_END {ROW} to_monitor")
    (home / "workrunner" / ROW / "prepared").mkdir()
    (home / "workrunner" / ROW / "prepared" / "READY").write_text("")
    subprocess.run([str(BIN / "ops-workrunner-run"), ROW, "1"], env=run_env, check=True, timeout=25)  # noqa: S603 - the script under test and a fixed row id
    (task,) = (home / "inbox").iterdir()
    text = task.read_text()
    assert f"{home}/workrunner/{ROW}/prepared/" in text and "index.json" in text
    assert "inputs/matter" not in text and f"prepare_matter read {ROW}" in text


def test_a_prepare_not_done_in_its_sitting_continues_and_leaves_no_task_yet(tmp_path: Path) -> None:
    home, run_env = _runner(tmp_path, f"WORKRUNNER_END {ROW} continue:prepare.40.2")
    subprocess.run([str(BIN / "ops-workrunner-run"), ROW, "1"], env=run_env, check=True, timeout=25)  # noqa: S603 - the script under test and a fixed row id
    assert _lines(tmp_path / "claim.log") == [f"end {ROW} 1 continue continue:prepare.40.2"]
    assert not (home / "inbox").exists() or list((home / "inbox").iterdir()) == []


def _claim(home: Path, *args: str, now: int) -> str:
    claim_env = {
        "PATH": os.environ["PATH"],
        "HOME": str(home),
        "OPS_FINISHER_NOW": str(now),
        "OPS_FINISHER_FREE_MB": "99999",
        "OPS_FINISHER_BOOT_ID": "boot-a",
        "OPS_FINISHER_LAUNCH": "true",
    }
    argv = [str(BIN / "ops-finisher-claim"), *args]
    return subprocess.run(argv, env=claim_env, capture_output=True, text=True, check=True).stdout  # noqa: S603 - the script under test


def test_a_request_whose_prepare_continues_is_offered_again_and_held_only_when_it_stops_moving(tmp_path: Path) -> None:
    """The marker carries the prepare's progress (pages and summaries done): a prepare that moves is offered
    again every tick, never held; the same marker three times running is held workrunner_no_progress."""
    t = 1_000_000
    assert _claim(tmp_path, "start", ROW, "as_asked", "workrunner", now=t).split()[0] == "STARTED"
    for i in range(5):
        mark = f"continue:prepare.{40 * (i + 1)}.{i}"
        assert _claim(tmp_path, "end", ROW, "1", "continue", mark, now=t + 10 + i * 10).split()[2] == "continue"
        assert "(continue)" in _claim(tmp_path, "start", ROW, "as_asked", "workrunner", now=t + 15 + i * 10)
    at = t + 100
    for _ in range(2):
        _claim(tmp_path, "end", ROW, "1", "continue", "continue:prepare.300.9", now=at)
        _claim(tmp_path, "start", ROW, "as_asked", "workrunner", now=at + 5)
        at += 10
    out = _claim(tmp_path, "end", ROW, "1", "continue", "continue:prepare.300.9", now=at)
    assert out.split() == ["ENDED", ROW, "held", "workrunner_no_progress"]
