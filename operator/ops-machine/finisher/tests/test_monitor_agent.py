"""The workspace's standing monitor agent: bin/ops-start starts it and its workers as code-started sessions (no
hand-work marker, so on the firm's key; auto mode; a registered session id), bin/ops-monitor keeps it running
while hand work waits and stops a worker at the row's cap, and its brief keeps the handback to the checked finish,
once, only when supervised. Every id, path and value here is invented."""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

BIN = Path(__file__).resolve().parents[2] / "bin"
FINISHER = Path(__file__).resolve().parents[1]
ROW = "01HMMMMMMMMMMMMMMMMMMMMMMM"


def _exe(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text)
    path.chmod(0o755)


def _home(tmp: Path) -> tuple[Path, Path, dict[str, str]]:
    home, fake = tmp / "home", tmp / "fake"
    for d in ("inbox", "outbox", "dev/engagements/.git", "dev/ss-console"):
        (home / d).mkdir(parents=True, exist_ok=True)
    _exe(home / ".venvs" / "tools" / "bin" / "python", "#!/bin/sh\nexit 0\n")
    _exe(fake / "gh", "#!/bin/sh\nexit 0\n")
    _exe(fake / "claude", f'#!/bin/bash\necho "marker=${{OPS_HAND_WORK:-unset}} args=$*" >> {tmp}/claude.log\n')
    env = {"PATH": f"{fake}:{os.environ['PATH']}", "HOME": str(home), "OPS_CLAUDE_SHIM": str(fake / "claude")}
    return home, fake, env


def _start(env: dict[str, str], *args: str, code: str) -> subprocess.CompletedProcess:
    return subprocess.run(  # noqa: S603 - the script under test
        ["bash", str(BIN / "ops-start"), *args],
        env={**env, "OPS_START_CODE": code},
        capture_output=True,
        text=True,
        timeout=30,
    )


def _sessions(home: Path) -> list[dict[str, str]]:
    out = []
    for f in sorted((home / "state" / "code-sessions").glob("*")):
        out.append(dict(line.split("=", 1) for line in f.read_text().splitlines()) | {"id": f.name})
    return out


def test_a_worker_starts_once_on_the_firm_key_with_its_brief(tmp_path: Path) -> None:
    """FALSIFIER: put OPS_HAND_WORK=1 back on the worker's claude line and the marker shows up here."""
    home, _fake, env = _home(tmp_path)
    task = home / "inbox" / f"pending-20261215T010101-{ROW}.md"
    task.write_text(f"- Hand-over row: {ROW}\n")
    assert _start(env, str(task), code="worker").returncode == 0
    (launch,) = (tmp_path / "claude.log").read_text().splitlines()
    assert launch.startswith("marker=unset ")
    assert "--permission-mode auto" in launch and "--remote-control" not in launch
    assert "finisher/hand-work-brief.md" in launch
    (sess,) = _sessions(home)
    assert sess["role"] == "worker" and sess["row"] == ROW and f"--session-id {sess['id']}" in launch
    assert sess["out"].startswith(str(home / "outbox" / "task-"))
    # The task is taken: a second worker on the same file starts nothing.
    assert _start(env, str(task), code="worker").returncode != 0
    assert len((tmp_path / "claude.log").read_text().splitlines()) == 1


def test_the_monitor_never_takes_a_task_itself(tmp_path: Path) -> None:
    home, _fake, env = _home(tmp_path)
    (home / "inbox" / f"pending-20261215T010101-{ROW}.md").write_text("x\n")
    assert _start(env, code="monitor").returncode == 0
    (launch,) = (tmp_path / "claude.log").read_text().splitlines()
    assert launch.startswith("marker=unset ") and "--name ops-?-monitor " in launch
    assert "finisher/monitor-brief.md" in launch
    assert (home / "inbox" / f"pending-20261215T010101-{ROW}.md").exists()
    assert [s["role"] for s in _sessions(home)] == ["monitor"]


def _monitor_env(
    tmp: Path, *, enabled: bool = True, up: bool = False, cost: str = "3.10", alive: bool = True
) -> tuple[Path, dict[str, str]]:
    home, fake, env = _home(tmp)
    (tmp / "marker").write_text("invented-firm\n")
    (home / ".ops-secrets").write_text("export OPS_SEAT_APP=hermes-invented\n")
    entry = {"seat_app": "hermes-invented", "monitor": {"enabled": enabled}}
    (tmp / "workspaces.json").write_text(json.dumps({"workspaces": {"invented-firm": entry}}))
    _exe(fake / "tmux", f'#!/bin/sh\necho "$*" >> {tmp}/tmux.log\ncase "$1" in has-session) exit 1 ;; esac\nexit 0\n')
    _exe(fake / "up", f"#!/bin/sh\n{'exit 0' if up else 'exit 1'}\n")
    _exe(fake / "alive", f"#!/bin/sh\n{'exit 0' if alive else 'exit 1'}\n")
    _exe(fake / "stop", f'#!/bin/sh\necho "$1" >> {tmp}/stopped.log\n')
    _exe(fake / "cost", f'#!/bin/sh\necho "COST {cost} messages=4"\n')
    _exe(fake / "page", f'#!/bin/sh\necho "$1" >> {tmp}/pages.log\n')
    return home, {
        **env,
        "SMD_OPS_WORKSPACE_MARKER": str(tmp / "marker"),
        "OPS_WORKSPACES_JSON": str(tmp / "workspaces.json"),
        "OPS_MONITOR_CAP_USD": "20.0",
        "OPS_MONITOR_AGENT_CAP_USD": "15.0",
        "OPS_MONITOR_TMUX": str(fake / "tmux"),
        "OPS_MONITOR_MONITOR_UP": str(fake / "up"),
        "OPS_MONITOR_ALIVE": str(fake / "alive"),
        "OPS_MONITOR_STOP": str(fake / "stop"),
        "OPS_MONITOR_COST": str(fake / "cost"),
        "OPS_MONITOR_PAGE": str(fake / "page"),
        "OPS_MONITOR_START": "/invented/ops-start",
    }


def _monitor(env: dict[str, str]) -> str:
    return subprocess.run([str(BIN / "ops-monitor")], env=env, capture_output=True, text=True, timeout=30).stdout  # noqa: S603 - the script under test, by its fixed path


def _worker(home: Path, sid: str, role: str = "worker") -> Path:
    out = home / "outbox" / "task-20261215T020202-77.md"
    d = home / "state" / "code-sessions"
    d.mkdir(parents=True, exist_ok=True)
    (d / sid).write_text(f"role={role}\nrow={ROW}\nname=ops-invented-firm-{ROW}\nstarted=1\nout={out}\n")
    return out


def test_the_monitor_starts_only_while_work_waits_and_only_when_switched_on(tmp_path: Path) -> None:
    home, env = _monitor_env(tmp_path / "a")
    _monitor(env)
    assert not (tmp_path / "a" / "tmux.log").exists()  # nothing waits: nothing started
    (home / "inbox" / f"pending-20261215T010101-{ROW}-person.md").write_text("x\n")
    (home / "inbox" / f"pending-20261215T010101-{ROW}.md").write_text("x\n")
    _monitor(env)
    assert not (
        tmp_path / "a" / "tmux.log"
    ).exists()  # a person's task (left for one, or handed over) is not the agent's
    (home / "inbox" / f"monitor-20261215T010101-{ROW}.md").write_text("x\n")
    _monitor(env)
    started = (tmp_path / "a" / "tmux.log").read_text()
    assert (
        "new-session -d -s main -n monitor exec env TERM=xterm-256color OPS_START_CODE=monitor /invented/ops-start"
        in started
    )
    assert "OPS_HAND_WORK" not in started
    home_b, env_b = _monitor_env(tmp_path / "b", enabled=False)
    (home_b / "inbox" / f"monitor-20261215T010101-{ROW}.md").write_text("x\n")
    assert _monitor(env_b).strip() == "OFF"
    assert not (tmp_path / "b" / "tmux.log").exists()


def test_a_monitor_that_keeps_dying_is_paged_not_restarted_forever(tmp_path: Path) -> None:
    home, env = _monitor_env(tmp_path)
    (home / "inbox" / f"monitor-20261215T010101-{ROW}.md").write_text("x\n")
    for _ in range(6):
        _monitor(env)
    assert (tmp_path / "tmux.log").read_text().count("OPS_START_CODE=monitor") == 4
    assert "stopped 4 times in an hour" in (tmp_path / "pages.log").read_text()


def test_the_cap_stops_a_worker_and_pages(tmp_path: Path) -> None:
    """FALSIFIER: drop step 1 from ops-monitor and the worker runs on past the row's cap."""
    home, env = _monitor_env(tmp_path, up=True, cost="20.00")
    out = _worker(home, "0f0f0f0f-1111-4222-8333-444455556666")
    _monitor(env)
    assert (tmp_path / "stopped.log").read_text().split() == ["0f0f0f0f-1111-4222-8333-444455556666"]
    assert "OUTCOME: COULD NOT cost_limit" in out.read_text()
    assert "stopped: cost_limit" in (tmp_path / "pages.log").read_text()
    _monitor(env)  # stopped once: never again
    assert len((tmp_path / "stopped.log").read_text().split()) == 1


def test_a_worker_under_the_cap_runs_on(tmp_path: Path) -> None:
    home, env = _monitor_env(tmp_path, up=True, cost="19.99")
    out = _worker(home, "0f0f0f0f-1111-4222-8333-444455556667")
    _monitor(env)
    assert not (tmp_path / "stopped.log").exists() and not out.exists()


def test_a_job_request_worker_is_held_to_its_kinds_cap_not_the_general_one(tmp_path: Path) -> None:
    """The row's own cap_usd (handover_worker.prepare) governs: past the general cap, under its own, it runs on."""
    home, env = _monitor_env(tmp_path, up=True, cost="25.00")
    out = _worker(home, "0f0f0f0f-1111-4222-8333-44445555666a")
    (home / "workrunner" / ROW).mkdir(parents=True)
    (home / "workrunner" / ROW / "cap_usd").write_text("60.00\n")
    _monitor(env)
    assert not (tmp_path / "stopped.log").exists() and not out.exists()
    _exe(tmp_path / "fake" / "cost", '#!/bin/sh\necho "COST 60.00 messages=9"\n')
    _monitor(env)
    assert "OUTCOME: COULD NOT cost_limit" in out.read_text() and "USD 60.00" in out.read_text()


def test_a_spend_that_cannot_be_read_stops_the_worker(tmp_path: Path) -> None:
    home, env = _monitor_env(tmp_path, up=True)
    _exe(tmp_path / "fake" / "cost", "#!/bin/sh\necho 'COST_UNKNOWN model_not_priced'\n")
    out = _worker(home, "0f0f0f0f-1111-4222-8333-444455556668")
    _monitor(env)
    assert "OUTCOME: COULD NOT cost_unread" in out.read_text()


def test_session_cost_prices_each_message_once_from_its_own_records(tmp_path: Path) -> None:
    sid = "0f0f0f0f-1111-4222-8333-444455556669"
    proj = tmp_path / "projects" / "-home-ops-dev-ss-console"
    (proj / sid / "subagents").mkdir(parents=True)
    usage = {
        "input_tokens": 1_000_000,
        "output_tokens": 0,
        "cache_read_input_tokens": 0,
        "cache_creation_input_tokens": 0,
    }
    line = {"type": "assistant", "message": {"id": "msg_1", "model": "claude-sonnet-4-6", "usage": usage}}
    # The same message on two lines (two content blocks) is one message; a sub-agent's is counted too.
    (proj / f"{sid}.jsonl").write_text(json.dumps(line) + "\n" + json.dumps(line) + "\n")
    sub = {**line, "message": {**line["message"], "id": "msg_2"}}
    (proj / sid / "subagents" / "a.jsonl").write_text(json.dumps(sub) + "\n")
    env = {**os.environ, "PYTHONPATH": str(FINISHER.parents[1] / "runners" / "jobs")}
    run = [sys.executable, str(FINISHER / "session_cost.py"), "--session", sid]
    got = subprocess.run([*run, "--config-dir", str(tmp_path)], env=env, capture_output=True, text=True, check=True)  # noqa: S603 - the script under test, by its fixed path
    pricing = json.loads((FINISHER.parents[1] / "adapter" / "cost_telemetry" / "anthropic_pricing.json").read_text())
    per_m = pricing["models"]["claude-sonnet-4-6"]["input_per_million_cents"] / 100
    assert got.stdout.split() == ["COST", f"{2 * per_m:.4f}", "messages=2"]


@pytest.mark.parametrize("ended", ["READY TO FILE ~/work/x/handover-1/result.json", ""])
def test_a_worker_that_ended_while_the_agent_was_down_starts_it_until_the_row_has_its_outcome(
    tmp_path: Path, ended: str
) -> None:
    """The agent down (a Machine restart, a crash, its own cap) when a worker ends, once with READY TO FILE and
    once with no outcome (worker_gone): the agent is started, and once it writes the row's outcome line
    (~/outbox/monitor-<row>.md) it is not started again. FALSIFIER: count only a LIVE worker as work and the
    READY TO FILE is never filed, the worker_gone never reaches anyone."""
    home, env = _monitor_env(tmp_path, alive=False)
    out = _worker(home, "0f0f0f0f-1111-4222-8333-44445555666b")
    if ended:
        out.write_text(f"OUTCOME: {ended}\n")
    (home / "inbox" / "task-20261201T010101-12.md").write_text("an old taken task, no outcome\n")
    _monitor(env)
    assert "OPS_START_CODE=monitor" in (tmp_path / "tmux.log").read_text()
    if ended:
        assert out.read_text() == f"OUTCOME: {ended}\n" and not (tmp_path / "pages.log").exists()
    else:
        assert out.read_text().count("OUTCOME: COULD NOT worker_gone") == 1
        assert "worker_gone" in (tmp_path / "pages.log").read_text()
    _monitor(env)
    assert out.read_text().count("OUTCOME:") == 1  # marked once, paged once
    (home / "outbox" / f"monitor-{ROW}.md").write_text(f"MONITOR {ROW} filed\n")
    (tmp_path / "tmux.log").unlink()
    _monitor(env)
    assert not (tmp_path / "tmux.log").exists()  # the row has its outcome: nothing restarts the agent


def test_a_worker_that_wrote_its_outcome_is_left_as_it_ended(tmp_path: Path) -> None:
    home, env = _monitor_env(tmp_path, alive=False)
    out = _worker(home, "0f0f0f0f-1111-4222-8333-44445555666c")
    out.write_text("OUTCOME: READY TO FILE ~/work/x/result.json\n")
    _monitor(env)
    assert out.read_text() == "OUTCOME: READY TO FILE ~/work/x/result.json\n"


def test_a_live_worker_holds_work_so_the_agent_is_kept_up(tmp_path: Path) -> None:
    home, env = _monitor_env(tmp_path)
    _worker(home, "0f0f0f0f-1111-4222-8333-44445555666d")
    _monitor(env)
    assert "OPS_START_CODE=monitor" in (tmp_path / "tmux.log").read_text()


def test_a_worker_past_its_rows_stop_time_is_stopped(tmp_path: Path) -> None:
    """FALSIFIER: drop the stop_by check and a worker runs on a row the seat has already ended could-not."""
    home, env = _monitor_env(tmp_path, up=True)
    out = _worker(home, "0f0f0f0f-1111-4222-8333-44445555666e")
    (home / "workrunner" / ROW).mkdir(parents=True)
    (home / "workrunner" / ROW / "stop_by").write_text("2000\n")
    _monitor({**env, "OPS_MONITOR_NOW": "1999"})
    assert not out.exists()
    _monitor({**env, "OPS_MONITOR_NOW": "2000"})
    assert "OUTCOME: COULD NOT deadline" in out.read_text()
    assert "stopped: deadline" in (tmp_path / "pages.log").read_text()


def test_the_monitor_agent_is_held_to_its_own_cap_and_left_down_that_day(tmp_path: Path) -> None:
    """FALSIFIER: price role=worker alone (the old step 1) and the standing session spends without a cap."""
    home, env = _monitor_env(tmp_path, cost="15.00")
    _worker(home, "0f0f0f0f-1111-4222-8333-44445555666f", role="monitor")
    (home / "inbox" / f"monitor-20261215T010101-{ROW}.md").write_text("x\n")
    _monitor({**env, "OPS_MONITOR_NOW": "86400"})
    assert (tmp_path / "stopped.log").read_text().split() == ["0f0f0f0f-1111-4222-8333-44445555666f"]
    assert "the monitor agent stopped: cost_limit (its cap USD 15.0)" in (tmp_path / "pages.log").read_text()
    _monitor({**env, "OPS_MONITOR_NOW": "86500"})  # work waits, the agent is down: not started again today
    assert not (tmp_path / "tmux.log").exists()
    _monitor({**env, "OPS_MONITOR_NOW": str(2 * 86400 + 1)})  # the next day it may start again
    assert "OPS_START_CODE=monitor" in (tmp_path / "tmux.log").read_text()


def test_a_person_attaching_never_takes_the_monitors_tasks(tmp_path: Path) -> None:
    """FALSIFIER: name the monitor's tasks pending-*.md and ops-attach opens each as hand work on the plans."""
    home, fake, env = _home(tmp_path)
    _exe(fake / "tmux", f'#!/bin/sh\necho "$*" >> {tmp_path}/tmux.log\nexit 0\n')
    _exe(fake / "infocmp", "#!/bin/sh\nexit 0\n")
    (home / "inbox" / f"monitor-20261215T010101-{ROW}.md").write_text("x\n")
    (home / "inbox" / "pending-20261215T010102-77.md").write_text("a laptop handoff\n")
    subprocess.run(["bash", str(BIN / "ops-attach")], env=env, capture_output=True, text=True, timeout=30)  # noqa: S603 - the script under test
    opened = (tmp_path / "tmux.log").read_text()
    assert "pending-20261215T010102-77.md" in opened and "monitor-" not in opened


def test_a_worker_opened_on_a_monitor_task_is_named_for_its_row(tmp_path: Path) -> None:
    home, _fake, env = _home(tmp_path)
    task = home / "inbox" / f"monitor-20261215T010101-{ROW}.md"
    task.write_text(f"- Hand-over row: {ROW}\n")
    assert _start(env, str(task), code="worker").returncode == 0
    (launch,) = (tmp_path / "claude.log").read_text().splitlines()
    assert f"--name ops-?-{ROW} " in launch
    assert [s["row"] for s in _sessions(home)] == [ROW]


def test_a_worker_whose_staging_left_out_a_follow_up_is_sent_back_once(tmp_path: Path) -> None:
    """handover_worker stage refused ``not_staged:follow_up`` and left the marker: the live worker, under its
    cap and stop time, is typed one line in its own window and the marker goes; past its cap it is stopped
    instead, never sent back. FALSIFIER: drop send_back from step 1 and the worker idles at READY TO FILE while
    the follow-up waits, and the row is never staged."""
    home, env = _monitor_env(tmp_path, up=True, cost="3.10")
    _worker(home, "0f0f0f0f-1111-4222-8333-44445555666c")
    rowhome = home / "workrunner" / ROW
    rowhome.mkdir(parents=True)
    (rowhome / "follow-ups.send").write_text("<CAfu2@mail.firm.example>\n")
    _monitor(env)
    typed = (tmp_path / "tmux.log").read_text()
    assert f"send-keys -t main:w-{ROW} -l [from the monitor]" in typed and "1 follow-up(s)" in typed
    assert str(rowhome / "follow-ups.md") in typed
    assert not (rowhome / "follow-ups.send").exists()
    (tmp_path / "tmux.log").unlink()
    _monitor(env)  # once: nothing typed again
    assert "send-keys" not in (tmp_path / "tmux.log").read_text() if (tmp_path / "tmux.log").exists() else True
    # Past the row's cap with the marker back: stopped, not sent back.
    (rowhome / "follow-ups.send").write_text("<CAfu3@mail.firm.example>\n")
    _exe(tmp_path / "fake" / "cost", '#!/bin/sh\necho "COST 20.00 messages=9"\n')
    _monitor(env)
    assert (tmp_path / "stopped.log").exists()
    assert "[from the monitor]" not in ((tmp_path / "tmux.log").read_text() if (tmp_path / "tmux.log").exists() else "")


def test_a_worker_whose_staging_the_format_check_blocked_is_sent_back_once(tmp_path: Path) -> None:
    """FALSIFIER: drop check.send from send_back and the blocked worker idles while the row waits."""
    home, env = _monitor_env(tmp_path, up=True, cost="3.10")
    _worker(home, "0f0f0f0f-1111-4222-8333-44445555666d")
    rowhome = home / "workrunner" / ROW
    rowhome.mkdir(parents=True)
    (rowhome / "check.send").write_text("check\n")
    _monitor(env)
    typed = (tmp_path / "tmux.log").read_text()
    assert f"send-keys -t main:w-{ROW} -l [from the monitor]" in typed and "check-findings.json" in typed
    assert not (rowhome / "check.send").exists()
