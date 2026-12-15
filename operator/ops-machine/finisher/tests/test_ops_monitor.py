"""The monitor agent's keep-alive (bin/ops-monitor) and the work runner's hand-off of a firm job request
(bin/ops-workrunner-run ``to_monitor``): one agent when work waits, none when none does, one page when it ends
with the same work waiting, and the runner's one task under the monitor-* name a person's attach never takes.
Both launches name their model from workspaces.json, the worker runs with the settings that keep it off the raw
matter, and every spend on a row (prepare's included) comes off its one cap. Every value is invented."""

from __future__ import annotations

import json
import os
import re
import subprocess
import time
from pathlib import Path

BIN = Path(__file__).resolve().parents[2] / "bin"
FINISHER = Path(__file__).resolve().parents[1]
ROW = "01HMMMMMMMMMMMMMMMMMMMMMMM"
MODELS = {"model": "model-monitor-x", "worker_model": "model-worker-x"}


def _exe(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text)
    path.chmod(0o755)


def _config(repo: Path, monitor: dict) -> None:
    ws = {"workspaces": {"x": {"seat_app": "hermes-x", "monitor": monitor}}}
    (repo / "operator" / "ops-machine").mkdir(parents=True, exist_ok=True)
    (repo / "operator" / "ops-machine" / "workspaces.json").write_text(json.dumps(ws))


def _monitor(
    tmp_path: Path, *, enabled: bool = True, lock_free: bool = True, agent: str = "", models: dict | None = None
) -> dict:
    home, repo, fake = tmp_path / "home", tmp_path / "repo", tmp_path / "bin"
    (home / "inbox").mkdir(parents=True, exist_ok=True)
    (home / ".ops-secrets").write_text("OPS_SEAT_APP=hermes-x\nOPS_HC_URL=https://hc.invalid/x\n")
    _config(repo, {"enabled": enabled, **(MODELS if models is None else models)})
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
    assert "--model model-monitor-x " in args
    assert _lines(tmp_path / "pages") == []


def test_a_model_missing_from_config_starts_nothing_and_pages_once(tmp_path: Path) -> None:
    """FALSIFIER: start the agent with no --model and it runs on whatever Claude Code defaults to, unnamed; or
    page every tick and SMD is paged every five minutes for one outage."""
    for missing in ("model", "worker_model"):
        base = tmp_path / missing
        env = _monitor(base, agent="true", models={k: v for k, v in MODELS.items() if k != missing})
        (Path(env["HOME"]) / "inbox" / f"monitor-20261215T000000-{ROW}.md").write_text("task\n")
        _run(env)
        _run(env)
        assert _lines(base / "agents") == []
        (page,) = _lines(base / "pages")
        assert ROW in page and "monitor_no_model" in page
        _config(base / "repo", {"enabled": True, **MODELS})  # named again: the agent starts
        _run(env)
        assert len(_lines(base / "agents")) == 1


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


def _start_worker(env: dict, task: Path) -> str:
    home = Path(env["HOME"])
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


def _worker_row(env: dict, cap: str) -> Path:
    home = Path(env["HOME"])
    task = home / "inbox" / f"task-monitor-20261215T000000-{ROW}.md"
    task.write_text("task\n")
    (home / "workrunner" / ROW / "worker-runs").mkdir(parents=True)
    (home / "workrunner" / ROW / "cap_usd").write_text(f"{cap}\n")
    return task


def test_the_worker_runs_on_its_named_model_with_the_settings_that_keep_it_off_the_raw_matter(tmp_path: Path) -> None:
    """FALSIFIER: drop --settings from the worker's line and nothing stops it reading inputs/matter/ itself;
    drop --model and it runs on an unnamed default."""
    env = _monitor(tmp_path)
    task = _worker_row(env, "5.00")
    assert _start_worker(env, task).startswith(f"WORKER {ROW} ")
    args = _lines(tmp_path / "agents")[-1].split()
    settings = tmp_path / "repo" / "operator" / "ops-machine" / "finisher" / "worker-settings.json"
    assert args[args.index("--model") + 1] == "model-worker-x"
    assert args[args.index("--settings") + 1] == str(settings)


def test_a_worker_with_no_model_in_config_starts_nothing(tmp_path: Path) -> None:
    env = _monitor(tmp_path, models={"model": "model-monitor-x"})
    task = _worker_row(env, "5.00")
    assert _start_worker(env, task).strip() == f"WORKER {ROW} no_model"
    assert _lines(tmp_path / "agents") == []


def test_prepare_spend_comes_off_the_workers_cap(tmp_path: Path) -> None:
    """FALSIFIER: sum only the workers' own run files and the matter's reading is paid a second time from the
    worker's limit."""
    env = _monitor(tmp_path)
    task = _worker_row(env, "20.00")
    runs = Path(env["HOME"]) / "workrunner" / ROW / "worker-runs"
    (runs / "prepare-1.json").write_text('{"total_cost_usd": 7.5}\n')
    assert _start_worker(env, task).startswith(f"WORKER {ROW} ")
    assert "--max-budget-usd 12.50 " in _lines(tmp_path / "agents")[-1]
    (runs / "prepare-2.json").write_text('{"total_cost_usd": 12.25}\n')
    assert _start_worker(env, task).strip() == f"WORKER {ROW} cap_spent"


def _denied(rule_path: str, path: str) -> bool:
    """Whether a Claude Code Read(...) path rule (gitignore style: ``//`` absolute, ``~/`` home) covers ``path``
    for the workspace user, whose home is /home/ops."""
    pattern = "/home/ops/" + rule_path[2:] if rule_path.startswith("~/") else rule_path[1:]
    rx = re.escape(pattern).replace(r"\*\*", "DEEP").replace(r"\*", "[^/]*").replace("DEEP", ".*")
    return re.fullmatch(rx, path) is not None


def test_the_worker_settings_deny_reading_the_raw_matter_and_nothing_prepared(tmp_path: Path) -> None:
    """FALSIFIER: a rule on inputs/matter/* (one level) leaves a file in a subfolder readable; a rule on the
    row's home denies prepared/ too and the worker can read nothing."""
    deny = json.loads((FINISHER / "worker-settings.json").read_text())["permissions"]["deny"]
    reads = [r[len("Read(") : -1] for r in deny if r.startswith("Read(")]
    row = f"/home/ops/workrunner/{ROW}"
    for path in (f"{row}/inputs/matter/a.pdf", f"{row}/inputs/matter/sub/deep/b.docx"):
        assert any(_denied(r, path) for r in reads), path
    for path in (f"{row}/prepared/text/a.txt", f"{row}/prepared/index.json", f"{row}/inputs/request/r.eml"):
        assert not any(_denied(r, path) for r in reads), path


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


def test_the_briefs_send_the_matter_through_prepared_and_leave_format_and_quotes_to_code() -> None:
    """The briefs are the agents' program (a model-read rule). FALSIFIER: put the hand-made format compare back,
    or drop the read command, and the worker pays twice for the matter or compares by hand what code checks."""
    work = (FINISHER / "hand-work-brief.md").read_text()
    monitor = (FINISHER / "monitor-brief.md").read_text()
    said = {
        "work: the prepared index first": "prepared/index.json" in work,
        "work: the read command": "-m workrunner_adapters.prepare_matter read <row>" in work,
        "work: claims in the result": '"claims"' in work,
        "work: check.json when sent back": "check.json" in work,
        "work: the Document Library start": "Document Library" in work,
        "monitor: check_failed sends back": "STAGED <row> check_failed" in monitor and "check.json" in monitor,
        "neither: the format compare": "compares clean" not in work + monitor,
        "neither: the word-for-word compare": "word for word" not in work + monitor,
    }
    assert [k for k, ok in said.items() if not ok] == []
