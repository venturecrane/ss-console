"""The workspace's claim on a workspace: the wall stops an attempt before the claim can start another,
and a hold where a filing may be on the matter is never mailed as SMD's to finish by hand (2026-12-06)."""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import time
from pathlib import Path

import pytest

BIN = Path(__file__).resolve().parents[1] / "bin"
TASK = "01HWWWWWWWWWWWWWWWWWWWWWWW"


def _exe(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text)
    path.chmod(0o755)


def test_an_attempt_is_stopped_at_the_wall_with_everything_it_started(tmp_path: Path) -> None:
    """Fix 5. The driver (here one that never ends, with a child) is stopped at the wall, its whole process
    group with it, and the claim ends held ``wall_clock`` before its grace could start attempt 2."""
    home, repo, fake = tmp_path / "home", tmp_path / "repo", tmp_path / "bin"
    (home).mkdir()
    (home / ".ops-secrets").write_text("ANTHROPIC_API_KEY=k\nFLY_API_TOKEN=t\nOPS_SEAT_APP=hermes-x\n")
    _exe(
        repo / "operator" / "runners" / "tasks" / ".venv" / "bin" / "python",
        f'#!/bin/sh\ncase "$*" in *--check-kind*) exit 0 ;; esac\nsleep 60 &\necho $! > {tmp_path}/child\nwait\n',
    )
    _exe(fake / "ops-coordinator-take", f'#!/bin/sh\necho "$@" >> {tmp_path}/claim.log\n')
    _exe(
        fake / "git",
        '#!/bin/sh\ncase "$*" in *symbolic-ref*) echo main ;; *--git-dir*) echo "$HOME" ;; *) echo abc1234 ;; esac\n',
    )  # a checkout the run brings to main
    _exe(repo / "operator" / "document_deliverables" / "support" / "tasks_python.py", "")
    (repo / "operator" / "ops-machine").mkdir(parents=True, exist_ok=True)
    shutil.copy2(BIN.parent / "run", repo / "operator" / "ops-machine")  # every checkout holds its launcher
    (repo / "operator" / "document_deliverables" / "worker").mkdir(exist_ok=True)
    (repo / "operator" / "document_deliverables" / "worker" / "worker_cli.py").write_text("no_subscription\n")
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
    subprocess.run([str(BIN / "ops-coordinator-run"), TASK, "1"], env=env, check=True, timeout=25)  # noqa: S603 - the script under test and a fixed task id
    assert time.monotonic() - began < 20
    assert (tmp_path / "claim.log").read_text().split() == ["end", TASK, "1", "held", "wall_clock"]
    child = int((tmp_path / "child").read_text())
    try:
        os.kill(child, 0)
        alive = True
    except ProcessLookupError:
        alive = False
    assert not alive  # the driver's own children were stopped with it


def test_a_driver_stopped_at_its_memory_ceiling_ends_held_by_that_name_never_a_crash(tmp_path: Path) -> None:
    """2026-12-09: a driver the kernel killed at 11 GB left no ending and was held ``crash_rc137``. A driver
    stopped at its own ceiling (document_deliverables/support/memory_ceiling.py) prints its ending and then is killed:
    the claim ends held ``memory_ceiling``."""
    home, repo, fake = tmp_path / "home", tmp_path / "repo", tmp_path / "bin"
    home.mkdir()
    (home / ".ops-secrets").write_text("FLY_API_TOKEN=t\nOPS_SEAT_APP=hermes-x\n")
    _exe(
        repo / "operator" / "runners" / "tasks" / ".venv" / "bin" / "python",
        '#!/bin/sh\ncase "$*" in *--check-kind*) exit 0 ;; esac\n'
        f'echo "WORKRUNNER_END {TASK} memory_ceiling not_read=0 second=0"\nkill -KILL $$\n',
    )
    _exe(fake / "ops-coordinator-take", f'#!/bin/sh\necho "$@" >> {tmp_path}/claim.log\n')
    _exe(
        fake / "git",
        '#!/bin/sh\ncase "$*" in *symbolic-ref*) echo main ;; *--git-dir*) echo "$HOME" ;; *) echo abc1234 ;; esac\n',
    )
    _exe(repo / "operator" / "document_deliverables" / "support" / "tasks_python.py", "")
    (repo / "operator" / "ops-machine").mkdir(parents=True, exist_ok=True)
    shutil.copy2(BIN.parent / "run", repo / "operator" / "ops-machine")  # every checkout holds its launcher
    (repo / "operator" / "document_deliverables" / "worker").mkdir(exist_ok=True)
    (repo / "operator" / "document_deliverables" / "worker" / "worker_cli.py").write_text("no_subscription\n")
    env = {
        "PATH": f"{fake}:{os.environ['PATH']}",
        "HOME": str(home),
        "OPS_WORKRUNNER_AGENT": "true",
        "OPS_REPO": str(repo),
        "OPS_FINISHER_BIN": str(fake),
    }
    subprocess.run([str(BIN / "ops-coordinator-run"), TASK, "1"], env=env, check=True, timeout=25)  # noqa: S603 - the script under test and a fixed task id
    assert (tmp_path / "claim.log").read_text().split() == ["end", TASK, "1", "held", "memory_ceiling"]


#: Every code whose filing may be on the matter. ``workrunner_`` before one is how a workspace still on the image before
#: #5138 reports it (FALSIFIER: take the strip out of the tick, and its mail has SMD finish by hand).
MAY_BE_FILED = ["help_readback_mismatch", "help_effect_unknown", "stop_refused", "deliver_no_draft", "wall_clock",
                "memory_ceiling", "claim_stale", "no_progress", "kind_removed_filed"]  # fmt: skip


@pytest.mark.parametrize("reason", [f"{before}{code}" for code in MAY_BE_FILED for before in ("", "workrunner_")])
def test_a_work_runner_hold_with_a_filing_on_the_matter_is_mailed_do_not_finish_by_hand(
    tmp_path: Path, reason: str
) -> None:
    """Fix 4. A read-back that never matched (and the other codes where a filing is or may be on the
    matter, a run stopped at its memory ceiling among them, 2026-12-09) is mailed with the warning a partial
    filing gets, never as SMD's to finish by hand."""
    tick = tmp_path / "bin" / "ops-coordinator-tick"
    tick.parent.mkdir()
    shutil.copy(BIN / "ops-coordinator-tick", tick)
    shutil.copy(BIN / "ops-lock-run", tick.parent / "ops-lock-run")  # the tick runs itself under it
    shutil.copy(BIN / "ops-bounded", tick.parent / "ops-bounded")  # and every call it waits on under this
    _exe(tmp_path / "bin" / "ops-triage", f'#!/bin/sh\ncp "$3" {tmp_path}/mail.txt\n')
    claim = {"job": TASK, "kind": "discovery_response", "mode": "workrunner", "attempt": 1, "started_at": 1, "state": "held",
             "reason": reason, "ended_at": 2, "reported": False}  # fmt: skip
    claims = tmp_path / "workspace" / "finisher" / "claims"
    claims.mkdir(parents=True)
    (claims / f"{TASK}.json").write_text(json.dumps(claim))
    there = {"PATH": os.environ["PATH"], "HOME": str(tmp_path / "workspace")}
    report = subprocess.run([str(BIN / "ops-coordinator-take"), "report"], env=there, capture_output=True, text=True, check=True).stdout.strip()  # noqa: S603 - the script under test  # fmt: skip
    assert report == f"HELD {TASK} discovery_response 1 {reason}"
    _exe(
        tmp_path / "path" / "fly",
        "#!/bin/sh\n"
        'if [ "$1" = machine ]; then echo \'[{"state":"started","id":"m1","created_at":"2026-12-06"}]\'; exit 0; fi\n'
        f'case "$*" in *"take report"*) echo "{report}" ;; esac\n',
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
    assert "do not finish by hand" in mail.lower() and "SMD's to finish by hand" not in mail
    assert f"Why it held: {reason.removeprefix('workrunner_')}\n" in mail  # as the runbook lists it


def test_a_work_runner_claim_that_died_without_an_ending_is_held_and_reported_once(tmp_path: Path) -> None:
    """A run killed between the seat task's stop and its delivery leaves a claim "running" that nothing
    offers again: past its wall and grace, report ends it held ``claim_stale``, once."""
    claims = tmp_path / "finisher" / "claims"
    claims.mkdir(parents=True)
    started = 1_000_000
    record = {"job": TASK, "kind": "discovery_response", "mode": "workrunner", "attempt": 1, "started_at": started,
              "state": "running", "reason": None, "ended_at": None, "reported": False}  # fmt: skip
    (claims / f"{TASK}.json").write_text(json.dumps(record))
    claim = str(BIN / "ops-coordinator-take")

    def run(*args: str, now: int) -> str:
        env = {"PATH": os.environ["PATH"], "HOME": str(tmp_path), "OPS_FINISHER_NOW": str(now)}
        argv = [claim, *args]
        return subprocess.run(argv, env=env, capture_output=True, text=True, check=True).stdout  # noqa: S603 - the script under test

    assert run("report", now=started + 60) == ""  # still inside its wall: left running
    late = started + 25200 + 2190 + 1
    assert run("report", now=late).split() == ["HELD", TASK, "discovery_response", "1", "claim_stale"]
    run("ack", TASK, now=late)
    assert run("report", now=late + 600) == ""  # mailed once


def _claim_env(tmp_path: Path, now: int) -> dict[str, str]:
    return {
        "PATH": os.environ["PATH"],
        "HOME": str(tmp_path),
        "OPS_FINISHER_NOW": str(now),
        "OPS_FINISHER_FREE_MB": "99999",
        "OPS_FINISHER_LAUNCH": f"{tmp_path}/launch",
        "OPS_WORKRUNNER_HOME": str(tmp_path / "workrunner"),
    }


def _running_claim(tmp_path: Path, attempt: int = 1, kind: str = "discovery_response") -> None:
    claims = tmp_path / "finisher" / "claims"
    claims.mkdir(parents=True, exist_ok=True)
    (claims / f"{TASK}.attempt{attempt}").write_text("1000000\n")
    record = {"job": TASK, "kind": kind, "mode": "workrunner", "attempt": attempt, "started_at": 1_000_000,
              "state": "running", "reason": None, "ended_at": None, "reported": False}  # fmt: skip
    (claims / f"{TASK}.json").write_text(json.dumps(record))
    _exe(tmp_path / "launch", f'#!/bin/sh\necho "$@" >> {tmp_path}/launched\n')


def _claim_run(tmp_path: Path, *args: str, now: int = 1_000_100) -> str:
    argv = [str(BIN / "ops-coordinator-take"), *args]
    return subprocess.run(argv, env=_claim_env(tmp_path, now), capture_output=True, text=True, check=True).stdout  # noqa: S603 - the script under test


@pytest.mark.parametrize("reason", ["crash_rc137", "crash_rc139", "memory_ceiling"])
@pytest.mark.parametrize("kind", ["discovery_response", "medical_chronology"])
def test_a_run_the_machine_killed_before_any_filing_runs_again_as_the_same_task_unmailed(
    tmp_path: Path, reason: str, kind: str
) -> None:
    """2026-12-12: two of six real workspace tasks died on 12-09 (one killed for memory, rc 137) and were held
    and mailed at their first attempt, though nothing was filed; SMD finished both by hand. A machine kill with
    nothing filed and an attempt left ends ``retry``: never listed by report, and the next start runs attempt 2
    of the same task (its runner state carries it on). crash_rc139 and a chronology are variations the fix was
    not built from."""
    _running_claim(tmp_path, kind=kind)
    assert _claim_run(tmp_path, "end", TASK, "1", "held", reason).split() == ["ENDED", TASK, "retry", reason]
    assert _claim_run(tmp_path, "report") == ""  # nothing mailed
    assert _claim_run(tmp_path, "start", TASK, kind, "workrunner").split()[:4] == ["STARTED", TASK, "attempt", "2"]
    assert (tmp_path / "launched").read_text().split() == [TASK, "2", "workrunner"]


def test_a_machine_kill_after_a_filing_began_or_on_the_last_attempt_is_held_and_mailed(tmp_path: Path) -> None:
    """The rerun never risks a second filing (filed.json is written before the first) and never a third run."""
    _running_claim(tmp_path)
    (tmp_path / "workrunner" / TASK).mkdir(parents=True)
    (tmp_path / "workrunner" / TASK / "filed.json").write_text("{}")
    assert _claim_run(tmp_path, "end", TASK, "1", "held", "crash_rc137").split()[2] == "held"
    assert _claim_run(tmp_path, "report").split() == ["HELD", TASK, "discovery_response", "1", "crash_rc137"]

    other = tmp_path / "second"
    _running_claim(other, attempt=2)
    assert _claim_run(other, "end", TASK, "2", "held", "memory_ceiling").split()[2] == "held"


@pytest.mark.parametrize("reason", ["wall_clock", "help_readback_mismatch", "no_seat_token"])
def test_a_hold_that_is_not_a_machine_kill_is_held_as_before(tmp_path: Path, reason: str) -> None:
    _running_claim(tmp_path)
    assert _claim_run(tmp_path, "end", TASK, "1", "held", reason).split()[2] == "held"


UNREACHED = "seat_unreachable:plan_seat_unreachable_no_negotiation_plan_from_the"


@pytest.mark.parametrize(
    ("driver", "reason"),
    [("kill -KILL $$", "crash_rc137"), (f'echo "WORKRUNNER_END {TASK} {UNREACHED}"', UNREACHED)],
)
def test_the_run_script_and_the_real_claim_carry_a_killed_driver_into_attempt_two(
    tmp_path: Path, driver: str, reason: str
) -> None:
    """The whole path at $0: ops-coordinator-run with the real ops-coordinator-take, a driver killed with no
    ending (rc 137, as on 12-09), or one whose seat stayed out of reach through its restart wait (12-14), then
    the next tick's start: attempt 2 of the same task is launched."""
    home, repo, fake = tmp_path / "home", tmp_path / "repo", tmp_path / "bin"
    home.mkdir()
    (home / ".ops-secrets").write_text("FLY_API_TOKEN=t\nOPS_SEAT_APP=hermes-x\n")
    _exe(
        repo / "operator" / "runners" / "tasks" / ".venv" / "bin" / "python",
        f'#!/bin/sh\ncase "$*" in *--check-kind*) exit 0 ;; esac\n{driver}\n',
    )
    fake.mkdir(exist_ok=True)
    shutil.copy(BIN / "ops-coordinator-take", fake / "ops-coordinator-take")
    _exe(
        fake / "git",
        '#!/bin/sh\ncase "$*" in *symbolic-ref*) echo main ;; *--git-dir*) echo "$HOME" ;; *) echo abc1234 ;; esac\n',
    )
    _exe(repo / "operator" / "document_deliverables" / "support" / "tasks_python.py", "")
    (repo / "operator" / "ops-machine").mkdir(parents=True, exist_ok=True)
    shutil.copy2(BIN.parent / "run", repo / "operator" / "ops-machine")  # every checkout holds its launcher
    (repo / "operator" / "document_deliverables" / "worker").mkdir(exist_ok=True)
    (repo / "operator" / "document_deliverables" / "worker" / "worker_cli.py").write_text("no_subscription\n")
    _running_claim(home)
    env = {
        **_claim_env(home, 1_000_100),
        "PATH": f"{fake}:{os.environ['PATH']}",
        "OPS_WORKRUNNER_AGENT": "true",
        "OPS_REPO": str(repo),
        "OPS_FINISHER_BIN": str(fake),
    }
    subprocess.run([str(BIN / "ops-coordinator-run"), TASK, "1"], env=env, check=True, timeout=25)  # noqa: S603 - the script under test and a fixed task id
    record = json.loads((home / "finisher" / "claims" / f"{TASK}.json").read_text())
    assert (record["state"], record["reason"]) == ("retry", reason)
    assert _claim_run(home, "start", TASK, "discovery_response", "workrunner").split()[:4] == [
        "STARTED",
        TASK,
        "attempt",
        "2",
    ]


@pytest.mark.parametrize("kind", ["negotiation_offers", "discovery_response"])
def test_a_run_whose_seat_stayed_out_of_reach_runs_again_as_attempt_two_unmailed(tmp_path: Path, kind: str) -> None:
    """2026-12-14: a slot claimed as a release restarted the seat could not read its plan or end its row and was
    held for a person, nothing filed. A seat out of reach (``seat_unreachable:``) is RERUN's like a machine
    kill: attempt 2 of the same task, not mailed. A drafting kind is the variation."""
    _running_claim(tmp_path, kind=kind)
    assert _claim_run(tmp_path, "end", TASK, "1", "held", UNREACHED).split() == ["ENDED", TASK, "retry", UNREACHED]
    assert _claim_run(tmp_path, "report") == ""
    assert _claim_run(tmp_path, "start", TASK, kind, "workrunner").split()[:4] == ["STARTED", TASK, "attempt", "2"]


def test_a_seat_out_of_reach_after_a_filing_or_on_the_last_attempt_is_held_and_mailed(tmp_path: Path) -> None:
    _running_claim(tmp_path)
    (tmp_path / "workrunner" / TASK).mkdir(parents=True)
    (tmp_path / "workrunner" / TASK / "filed.json").write_text("{}")
    assert _claim_run(tmp_path, "end", TASK, "1", "held", UNREACHED).split()[2] == "held"
    assert _claim_run(tmp_path, "report").split() == ["HELD", TASK, "discovery_response", "1", UNREACHED]
    other = tmp_path / "second"
    _running_claim(other, attempt=2)
    assert _claim_run(other, "end", TASK, "2", "held", UNREACHED).split()[2] == "held"


@pytest.mark.parametrize("reason", ["could_not_end:plan_refused_no_envelope", "end_refused"])
def test_a_seat_that_answered_no_is_held_as_before(tmp_path: Path, reason: str) -> None:
    _running_claim(tmp_path)
    assert _claim_run(tmp_path, "end", TASK, "1", "held", reason).split()[2] == "held"
