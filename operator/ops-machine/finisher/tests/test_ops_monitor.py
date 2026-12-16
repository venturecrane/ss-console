"""The monitor agent's keep-alive (bin/ops-monitor) and the work runner's hand-off of a firm job request
(bin/ops-workrunner-run ``to_monitor``): one agent when work waits, none when none does, one page when it ends
with the same work waiting, and the runner's one task under the monitor-* name a person's attach never takes.
Both launches name their model from workspaces.json, the worker runs with the settings that keep it off the raw
matter, and every spend on a row (prepare's included) comes off its one cap. Every value is invented."""

from __future__ import annotations

import fnmatch
import json
import os
import re
import subprocess
import sys
import time
from pathlib import Path

import pytest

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
    _exe(fake / "ops-job", f'#!/bin/sh\necho "$@" >> {tmp_path}/jobs\nexec "$@"\n')
    claude = f'#!/bin/sh\necho "$@" >> {tmp_path}/agents\n{agent}\n'
    claude += '[ -n "${FAKE_SILENT:-}" ] || echo "{\\"total_cost_usd\\": ${FAKE_COST:-0}, \\"session_id\\": \\"${FAKE_SESSION:-}\\"}"\n'
    _exe(fake / "claude", claude)
    # The adapters, as code runs them: each call logged, each answer set by the test.
    # The hold test is the real one (workrunner_adapters/still_ours.py), as bin/ops-monitor runs it.
    # FAKE_HOLD_BROKEN: the module fails at import, as a broken checkout's would: a stub package that raises, first
    # on the path, shadows every other copy, an installed one included (CI installs ./operator editable, so a path
    # with no checkout on it still imports the real module there).
    broken = tmp_path / "broken-checkout" / "workrunner_adapters"
    broken.mkdir(parents=True, exist_ok=True)
    (broken / "__init__.py").write_text('raise ImportError("invented: a broken checkout")\n')
    py = '#!/bin/sh\ncase "$2" in *still_ours) root=' + str(BIN.parents[1]) + "\n"
    py += f'  [ -z "${{FAKE_HOLD_BROKEN:-}}" ] || root={broken.parent}\n'
    py += f'  PYTHONPATH="$root" exec {sys.executable} "$@" ;; esac\n'
    py += f'echo "$@" >> {tmp_path}/py\ncase "$2" in\n'
    py += '  *handover_from_worker) echo "STAGED $3 ${FAKE_STAGE:-staged_for_check}" ;;\n'
    py += '  *seat_job) echo "WORKRUNNER_END $3 ${FAKE_FINISH:-delivered}" ;;\n'
    py += '  *prepare_matter) echo "${FAKE_PREPARE:-ready}" ;;\n'
    py += '  *handover_job) echo "${FAKE_REFRESH:-REFRESHED $4 0}" ;;\nesac\n'
    _exe(fake / "python", py)
    _exe(
        fake / "ops-monitor-worker",
        f'#!/bin/sh\necho "$@" >> {tmp_path}/workers\necho "${{FAKE_WORKER:-WORKER {ROW} 1 out}}"\n',
    )
    return {
        "PATH": f"{fake}:{os.environ['PATH']}",
        "HOME": str(home),
        "OPS_REPO": str(repo),
        "OPS_JOB": str(fake / "ops-job"),
        "OPS_CLAUDE_SHIM": str(fake / "claude"),
        "OPS_PY": str(fake / "python"),
        "OPS_WORKER": str(fake / "ops-monitor-worker"),
        "OPS_WORKSPACE_SLUG": "x",
    }


def _ran(home: Path, row: str = ROW) -> None:
    """A worker has already run on the row (at no cost), so what is left of it is the agent's to judge."""
    runs = home / "workrunner" / row / "worker-runs"
    runs.mkdir(parents=True, exist_ok=True)
    (runs / "worker-1.given").write_text("0\n")
    (runs / "worker-1.json").write_text('{"total_cost_usd": 0}\n')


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
    _ran(inbox.parent)
    _run(env)
    (args,) = _lines(tmp_path / "agents")
    assert args.startswith("-p ") and ROW in args and "--max-budget-usd 2.00 --permission-mode auto" in args
    assert "--model model-monitor-x " in args
    assert _lines(tmp_path / "pages") == []


def test_a_model_missing_from_config_starts_nothing_and_pages_once(tmp_path: Path) -> None:
    """FALSIFIER: start the agent with no --model and it runs on whatever Claude Code defaults to, unnamed; or
    page every tick and SMD is paged every five minutes for one outage."""
    for missing in ("model", "worker_model"):
        base = tmp_path / missing
        env = _monitor(base, agent="true", models={k: v for k, v in MODELS.items() if k != missing})
        (Path(env["HOME"]) / "inbox" / f"monitor-20261215T000000-{ROW}.md").write_text("task\n")
        _ran(Path(env["HOME"]))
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
    _ran(Path(env["HOME"]))
    _run(env)
    assert len(_lines(tmp_path / "agents")) == 1


def test_the_same_work_still_waiting_pages_once_and_starts_nothing_more(tmp_path: Path) -> None:
    env = _monitor(tmp_path, agent="true")
    (Path(env["HOME"]) / "inbox" / f"monitor-20261215T000000-{ROW}.md").write_text("task\n")
    _ran(Path(env["HOME"]))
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
    _ran(Path(env["HOME"]))
    _run(env)
    assert _lines(tmp_path / "fd9") == ["closed"]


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
    (home / "workrunner" / ROW / "prepared").mkdir()
    (home / "workrunner" / ROW / "prepared" / "READY").touch()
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


def test_every_worker_on_a_request_shares_its_one_cap(tmp_path: Path) -> None:
    """FALSIFIER: pass the cap file's number each time and a request sent back spends its cap again."""
    env = _monitor(tmp_path)
    task = _worker_row(env, "8.00")
    runs = Path(env["HOME"]) / "workrunner" / ROW / "worker-runs"
    assert _start_worker(env, task).startswith(f"WORKER {ROW} ")  # $2 to judge, $1.20 to read, $4.80 to work
    assert "--max-budget-usd 4.80 " in _lines(tmp_path / "agents")[-1]
    (runs / "a.json").write_text('{"total_cost_usd": 3.25}\n')
    assert _start_worker(env, task).startswith(f"WORKER {ROW} ")  # $4.75 left: $2 to judge, $1 to read
    assert "--max-budget-usd 1.75 " in _lines(tmp_path / "agents")[-1]
    (runs / "b.json").write_text('{"total_cost_usd": 1.5}\n')
    assert _start_worker(env, task).strip() == f"WORKER {ROW} cap_spent"
    assert len(_lines(tmp_path / "agents")) == 2


def test_prepare_spend_comes_off_the_workers_cap(tmp_path: Path) -> None:
    """FALSIFIER: sum only the workers' own run files and the matter's reading is paid a second time from the
    worker's limit."""
    env = _monitor(tmp_path)
    task = _worker_row(env, "20.00")
    runs = Path(env["HOME"]) / "workrunner" / ROW / "worker-runs"
    (runs / "prepare-1.json").write_text('{"total_cost_usd": 7.5}\n')
    assert _start_worker(env, task).startswith(f"WORKER {ROW} ")
    assert "--max-budget-usd 8.40 " in _lines(tmp_path / "agents")[-1]  # $12.50 left: $2 to judge, $2.10 to read
    (runs / "prepare-2.json").write_text('{"total_cost_usd": 12.25}\n')
    assert _start_worker(env, task).strip() == f"WORKER {ROW} cap_spent"


def test_a_read_allowance_is_split_off_what_is_left(tmp_path: Path) -> None:
    """FALSIFIER: give the worker all that is left and the pages it reads on demand overrun the request's cap."""
    env = _monitor(tmp_path)
    task = _worker_row(env, "20.00")
    runs = Path(env["HOME"]) / "workrunner" / ROW / "worker-runs"
    (runs / "read-1.json").write_text('{"total_cost_usd": 0.75}\n')  # an earlier worker's page reads
    assert _start_worker(env, task).startswith(f"WORKER {ROW} ")
    got = json.loads((Path(env["HOME"]) / "workrunner" / ROW / "read_allowance_usd").read_text())
    assert got == {"allowance_usd": 3.45, "reads_before_usd": 0.75}  # a fifth of the $19.25 left past $2 to judge
    assert "--max-budget-usd 13.80 " in _lines(tmp_path / "agents")[-1]


def test_a_killed_worker_counts_all_it_was_given(tmp_path: Path) -> None:
    """FALSIFIER: count only the JSON lines and a worker killed before it wrote one spent nothing, so every
    kill hands the next worker the whole cap again."""
    env = _monitor(tmp_path)
    task = _worker_row(env, "20.00")
    runs = Path(env["HOME"]) / "workrunner" / ROW / "worker-runs"
    (runs / "worker-1.given").write_text("5.00\n")  # a $5 run, killed before it wrote anything
    assert _start_worker(env, task).startswith(f"WORKER {ROW} ")
    allowance = json.loads((Path(env["HOME"]) / "workrunner" / ROW / "read_allowance_usd").read_text())["allowance_usd"]
    args = _lines(tmp_path / "agents")[-1].split()
    assert allowance + float(args[args.index("--max-budget-usd") + 1]) == 13.0  # $15 left, $2 held to judge
    assert (runs / "worker-2.given").exists()  # the next free number, never the killed run's


def test_the_agents_spend_is_split_across_the_rows_it_was_given(tmp_path: Path) -> None:
    """FALSIFIER: leave the agent's own spend off the rows and a request it keeps going round on never ends at
    its cap."""
    env = _monitor(tmp_path) | {"FAKE_COST": "4"}
    home = Path(env["HOME"])
    rows = [ROW, ROW.replace("M", "N")]
    for i, row in enumerate(rows):
        (home / "inbox" / f"monitor-2026121{i}T000000-{row}.md").write_text("task\n")
        _ran(home, row)
        (home / "workrunner" / row).mkdir(parents=True, exist_ok=True)
        (home / "workrunner" / row / "cap_usd").write_text("20.00\n")
    _run(env)
    for row in rows:
        (spend,) = (home / "workrunner" / row / "worker-runs").glob("monitor-*.json")
        assert json.loads(spend.read_text()) == {"total_cost_usd": 2.0}


def _ended(env: dict, check: dict | None = None) -> Path:
    """A claimed task whose worker ended READY TO FILE, and the check.json code would write for it."""
    home = Path(env["HOME"])
    task = home / "inbox" / f"task-monitor-20261215T000000-{ROW}.md"
    task.write_text("task\n")
    (home / "outbox" / f"worker-{ROW}.md").parent.mkdir(parents=True, exist_ok=True)
    (home / "outbox" / f"worker-{ROW}.md").write_text("example x\nOUTCOME: READY TO FILE\n")
    _ran(home)
    if check is not None:
        (home / "workrunner" / ROW / "check.json").write_text(json.dumps(check))
    return task


def _prepared(env: dict) -> None:
    """Wait for a detached re-prepare to end (its pid file goes when it does)."""
    pid = Path(env["HOME"]) / "state" / "monitor" / f"prepare-{ROW}.pid"
    for _ in range(200):
        if not pid.exists():
            return
        time.sleep(0.05)


def _closed(env: dict) -> list[str]:
    return sorted(p.name for p in (Path(env["HOME"]) / "inbox").iterdir())


def test_a_failed_check_is_sent_back_by_code_with_no_agent(tmp_path: Path) -> None:
    """FALSIFIER: leave check_failed to the agent and every failed check pays for an agent run."""
    env = _monitor(tmp_path) | {"FAKE_STAGE": "check_failed"}
    task = _ended(env, {"ok": False, "findings": [{"code": "quote_not_on_page", "claim": 0}]})
    _run(env)
    assert _lines(tmp_path / "agents") == []
    assert _lines(tmp_path / "workers") == [str(task)]
    assert "Sent back:" in task.read_text() and f"workrunner/{ROW}/check.json" in task.read_text()
    assert _lines(tmp_path / "pages") == []


def test_a_repeated_check_failure_is_a_persons(tmp_path: Path) -> None:
    """FALSIFIER: send a repeat back and the worker goes round on the same findings until the cap."""
    env = _monitor(tmp_path) | {"FAKE_STAGE": "check_failed"}
    _ended(env, {"ok": False, "repeat": True, "findings": [{"code": "quote_not_on_page", "claim": 0}]})
    _run(env)
    assert _lines(tmp_path / "workers") == [] and _lines(tmp_path / "agents") == []
    names = _closed(env)
    assert f"closed-monitor-20261215T000000-{ROW}.md" in names
    assert any(n.startswith("pending-") and n.endswith(f"-{ROW}-person.md") for n in names)
    (page,) = _lines(tmp_path / "pages")
    assert ROW in page and "check_repeat" in page


def test_an_unfixable_finding_is_never_sent_back(tmp_path: Path) -> None:
    """FALSIFIER: send an unfixable finding back and the worker is asked to fix our setup."""
    for code, prepared in (("not_prepared", True), ("no_library_example", False)):
        base = tmp_path / code
        env = _monitor(base) | {"FAKE_STAGE": "check_failed"}
        _ended(env, {"ok": False, "findings": [{"code": code, "fixable": False}]})
        _run(env)
        assert _lines(base / "workers") == [] and _lines(base / "agents") == []
        prepare = [c for c in _lines(base / "py") if "prepare_matter" in c]
        if prepared:  # the matter is prepared again, the row stays open, and it is checked again once ready
            _prepared(env)
            prepare = [c for c in _lines(base / "py") if "prepare_matter" in c]
            assert len(prepare) == 1 and _lines(base / "pages") == []
            _run(env)
            assert len([c for c in _lines(base / "py") if "handover_from_worker" in c]) == 2
        else:
            assert prepare == []
            (page,) = _lines(base / "pages")
            assert "setup_fault" in page


def test_a_judged_result_is_finished_by_code(tmp_path: Path) -> None:
    """A clean stage waits for the agent; once judged, code runs the finish and closes the row. FALSIFIER: run
    the finish before the judgment and a result no one judged is filed."""
    env = _monitor(tmp_path, agent=f"touch {tmp_path}/home/state/monitor/judged-{ROW}")  # the agent judges it good
    _ended(env)
    _run(env)
    assert [c for c in _lines(tmp_path / "py") if "seat_job" in c] == []
    assert len(_lines(tmp_path / "agents")) == 1  # the agent, to judge
    _run(env)
    assert len([c for c in _lines(tmp_path / "py") if "seat_job" in c]) == 1
    assert f"closed-monitor-20261215T000000-{ROW}.md" in _closed(env)
    assert len(_lines(tmp_path / "agents")) == 1 and _lines(tmp_path / "pages") == []


def _take_over(env: dict) -> Path:
    """A person takes the row over: their ops-handoff task, claimed in their pane (ops-start), names it."""
    task = Path(env["HOME"]) / "inbox" / "task-20261215T010000-4242.md"
    task.write_text(f"Invented hand work on request {ROW}.\n")
    return task


def _files(tmp_path: Path) -> list[str]:
    return [c for c in _lines(tmp_path / "py") if "seat_job" in c or "handover_from_worker" in c]


def test_a_judged_row_a_person_then_takes_over_files_nothing_sends_nothing_and_starts_no_worker(
    tmp_path: Path,
) -> None:
    """FALSIFIER: drop the hold check from tend() and the finish files and replies on a row a person is doing by
    hand, the job runner and the person both finishing it."""
    env = _monitor(tmp_path, agent=f"touch {tmp_path}/home/state/monitor/judged-{ROW}")
    _ended(env)
    _run(env)  # staged and judged
    assert [c for c in _lines(tmp_path / "py") if "seat_job" in c] == []
    agents = len(_lines(tmp_path / "agents"))
    hand = _take_over(env)
    for _ in range(2):
        _run(env)
    assert [c for c in _lines(tmp_path / "py") if "seat_job" in c] == [] and _lines(tmp_path / "workers") == []
    assert len(_lines(tmp_path / "agents")) == agents and _lines(tmp_path / "pages") == []
    assert f"task-monitor-20261215T000000-{ROW}.md" in _closed(env)
    hand.unlink()  # the hold lifts: it carries on to the finish
    _run(env)
    assert len([c for c in _lines(tmp_path / "py") if "seat_job" in c]) == 1
    assert f"closed-monitor-20261215T000000-{ROW}.md" in _closed(env)


def test_a_staged_row_whose_seat_folder_a_person_makes_starts_files_and_sends_nothing(tmp_path: Path) -> None:
    """This afternoon's case: the row is claimed and its worker's result staged, then a person makes the row's
    seat folder. FALSIFIER: read only an ops-handoff task as a hold and the job runner files under them."""
    env = _monitor(tmp_path, agent=f"touch {tmp_path}/home/state/monitor/judged-{ROW}")
    _ended(env)
    _run(env)  # staged, and judged
    agents = len(_lines(tmp_path / "agents"))
    (Path(env["HOME"]) / "work" / "x" / "seat" / ROW).mkdir(parents=True)
    _run(env)
    assert [c for c in _lines(tmp_path / "py") if "seat_job" in c] == [] and _lines(tmp_path / "workers") == []
    assert len(_lines(tmp_path / "agents")) == agents and _lines(tmp_path / "pages") == []


def test_a_finish_a_person_interrupts_waits_unpaged_uncounted_and_carries_on(tmp_path: Path) -> None:
    """The monitor's finish asks the hold itself (--unless-held); held, it waits with no page and no try used.
    FALSIFIER: count it as a try and a person who holds the row past three ticks makes it finish_repeat."""
    env = _monitor(tmp_path, agent=f"touch {tmp_path}/home/state/monitor/judged-{ROW}")
    _ended(env)
    _run(env)
    env["FAKE_FINISH"] = "finish_held_by_person"
    for _ in range(5):
        _run(env)
    finishes = [c for c in _lines(tmp_path / "py") if "seat_job" in c]
    assert len(finishes) == 5 and all("--unless-held" in c for c in finishes)
    assert _lines(tmp_path / "pages") == [] and f"task-monitor-20261215T000000-{ROW}.md" in _closed(env)
    env["FAKE_FINISH"] = "delivered"
    _run(env)
    assert f"closed-monitor-20261215T000000-{ROW}.md" in _closed(env)


def test_a_failed_check_on_a_row_a_person_holds_is_not_sent_back(tmp_path: Path) -> None:
    """FALSIFIER: send it back and a paid worker runs on a row a person is doing by hand."""
    env = _monitor(tmp_path) | {"FAKE_STAGE": "check_failed"}
    task = _ended(env, {"ok": False, "findings": [{"code": "quote_not_on_page", "claim": 0}]})
    hand = _take_over(env)
    _run(env)
    assert _files(tmp_path) == [] and _lines(tmp_path / "workers") == [] and _lines(tmp_path / "agents") == []
    assert "Sent back:" not in task.read_text() and _lines(tmp_path / "pages") == []
    hand.unlink()
    _run(env)
    assert _lines(tmp_path / "workers") == [str(task)] and "Sent back:" in task.read_text()


def test_a_claimed_row_whose_hold_cannot_be_checked_is_held(tmp_path: Path) -> None:
    """The hold check's module cannot be imported: nothing is staged, filed, sent back or paged.
    FALSIFIER: read the failed check as not held and code runs on a row a person may be doing by hand."""
    env = _monitor(tmp_path, agent=f"touch {tmp_path}/home/state/monitor/judged-{ROW}") | {"FAKE_HOLD_BROKEN": "1"}
    _ended(env)
    for _ in range(2):
        _run(env)
    assert _files(tmp_path) == [] and _lines(tmp_path / "workers") == [] and _lines(tmp_path / "agents") == []
    assert _lines(tmp_path / "pages") == []


def test_a_row_the_seat_says_is_closed_at_re_prepare_is_closed_in_again_s_own_spelling(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """prepare_matter.again()'s first read of a delivered or taken-back row, as bin/ops-monitor reads its line.
    FALSIFIER: print the seat's raw refusal (failed:handover_row_already_delivered) and the row is a person's
    setup_fault."""
    from workrunner_adapters import prepare_matter, seat_calls

    for error in ("already_delivered", "not_the_workspaces"):

        class Refusing:
            def __init__(self, *_a: object, **_k: object) -> None:
                pass

            def __call__(self, op: str, _args: dict, why: str = error) -> dict:
                return {"ok": False, "error": why}

        monkeypatch.setattr(seat_calls, "RealSeat", Refusing)
        base = tmp_path / error
        (base / "row" / ROW).mkdir(parents=True)
        line = prepare_matter.again(base / "row" / ROW, "hermes-x", base)
        env = dict(_monitor(base), FAKE_STAGE="check_failed", FAKE_PREPARE=line)
        _ended(env, {"ok": False, "findings": [{"code": "not_prepared", "fixable": False}]})
        _run(env)
        _prepared(env)
        _run(env)
        names = _closed(env)
        assert f"closed-monitor-20261215T000000-{ROW}.md" in names, line
        assert not any(n.startswith("pending-") for n in names) and _lines(base / "pages") == []


def test_the_finish_endings_code_gives_a_person(tmp_path: Path) -> None:
    """may_have_filed at once; a reply that will not go, after three tries (finish_repeat). FALSIFIER: no bound
    and a finish that never succeeds runs every five minutes for ever."""
    for finish, runs, ending in (("help_filing_unproven", 1, "may_have_filed"), ("reply_failed", 4, "finish_repeat")):
        base = tmp_path / finish
        env = _monitor(base, agent=f"touch {base}/home/state/monitor/judged-{ROW}") | {"FAKE_FINISH": finish}
        _ended(env)
        _run(env)  # staged; the agent judges it good
        for _ in range(runs):
            _run(env)
        (page,) = _lines(base / "pages")
        assert ending in page
        assert f"closed-monitor-20261215T000000-{ROW}.md" in _closed(env)


def test_a_seat_out_of_reach_while_staging_closes_nothing_and_is_tried_again(tmp_path: Path) -> None:
    """FALSIFIER: close on every handover_row_* and a seat restart during staging closes a finished document
    unfiled; page on the first miss and every restart pages SMD."""
    env = dict(_monitor(tmp_path), FAKE_STAGE="handover_row_seat_unreachable:fly_ssh")
    task = _ended(env)
    st = Path(env["HOME"]) / "state" / "monitor"
    _run(env)
    _run(env)
    assert task.exists() and not (st / f"staged-{ROW}").exists()
    assert len([c for c in _lines(tmp_path / "py") if "handover_from_worker" in c]) == 2
    assert _lines(tmp_path / "workers") == [] and _lines(tmp_path / "agents") == [] and _lines(tmp_path / "pages") == []
    (st / f"unreached-{ROW}").write_text(f"{int(time.time()) - 3700}\n")  # out of reach for over an hour
    _run(env)
    _run(env)
    (page,) = _lines(tmp_path / "pages")
    assert ROW in page and "seat_unreachable" in page and task.exists()
    _run(dict(env, FAKE_STAGE="handover_row_already_delivered"))  # answered another way: closed
    assert f"closed-monitor-20261215T000000-{ROW}.md" in _closed(env)


def test_a_seat_out_of_reach_while_finishing_uses_no_try_and_the_finish_runs_under_ops_job(tmp_path: Path) -> None:
    """FALSIFIER: count an unreachable seat as a finish try and a restart ends a request as finish_repeat; run
    the finish outside ops-job and the idle stop can cut a filing off halfway."""
    for i, finish in enumerate(("seat_unreachable:timeout", "timeout_expired", "timeout_error")):
        base = tmp_path / str(i)
        agent = f"touch {base}/home/state/monitor/judged-{ROW}"
        env = dict(_monitor(base, agent=agent), FAKE_FINISH=finish)
        task = _ended(env)
        for _ in range(6):
            _run(env)
        assert task.exists() and _lines(base / "pages") == [], finish
        assert len(_lines(base / "agents")) == 1, finish  # judged once; a timed-out finish is never the agent's
        assert not (Path(env["HOME"]) / "state" / "monitor" / f"tries-{ROW}").exists()
        finishes = [c for c in _lines(base / "jobs") if "seat_job" in c]
        assert len(finishes) == 5 and all("--finish-from" in c for c in finishes)


def test_the_agents_limit_is_held_to_what_its_rows_have_left(tmp_path: Path) -> None:
    """A row with nothing left ends cap_used before the agent starts; the agent gets what the others have left,
    and a worker started while it runs counts its share. FALSIFIER: a flat $10 and the agent overruns the
    request's cap on every run."""
    spent, other = ROW, ROW.replace("M", "N")
    agent = f"{BIN}/ops-monitor-worker --left {other} > {tmp_path}/left_while_running"
    env = _monitor(tmp_path, agent=agent)
    home = Path(env["HOME"])
    for row, cap in ((spent, "0.25"), (other, "3.00")):
        (home / "inbox" / f"monitor-20261215T000000-{row}.md").write_text("task\n")
        _ran(home, row)
        (home / "workrunner" / row).mkdir(parents=True, exist_ok=True)
        (home / "workrunner" / row / "cap_usd").write_text(f"{cap}\n")
    _run(env)
    (args,) = _lines(tmp_path / "agents")
    assert "--max-budget-usd 2.00 " in args and spent not in args.split(": ", 1)[1].split(" --")[0]
    assert _lines(tmp_path / "left_while_running") == ["1.00"]  # the running agent's $2 share is counted
    assert [p for p in _lines(tmp_path / "pages") if spent in p and "cap_used" in p] != []
    assert f"closed-monitor-20261215T000000-{spent}.md" in _closed(env)


def test_a_seat_out_of_reach_at_the_refresh_starts_no_worker_and_counts_nothing(tmp_path: Path) -> None:
    """FALSIFIER: start the worker anyway and it builds on a delivered file the firm has since changed."""
    env = dict(_monitor(tmp_path), FAKE_REFRESH="seat_unreachable:fly")
    task = _worker_row(env, "20.00")
    assert _start_worker(env, task).strip() == f"WORKER {ROW} seat_unreachable"
    assert _lines(tmp_path / "agents") == []
    assert list((Path(env["HOME"]) / "workrunner" / ROW / "worker-runs").iterdir()) == []
    assert [c for c in _lines(tmp_path / "py") if "handover_job refresh" in c and ROW in c] != []


def test_a_worker_never_starts_on_a_row_prepare_has_not_readied(tmp_path: Path) -> None:
    env = _monitor(tmp_path)
    task = _worker_row(env, "20.00")
    (Path(env["HOME"]) / "workrunner" / ROW / "prepared" / "READY").unlink()
    assert _start_worker(env, task).strip() == f"WORKER {ROW} not_prepared"
    assert _lines(tmp_path / "agents") == []


def test_re_preparing_is_bounded(tmp_path: Path) -> None:
    """FALSIFIER: no bound and a matter prepare can never ready is prepared again every five minutes."""
    env = dict(_monitor(tmp_path), FAKE_STAGE="check_failed")
    _ended(env, {"ok": False, "findings": [{"code": "not_prepared", "fixable": False}]})
    for _ in range(3):
        _run(env)
        _prepared(env)
    assert len([c for c in _lines(tmp_path / "py") if "prepare_matter" in c]) == 2
    (page,) = _lines(tmp_path / "pages")
    assert "setup_fault" in page


def test_a_prepare_that_keeps_continuing_past_an_hour_is_a_setup_fault(tmp_path: Path) -> None:
    env = dict(_monitor(tmp_path), FAKE_STAGE="check_failed", FAKE_PREPARE="continue:prepare.3.0")
    _ended(env, {"ok": False, "findings": [{"code": "not_prepared", "fixable": False}]})
    _run(env)
    _prepared(env)
    since = Path(env["HOME"]) / "state" / "monitor" / f"prepare-since-{ROW}"
    since.write_text(f"{int(time.time()) - 3700}\n")
    _run(env)
    (page,) = _lines(tmp_path / "pages")
    assert "setup_fault" in page


def test_a_row_delivered_or_taken_back_while_it_was_prepared_is_closed_and_no_person_is_called(
    tmp_path: Path,
) -> None:
    """FALSIFIER: drop the closed codes from preparing() and a row the firm already has is a setup fault to a person."""
    for code in ("already_delivered", "handover_not_ours"):
        base = tmp_path / code
        env = dict(_monitor(base), FAKE_STAGE="check_failed", FAKE_PREPARE=f"failed:{code}")
        _ended(env, {"ok": False, "findings": [{"code": "not_prepared", "fixable": False}]})
        _run(env)
        _prepared(env)
        _run(env)
        names = _closed(env)
        assert f"closed-monitor-20261215T000000-{ROW}.md" in names
        assert not any(n.startswith("pending-") for n in names) and _lines(base / "pages") == []
        (line,) = [x for x in _lines(Path(env["HOME"]) / "outbox" / f"task-monitor-20261215T000000-{ROW}.md")
                   if x.startswith("MONITOR")]  # fmt: skip
        assert f"closed:{code}" in line


@pytest.mark.parametrize("marker", ["continue:prepare.held", "continue:prepare.unreachable.still_ours"])
def test_a_prepare_that_waited_with_nothing_paid_is_not_one_of_the_two_re_prepares(tmp_path: Path, marker: str) -> None:
    """FALSIFIER: count a wait as a re-prepare and a row whose seat was briefly out of reach, or that a person
    held for a while, is a setup fault after two ticks."""
    env = dict(_monitor(tmp_path), FAKE_STAGE="check_failed", FAKE_PREPARE=marker)
    _ended(env, {"ok": False, "findings": [{"code": "not_prepared", "fixable": False}]})
    for _ in range(5):
        _run(env)
        _prepared(env)
    assert len([c for c in _lines(tmp_path / "py") if "prepare_matter" in c]) == 5
    assert _lines(tmp_path / "pages") == []


def test_a_held_prepare_waits_while_a_person_still_holds_the_row(tmp_path: Path) -> None:
    """FALSIFIER: prepare a person's row again while they hold it and code reads on what they are doing by hand."""
    env = dict(_monitor(tmp_path), FAKE_STAGE="check_failed", FAKE_PREPARE="continue:prepare.held")
    _ended(env, {"ok": False, "findings": [{"code": "not_prepared", "fixable": False}]})
    _run(env)
    _prepared(env)
    (Path(env["HOME"]) / "inbox" / "task-20261215T010000-hand.md").write_text(f"Invented hand work on {ROW}.\n")
    for _ in range(3):
        _run(env)
        _prepared(env)
    assert len([c for c in _lines(tmp_path / "py") if "prepare_matter" in c]) == 1
    assert _lines(tmp_path / "pages") == []


def test_a_hold_that_cannot_be_checked_is_a_hold(tmp_path: Path) -> None:
    """The hold check's module cannot be imported, so Python exits 1: the row stays held, with no re-prepare,
    no worker and no page.
    FALSIFIER: read exit 1 as not held and code prepares a row a person may be working by hand."""
    env = dict(_monitor(tmp_path), FAKE_STAGE="check_failed", FAKE_PREPARE="continue:prepare.held")
    _ended(env, {"ok": False, "findings": [{"code": "not_prepared", "fixable": False}]})
    _run(env)
    _prepared(env)
    env["FAKE_HOLD_BROKEN"] = "1"
    for _ in range(3):
        _run(env)
        _prepared(env)
    assert len([c for c in _lines(tmp_path / "py") if "prepare_matter" in c]) == 1
    assert _lines(tmp_path / "workers") == [] and _lines(tmp_path / "agents") == []
    assert _lines(tmp_path / "pages") == [] and f"task-monitor-20261215T000000-{ROW}.md" in _closed(env)


def test_an_unreadable_seat_keeps_its_row_waiting_and_pages_smd_once_past_an_hour(tmp_path: Path) -> None:
    """FALSIFIER: end the row past the hour and a seat outage hands a person a row nothing is wrong with; page
    every tick past it and SMD is paged every five minutes for one outage."""
    env = dict(_monitor(tmp_path), FAKE_STAGE="check_failed", FAKE_PREPARE="continue:prepare.unreachable.still_ours")
    _ended(env, {"ok": False, "findings": [{"code": "not_prepared", "fixable": False}]})
    _run(env)
    _prepared(env)
    _run(env)
    _prepared(env)
    first = Path(env["HOME"]) / "state" / "monitor" / f"unreached-{ROW}"
    first.write_text(f"{int(time.time()) - 3700}\n")
    for _ in range(2):
        _run(env)
        _prepared(env)
    (page,) = _lines(tmp_path / "pages")
    assert f"monitor {ROW} seat_unreachable" in page
    first.write_text(f"{int(time.time()) - 7300}\n")  # a second hour: still one page
    _run(env)
    _prepared(env)
    assert len(_lines(tmp_path / "pages")) == 1
    names = _closed(env)
    assert f"task-monitor-20261215T000000-{ROW}.md" in names and not any(n.startswith("pending-") for n in names)
    assert len([c for c in _lines(tmp_path / "py") if "prepare_matter" in c]) == 5  # one per tick, none counted


def test_staging_endings_that_are_not_the_workers(tmp_path: Path) -> None:
    """Over the page allowance is a person's (waiting_allowance); any other chronology refusal, and no code at all,
    is our setup's (setup_fault), never a seat out of reach.
    FALSIFIER: hand either back and a worker is sent to fix what it cannot."""
    for stage, ending in (
        ("not_staged:chronology:waiting_allowance", "waiting_allowance"),
        ("not_staged:chronology:chronology_unread", "setup_fault"),
        ("", "setup_fault"),
    ):
        base = tmp_path / (stage.rsplit(":", 1)[-1] or "none")
        env = dict(_monitor(base), FAKE_STAGE=stage)
        if not stage:  # a traceback: the adapter's last line is not a STAGED line
            fake = base / "bin" / "python"
            fake.write_text(fake.read_text().replace('echo "STAGED $3 ${FAKE_STAGE:-staged_for_check}"', "echo boom"))
        _ended(env)
        _run(env)
        assert _lines(base / "workers") == [] and _lines(base / "agents") == []
        (page,) = _lines(base / "pages")
        assert ending in page


def test_a_row_the_seat_ended_is_closed_and_never_sent_back(tmp_path: Path) -> None:
    """FALSIFIER: send it back and a worker works a row the seat has already ended and paged SMD for."""
    agent = f"touch {tmp_path}/home/state/monitor/judged-{ROW}"
    env = dict(_monitor(tmp_path, agent=agent), FAKE_FINISH="finish_refused:named_not_on_matter")
    _ended(env)
    _run(env)
    _run(env)
    assert _lines(tmp_path / "workers") == [] and _lines(tmp_path / "pages") == []
    assert f"closed-monitor-20261215T000000-{ROW}.md" in _closed(env)
    outbox = Path(env["HOME"]) / "outbox" / f"task-monitor-20261215T000000-{ROW}.md"
    assert "ended_by_seat:finish_refused:named_not_on_matter" in outbox.read_text()


def test_a_pid_file_is_trusted_only_for_a_worker_on_that_row(tmp_path: Path) -> None:
    """A pid left behind, now another process's, is no worker; a worker's own pid file goes when it ends.
    FALSIFIER: trust kill -0 alone and a reused pid holds the row for ever."""
    env = _monitor(tmp_path)
    task = _worker_row(env, "20.00")
    pid = Path(env["HOME"]) / "state" / "monitor" / f"worker-{ROW}.pid"
    pid.parent.mkdir(parents=True)
    pid.write_text(f"{os.getpid()}\n")  # alive, and not a worker
    assert _start_worker(env, task).startswith(f"WORKER {ROW} ")
    for _ in range(100):
        if not pid.exists():
            break
        time.sleep(0.05)
    assert not pid.exists()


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
    raw = (f"{row}/inputs/matter/a.pdf", f"{row}/inputs/matter/sub/deep/b.docx", "/home/ops/workrunner/.matter/m/c.pdf")
    for path in raw:
        assert any(_denied(r, path) for r in reads), path
    for path in (f"{row}/prepared/text/a.txt", f"{row}/prepared/index.json", f"{row}/inputs/request/r.eml"):
        assert not any(_denied(r, path) for r in reads), path


def test_neither_agent_can_stage_file_send_or_reach_the_seat(tmp_path: Path) -> None:
    """Code alone stages, files and sends. FALSIFIER: drop a Bash deny and the first auto-mode allow rule lets an
    agent file or send for a task that names the matter; deny every seat call and the monitor cannot re-read the
    thread it must judge."""
    staged = "result.json --seat-app hermes-x --repo r --home h"
    banned = (
        f"runners/jobs/.venv/bin/python -m workrunner_adapters.seat_job {ROW} --finish-from s --seat-app hermes-x",
        f"PY -m workrunner_adapters.handover_from_worker {ROW} {staged}",
        "fly ssh console -a hermes-x -C ls",
        "PY -c \"s('file_version', {'matter_id': '1'})\"",
        "PY -c \"s('handover_deliver', {'record': {}})\"",
    )
    reread = "PY -c \"s=RealSeat('hermes-x'); r=s('handover_row', {}); s('answer_thread', {})\""
    for name in ("worker-settings.json", "monitor-settings.json"):
        deny = json.loads((FINISHER / name).read_text())["permissions"]["deny"]
        bash = [r[len("Bash(") : -1] for r in deny if r.startswith("Bash(")]
        for cmd in banned:
            assert any(fnmatch.fnmatchcase(cmd, b) for b in bash), (name, cmd)
    worker = json.loads((FINISHER / "worker-settings.json").read_text())["permissions"]["deny"]
    reading = f"jq -r '.file' ~/workrunner/{ROW}/result.json"  # result.json's own key
    assert not any(fnmatch.fnmatchcase(reading, r[len("Bash(") : -1]) for r in worker if r.startswith("Bash("))
    monitor = json.loads((FINISHER / "monitor-settings.json").read_text())["permissions"]["deny"]
    assert not any(fnmatch.fnmatchcase(reread, r[len("Bash(") : -1]) for r in monitor if r.startswith("Bash("))
    env = _monitor(tmp_path)
    (Path(env["HOME"]) / "inbox" / f"monitor-20261215T000000-{ROW}.md").write_text("task\n")
    _ran(Path(env["HOME"]))
    _run(env)
    args = _lines(tmp_path / "agents")[-1].split()
    assert args[args.index("--settings") + 1] == str(
        tmp_path / "repo" / "operator" / "ops-machine" / "finisher" / "monitor-settings.json"
    )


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
    again every tick, never held; the same marker three times running, over 30 minutes, is held workrunner_no_progress."""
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
        at += 900
    out = _claim(tmp_path, "end", ROW, "1", "continue", "continue:prepare.300.9", now=at)
    assert out.split() == ["ENDED", ROW, "held", "workrunner_no_progress"]


@pytest.mark.parametrize("wait", ["continue:prepare.held", "continue:prepare.unreachable.still_ours"])
def test_a_prepare_that_waited_with_nothing_paid_is_never_held_for_no_progress(tmp_path: Path, wait: str) -> None:
    """A wait (a person holds the row, the seat could not be read) is offered again however often it repeats,
    and leaves the run of real markers as it was.
    FALSIFIER: count the wait as a marker and a row a person holds for an hour is held workrunner_no_progress."""
    t = 1_000_000
    assert _claim(tmp_path, "start", ROW, "as_asked", "workrunner", now=t).split()[0] == "STARTED"
    for i in range(6):
        out = _claim(tmp_path, "end", ROW, "1", "continue", wait, now=t + 10 + i * 4000)
        assert out.split() == ["ENDED", ROW, "continue", wait]
        assert "(continue)" in _claim(tmp_path, "start", ROW, "as_asked", "workrunner", now=t + 15 + i * 4000)
    rec = json.loads((tmp_path / "finisher" / "claims" / f"{ROW}.json").read_text())
    assert not {"stalls", "progress", "progress_since"} & rec.keys()


def test_an_hour_held_between_two_real_markers_is_not_counted_toward_the_half_hour(tmp_path: Path) -> None:
    """300.9, an hour held, 300.9, 300.9: not held, the wait's hour is off the run's clock; the run still holds
    once it has itself lasted the half hour. Each sitting is offered by a tick and ends seconds later, as a held
    prepare does, so most of the hour is between sittings.
    FALSIFIER: leave progress_since where it was, or move it by the sittings alone, and the hour a person held
    the row reads as no progress."""
    t = 1_000_000
    _claim(tmp_path, "start", ROW, "as_asked", "workrunner", now=t)

    def sitting(mark: str, at: int) -> list[str]:
        if at > t + 10:
            assert "(continue)" in _claim(tmp_path, "start", ROW, "as_asked", "workrunner", now=at - 5)
        return _claim(tmp_path, "end", ROW, "1", "continue", mark, now=at).split()

    assert sitting("continue:prepare.300.9", t + 10)[2] == "continue"
    for at in range(t + 130, t + 3611, 120):  # an hour of held sittings, one every two minutes
        assert sitting("continue:prepare.held", at)[2] == "continue"
    assert sitting("continue:prepare.300.9", t + 3730)[2] == "continue"
    assert sitting("continue:prepare.300.9", t + 3850)[2] == "continue"
    assert sitting("continue:prepare.300.9", t + 3610 + 1900)[2:] == ["held", "workrunner_no_progress"]


def _new_prepared_request(env: dict, cap: str, prepare_spend: str) -> Path:
    home = Path(env["HOME"])
    new = home / "inbox" / f"monitor-20261215T000000-{ROW}.md"
    new.write_text("task\n")
    (home / "workrunner" / ROW / "worker-runs").mkdir(parents=True)
    (home / "workrunner" / ROW / "cap_usd").write_text(f"{cap}\n")
    (home / "workrunner" / ROW / "prepared").mkdir()
    (home / "workrunner" / ROW / "prepared" / "READY").touch()
    (home / "workrunner" / ROW / "worker-runs" / "prepare-1.json").write_text(
        f'{{"total_cost_usd": {prepare_spend}}}\n'
    )
    return new


def test_code_starts_the_first_worker_with_no_agent_run(tmp_path: Path) -> None:
    """A $20 request with $3 of prepare spend: code claims it and starts its worker, and the worker gets all but the
    $2 judging reserve and its read allowance. FALSIFIER: leave the first start to the agent and every request
    pays an agent run before any work, and the agent's share starves the worker."""
    env = dict(_monitor(tmp_path), OPS_WORKER=str(BIN / "ops-monitor-worker"))
    new = _new_prepared_request(env, "20.00", "3.00")
    _run(env)
    pid = Path(env["HOME"]) / "state" / "monitor" / f"worker-{ROW}.pid"
    for _ in range(100):
        if not pid.exists():
            break
        time.sleep(0.05)
    (args,) = _lines(tmp_path / "agents")  # one run, and it is the worker's: no agent
    assert args.startswith("-p You are a worker on one firm request.")
    budget = float(args.split()[args.split().index("--max-budget-usd") + 1])
    allowance = json.loads((Path(env["HOME"]) / "workrunner" / ROW / "read_allowance_usd").read_text())["allowance_usd"]
    assert budget + allowance == 15.0 and budget >= 12.0  # $17 left: $2 held to judge
    assert not new.exists()
    assert [p.name for p in (Path(env["HOME"]) / "inbox").glob(f"task-monitor-*-{ROW}.md")] != []
    assert _lines(tmp_path / "pages") == []


def test_a_new_request_a_person_holds_is_left_to_the_agent(tmp_path: Path) -> None:
    """FALSIFIER: start the first worker on every prepared request and a worker runs on one a person has."""
    inbox = tmp_path / "home" / "inbox"
    claim = f"mv {inbox}/monitor-20261215T000000-{ROW}.md {inbox}/closed-monitor-20261215T000000-{ROW}.md"
    env = _monitor(tmp_path, agent=claim)
    _new_prepared_request(env, "20.00", "0")
    (Path(env["HOME"]) / "work" / "x" / "seat" / ROW).mkdir(parents=True)
    _run(env)
    assert _lines(tmp_path / "workers") == []
    (args,) = _lines(tmp_path / "agents")
    assert "monitor agent" in args


def test_a_worker_that_spends_its_whole_budget_still_leaves_the_agent_its_reserve(tmp_path: Path) -> None:
    """FALSIFIER: give the worker all that is left and its result is never judged: the row ends cap_used."""
    agent = f"touch {tmp_path}/home/state/monitor/judged-{ROW}"
    env = _monitor(tmp_path, agent=agent)
    _ended(env)
    runs = Path(env["HOME"]) / "workrunner" / ROW / "worker-runs"
    (Path(env["HOME"]) / "workrunner" / ROW / "cap_usd").write_text("10.00\n")
    (runs / "worker-1.given").write_text("6.40\n")
    (runs / "worker-1.json").write_text('{"total_cost_usd": 6.40}\n')  # all of it: $10 less $2 to judge, $1.60 to read
    (runs / "read-1.json").write_text('{"total_cost_usd": 1.60}\n')
    _run(env)
    (args,) = _lines(tmp_path / "agents")
    assert "monitor agent" in args and "--max-budget-usd 2.00 " in args
    assert not [p for p in _lines(tmp_path / "pages") if "cap_used" in p]


def test_the_refresh_starts_a_worker_only_on_a_count(tmp_path: Path) -> None:
    """A row answered another way, or back with SMD, is its own ending; any other answer is the seat out of reach.
    FALSIFIER: accept any REFRESHED line and a worker starts on a row the seat refused."""
    for i, (answer, got) in enumerate(
        (
            (f"REFRESHED {ROW} 3", None),
            (f"REFRESHED {ROW} row_already_delivered", "handover_row_already_delivered"),
            (f"REFRESHED {ROW} row_not_the_workspaces", "handover_row_not_the_workspaces"),
            (f"REFRESHED {ROW} row_lookup_error", "seat_unreachable"),
            (f"REFRESHED {ROW} ", "seat_unreachable"),
        )
    ):
        base = tmp_path / str(i)
        env = dict(_monitor(base), FAKE_REFRESH=answer)
        said = _start_worker(env, _worker_row(env, "20.00")).strip()
        if got is None:
            assert said.startswith(f"WORKER {ROW} ") and len(_lines(base / "agents")) == 1
        else:
            assert said == f"WORKER {ROW} {got}" and _lines(base / "agents") == [], answer


def test_a_refresh_the_seat_refuses_closes_the_row(tmp_path: Path) -> None:
    """FALSIFIER: read row_already_delivered as the seat out of reach and the row is tried every tick for ever."""
    for code in ("row_already_delivered", "row_not_the_workspaces"):
        base = tmp_path / code
        env = dict(_monitor(base), OPS_WORKER=str(BIN / "ops-monitor-worker"), FAKE_REFRESH=f"REFRESHED {ROW} {code}")
        _new_prepared_request(env, "20.00", "0")
        _run(env)
        assert _lines(base / "agents") == [] and _lines(base / "pages") == []
        assert [n for n in _closed(env) if n.startswith("closed-monitor-") and n.endswith(f"-{ROW}.md")] != []
        assert not [n for n in _closed(env) if n.startswith(("monitor-", "task-monitor-"))]


def test_a_request_with_no_prepared_matter_is_prepared_again_never_the_agents(tmp_path: Path) -> None:
    """FALSIFIER: leave a row with no READY to the agent and it is called, and paid, on every tick."""
    env = _monitor(tmp_path, agent="true")
    home = Path(env["HOME"])
    (home / "inbox" / f"monitor-20261215T000000-{ROW}.md").write_text("task\n")
    (home / "workrunner" / ROW).mkdir(parents=True)
    (home / "workrunner" / ROW / "cap_usd").write_text("20.00\n")
    for _ in range(4):
        env["FAKE_PREPARE"] = "failed"  # prepare never readies it
        _run(env)
        _prepared(env)
    assert _lines(tmp_path / "agents") == []
    assert len([c for c in _lines(tmp_path / "py") if "prepare_matter" in c]) == 1
    (page,) = _lines(tmp_path / "pages")
    assert "setup_fault" in page


def test_a_worker_start_refused_not_prepared_goes_to_re_prepare(tmp_path: Path) -> None:
    """FALSIFIER: page not_prepared as a setup refusal, or hand it to the agent, and the matter is never read again."""
    env = dict(_monitor(tmp_path), FAKE_WORKER=f"WORKER {ROW} not_prepared")
    _new_prepared_request(env, "20.00", "0")
    for _ in range(3):
        _run(env)
        _prepared(env)
    assert _lines(tmp_path / "agents") == []
    assert len([c for c in _lines(tmp_path / "py") if "prepare_matter" in c]) == 2
    assert [p for p in _lines(tmp_path / "pages") if "setup_fault" in p] != []


def test_a_re_prepare_still_running_next_tick_holds_the_row(tmp_path: Path) -> None:
    """FALSIFIER: compare the pid file's start time with ps's padded one and a running prepare reads as ended with
    no answer, a setup_fault, on the very next tick."""
    env = _monitor(tmp_path)
    fake = tmp_path / "bin" / "python"
    fake.write_text(fake.read_text().replace('echo "${FAKE_PREPARE:-ready}"', "sleep 2; echo ready"))
    home = Path(env["HOME"])
    (home / "inbox" / f"monitor-20261215T000000-{ROW}.md").write_text("task\n")
    (home / "workrunner" / ROW).mkdir(parents=True)
    (home / "workrunner" / ROW / "cap_usd").write_text("20.00\n")
    _run(env)
    _run(env)  # the prepare is still running
    assert _lines(tmp_path / "pages") == [] and _lines(tmp_path / "agents") == []
    assert (home / "state" / "monitor" / f"preparing-{ROW}").exists()
    _prepared(env)


def test_a_worker_leaves_a_read_only_copy_of_its_transcript_it_may_not_touch(tmp_path: Path) -> None:
    """FALSIFIER: keep no copy and the check cannot see which page images the worker looked at; drop a deny and
    the worker can delete the copy, or the transcript it was made from."""
    env = dict(_monitor(tmp_path), FAKE_SESSION="session-1")
    task = _worker_row(env, "20.00")
    source = Path(env["HOME"]) / ".claude" / "projects" / "-home-ops" / "session-1.jsonl"
    source.parent.mkdir(parents=True)
    source.write_text('{"type": "user"}\n')
    assert _start_worker(env, task).startswith(f"WORKER {ROW} ")
    copy = Path(env["HOME"]) / "workrunner" / ROW / "worker-runs" / "transcript-1.jsonl"
    assert copy.read_text() == source.read_text()
    assert copy.stat().st_mode & 0o222 == 0
    assert _start_worker(env, task).startswith(f"WORKER {ROW} ")  # no session found: no copy, and no failure
    deny = json.loads((FINISHER / "worker-settings.json").read_text())["permissions"]["deny"]
    for tool in ("Edit", "Write"):
        assert f"{tool}(~/workrunner/*/worker-runs/**)" in deny and f"{tool}(~/.claude/projects/**)" in deny
    bash = [r[len("Bash(") : -1] for r in deny if r.startswith("Bash(")]
    for cmd in (f"rm -f ~/workrunner/{ROW}/worker-runs/transcript-1.jsonl", "rm ~/.claude/projects/-home-ops/s.jsonl"):
        assert any(fnmatch.fnmatchcase(cmd, b) for b in bash), cmd


def test_a_finish_held_by_a_running_stage_waits_and_keeps_its_judgment(tmp_path: Path) -> None:
    """FALSIFIER: let finish_stage_running fall through and it uses a try and throws the judgment away."""
    agent = f"touch {tmp_path}/home/state/monitor/judged-{ROW}"
    env = dict(_monitor(tmp_path, agent=agent), FAKE_FINISH="finish_stage_running")
    task = _ended(env)
    for _ in range(5):
        _run(env)
    st = Path(env["HOME"]) / "state" / "monitor"
    assert task.exists() and (st / f"judged-{ROW}").exists() and not (st / f"tries-{ROW}").exists()
    assert len(_lines(tmp_path / "agents")) == 1 and _lines(tmp_path / "pages") == []
    assert len([c for c in _lines(tmp_path / "jobs") if "seat_job" in c]) == 4


def test_a_clean_checks_notes_reach_the_agent_example_only_first(tmp_path: Path) -> None:
    """FALSIFIER: leave the notes in check.json and the agent judges a result carrying another client's name
    without being shown it."""
    notes = [
        {"kind": "name", "text": "Pat Example"},
        {"kind": "number", "text": "$12,345", "only_in_example": True},
    ]
    env = _monitor(tmp_path, agent="true")
    task = _ended(env, {"ok": True, "findings": [], "notes": notes})
    _run(env)
    _run(env)
    text = task.read_text()
    assert text.count("Check notes") == 1
    body = text.split("Check notes", 1)[1]
    assert body.index("$12,345") < body.index("Pat Example") and "- only_in_example: " in body
    assert len(_lines(tmp_path / "agents")) == 1
