"""The work runner's claim on a workspace: the wall stops an attempt before the claim can start another,
and a hold where a filing may be on the matter is never mailed as SMD's to finish by hand (2026-12-06)."""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import time
from pathlib import Path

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
        f"#!/bin/sh\nsleep 60 &\necho $! > {tmp_path}/child\nwait\n",
    )
    _exe(fake / "ops-finisher-claim", f'#!/bin/sh\necho "$@" >> {tmp_path}/claim.log\n')
    env = {
        "PATH": os.environ["PATH"],
        "HOME": str(home),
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


def test_a_work_runner_hold_with_a_filing_on_the_matter_is_mailed_do_not_finish_by_hand(tmp_path: Path) -> None:
    """Fix 4. A read-back that never matched (and the other codes where a filing is or may be on the
    matter) is mailed with the warning a partial filing gets, never as SMD's to finish by hand."""
    tick = tmp_path / "bin" / "ops-finisher-tick"
    tick.parent.mkdir()
    shutil.copy(BIN / "ops-finisher-tick", tick)
    _exe(tmp_path / "bin" / "ops-triage", f'#!/bin/sh\ncp "$3" {tmp_path}/mail.txt\n')
    report = f"HELD {JOB} discovery_response 1 workrunner_help_readback_mismatch"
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
        "OPS_REPO": str(tmp_path / "repo"),
        "OPS_FINISHER_SLEEP": "0",
    }
    subprocess.run([str(tick)], env=env, check=True, timeout=60)  # noqa: S603 - the script under test
    mail = (tmp_path / "mail.txt").read_text()
    assert "Do not finish by hand" in mail and "SMD's to finish by hand" not in mail
