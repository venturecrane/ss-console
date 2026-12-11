"""The work runner's claim on a workspace: the wall stops an attempt before the claim can start another,
and a hold where a filing may be on the matter is never mailed as SMD's to finish by hand (2026-12-06)."""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import time
from pathlib import Path

import pytest

BIN = Path(__file__).resolve().parents[2] / "bin"
JOB = "01HWWWWWWWWWWWWWWWWWWWWWWW"


def _exe(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text)
    path.chmod(0o755)


def test_an_attempt_is_stopped_at_the_wall_with_everything_it_started(tmp_path: Path) -> None:
    """Fix 5. The driver (here one that never ends, with a child) is stopped at the wall, its whole process
    group with it, and the claim ends held ``workrunner_wall_clock`` before its grace could start attempt 2."""
    home, repo, fake = tmp_path / "home", tmp_path / "repo", tmp_path / "bin"
    (home).mkdir()
    (home / ".ops-secrets").write_text("ANTHROPIC_API_KEY=k\nFLY_API_TOKEN=t\nOPS_SEAT_APP=hermes-x\n")
    _exe(
        repo / "operator" / "runners" / "jobs" / ".venv" / "bin" / "python",
        f'#!/bin/sh\ncase "$*" in *--check-kind*) exit 0 ;; esac\nsleep 60 &\necho $! > {tmp_path}/child\nwait\n',
    )
    _exe(fake / "ops-finisher-claim", f'#!/bin/sh\necho "$@" >> {tmp_path}/claim.log\n')
    _exe(
        fake / "git",
        '#!/bin/sh\ncase "$*" in *symbolic-ref*) echo main ;; *--git-dir*) echo "$HOME" ;; *) echo abc1234 ;; esac\n',
    )  # a checkout the run brings to main
    _exe(repo / "operator" / "workrunner_adapters" / "lane_python.py", "")
    (repo / "operator" / "workrunner_adapters" / "worker_cli.py").write_text("no_subscription\n")
    env = {
        "PATH": f"{fake}:{os.environ['PATH']}",
        "HOME": str(home),
        "OPS_WORKRUNNER_AGENT": "true",
        "OPS_REPO": str(repo),
        "OPS_FINISHER_BIN": str(fake),
        "OPS_WORKRUNNER_WALL_SECONDS": "1",
        "OPS_WORKRUNNER_KILL_AFTER_SECONDS": "1",
    }
    began = time.monotonic()
    subprocess.run([str(BIN / "ops-workrunner-run"), JOB, "1"], env=env, check=True, timeout=25)  # noqa: S603 - the script under test and a fixed job id
    assert time.monotonic() - began < 20
    assert (tmp_path / "claim.log").read_text().split() == ["end", JOB, "1", "held", "workrunner_wall_clock"]
    child = int((tmp_path / "child").read_text())
    try:
        os.kill(child, 0)
        alive = True
    except ProcessLookupError:
        alive = False
    assert not alive  # the driver's own children were stopped with it


def test_a_driver_stopped_at_its_memory_ceiling_ends_held_by_that_name_never_a_crash(tmp_path: Path) -> None:
    """2026-12-09: a driver the kernel killed at 11 GB left no ending and was held ``crash_rc137``. A driver
    stopped at its own ceiling (workrunner_adapters/memory_ceiling.py) prints its ending and then is killed:
    the claim ends held ``workrunner_memory_ceiling``."""
    home, repo, fake = tmp_path / "home", tmp_path / "repo", tmp_path / "bin"
    home.mkdir()
    (home / ".ops-secrets").write_text("FLY_API_TOKEN=t\nOPS_SEAT_APP=hermes-x\n")
    _exe(
        repo / "operator" / "runners" / "jobs" / ".venv" / "bin" / "python",
        '#!/bin/sh\ncase "$*" in *--check-kind*) exit 0 ;; esac\n'
        f'echo "WORKRUNNER_END {JOB} memory_ceiling not_read=0 second=0"\nkill -KILL $$\n',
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
    subprocess.run([str(BIN / "ops-workrunner-run"), JOB, "1"], env=env, check=True, timeout=25)  # noqa: S603 - the script under test and a fixed job id
    assert (tmp_path / "claim.log").read_text().split() == ["end", JOB, "1", "held", "workrunner_memory_ceiling"]


@pytest.mark.parametrize("reason", ["workrunner_help_readback_mismatch", "workrunner_memory_ceiling"])
def test_a_work_runner_hold_with_a_filing_on_the_matter_is_mailed_do_not_finish_by_hand(
    tmp_path: Path, reason: str
) -> None:
    """Fix 4. A read-back that never matched (and the other codes where a filing is or may be on the
    matter, a run stopped at its memory ceiling among them, 2026-12-09) is mailed with the warning a partial
    filing gets, never as SMD's to finish by hand."""
    tick = tmp_path / "bin" / "ops-finisher-tick"
    tick.parent.mkdir()
    shutil.copy(BIN / "ops-finisher-tick", tick)
    shutil.copy(BIN / "ops-lock-run", tick.parent / "ops-lock-run")  # the tick runs itself under it
    _exe(tmp_path / "bin" / "ops-triage", f'#!/bin/sh\ncp "$3" {tmp_path}/mail.txt\n')
    report = f"HELD {JOB} discovery_response 1 {reason}"
    _exe(
        tmp_path / "path" / "fly",
        "#!/bin/sh\n"
        'if [ "$1" = machine ]; then echo \'[{"state":"started","id":"m1","created_at":"2026-12-06"}]\'; exit 0; fi\n'
        f'case "$*" in *"claim report"*) echo "{report}" ;; esac\n',
    )
    home = tmp_path / "home"
    _exe(home / "bin" / "ss-env", "#!/bin/sh\nexit 0\n")
    spaces = {
        "workspaces": {
            "acme": {
                "app": "ops-acme",
                "seat_app": "hermes-acme",
                "workrunner": {"enabled_kinds": ["discovery_response"]},
            }
        }
    }
    (tmp_path / "ws.json").write_text(json.dumps(spaces))
    env = {
        "PATH": f"{tmp_path / 'path'}:{os.environ['PATH']}",
        "HOME": str(home),
        "OPS_WORKSPACES_JSON": str(tmp_path / "ws.json"),
        "OPS_WORKRUNNER_AGENT": "true",
        "OPS_REPO": str(tmp_path / "repo"),
        "OPS_FINISHER_SLEEP": "0",
    }
    subprocess.run([str(tick)], env=env, check=True, timeout=60)  # noqa: S603 - the script under test
    mail = (tmp_path / "mail.txt").read_text()
    assert "Do not finish by hand" in mail and "SMD's to finish by hand" not in mail


def test_a_work_runner_claim_that_died_without_an_ending_is_held_and_reported_once(tmp_path: Path) -> None:
    """A run killed between the seat job's stop and its delivery leaves a claim "running" that nothing
    offers again: past its wall and grace, report ends it held ``workrunner_claim_stale``, once."""
    claims = tmp_path / "finisher" / "claims"
    claims.mkdir(parents=True)
    started = 1_000_000
    record = {"job": JOB, "kind": "discovery_response", "mode": "workrunner", "attempt": 1, "started_at": started,
              "state": "running", "reason": None, "ended_at": None, "reported": False}  # fmt: skip
    (claims / f"{JOB}.json").write_text(json.dumps(record))
    claim = str(BIN / "ops-finisher-claim")

    def run(*args: str, now: int) -> str:
        env = {"PATH": os.environ["PATH"], "HOME": str(tmp_path), "OPS_FINISHER_NOW": str(now)}
        argv = [claim, *args]
        return subprocess.run(argv, env=env, capture_output=True, text=True, check=True).stdout  # noqa: S603 - the script under test

    assert run("report", now=started + 60) == ""  # still inside its wall: left running
    late = started + 25200 + 2190 + 1
    assert run("report", now=late).split() == ["HELD", JOB, "discovery_response", "1", "workrunner_claim_stale"]
    run("ack", JOB, now=late)
    assert run("report", now=late + 600) == ""  # mailed once
