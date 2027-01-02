"""A scheduled run whose kind the workspace's settings name a routine for (``eight.ready_made[].routine``): the
Document Deliverables System takes it, and the task is over for the claim. Every other kind runs as before. The kinds
and names here are invented: the script knows none of them."""

from __future__ import annotations

import importlib.util
import json
import os
import re
import shutil
import subprocess
from pathlib import Path

import pytest

_spec = importlib.util.spec_from_file_location(
    "handover_claim_helpers", Path(__file__).with_name("test_handed_claim.py")
)
assert _spec and _spec.loader
_helpers = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(_helpers)
BIN, ROW, _claim, _exe = _helpers.BIN, _helpers.ROW, _helpers._claim, _helpers._exe
_run, _tasks = _helpers._run, _helpers._tasks

KIND, ENTRY = "invented_rounds", "rounds"
MINE = {"ready_made": [{"name": "other", "describe": "a request's own"}, {"name": ENTRY, "routine": KIND}]}
OLD_WAY = f"-m document_deliverables.coordinator.seat_task {ROW}"


def _settings(tmp: Path, text: str) -> None:
    at = tmp / "repo" / "operator" / "ops-machine" / "workspaces.json"
    at.parent.mkdir(parents=True, exist_ok=True)
    at.write_text(text)


def _firms(**by_seat: object) -> str:
    return json.dumps(
        {"_comment": "words", "workspaces": {s: {"seat_app": f"hermes-{s}", "eight": e} for s, e in by_seat.items()}}
    )


def test_a_routine_is_taken_for_the_roles_and_its_task_says_the_seat_queued_it_and_replies(tmp_path: Path) -> None:
    """FALSIFIER: start it by its own program here, and no role watches it; keep a request's words in its task, and
    whoever reads it looks for an email that is not here. One somebody did ask for comes this way too: a task that says
    nobody did is untrue of it."""
    _settings(tmp_path, _firms(x=MINE))
    home = tmp_path / "home" / "workrunner" / ROW
    home.mkdir(parents=True)
    (home / "matter").write_text("M-7")
    driver, ended = _run(tmp_path, KIND, "to_monitor", OPS_WORKRUNNER_AGENT="false")  # no canary holds it
    assert driver.startswith(f"-m document_deliverables.coordinator.take {ROW} ") and driver.rstrip().endswith(
        f"--routine {ENTRY}"
    )
    assert ended == f"end {ROW} 1 done to_monitor"
    (task,) = _tasks(tmp_path)
    assert re.fullmatch(rf"monitor-[0-9]{{8}}T[0-9]{{6}}-{ROW}\.md", task.name)
    text = task.read_text()
    assert "The seat replies if anyone is owed a reply: there is none to send from here" in text
    assert ENTRY in text and ROW in text and "nobody asked" not in text and "next scheduled run" not in text
    assert not re.search(r"M-7|firm person|Matter|cost limit|answered in its thread", text)
    _run(tmp_path, KIND, "to_monitor")
    assert _tasks(tmp_path) == [task]  # one task, however often it is taken


@pytest.mark.parametrize(
    "settings",
    [
        _firms(x={"ready_made": [{"name": ENTRY, "routine": "another_kind"}]}),
        _firms(x={"ready_made": [{"name": KIND}]}),
        _firms(x={}, y=MINE),  # another firm's routine is not this one's
        "{ not json",
        None,
    ],
)
def test_a_kind_with_no_routine_here_runs_as_before(tmp_path: Path, settings: str | None) -> None:
    if settings is not None:
        _settings(tmp_path, settings)
    driver, ended = _run(tmp_path, KIND, "delivered")
    assert driver.startswith(OLD_WAY) and "--routine" not in driver
    assert ended == f"end {ROW} 1 done delivered" and _tasks(tmp_path) == []


def test_a_request_is_still_taken_with_no_routine(tmp_path: Path) -> None:
    _settings(tmp_path, _firms(x=MINE))
    driver, _ = _run(tmp_path, "as_asked", "to_monitor")
    assert driver.startswith(f"-m document_deliverables.coordinator.take {ROW} ") and "--routine" not in driver
    assert "Handed request row" in _tasks(tmp_path)[0].read_text()


def test_a_checkout_whose_take_knows_no_routine_ends_in_a_retry_then_with_smd(tmp_path: Path) -> None:
    """The checkout could not be moved and its take refuses the flag (argparse, exit 2, no ending printed): the real
    claim offers it once more, then holds it, which the tick mails once. Never a slot lost with nobody told."""
    _settings(tmp_path, _firms(x=MINE))
    home, fake = tmp_path / "home", tmp_path / "bin"
    _run(tmp_path, KIND, "to_monitor")  # lays out the invented checkout
    shutil.rmtree(home / "inbox")
    shutil.rmtree(home / "workrunner")
    (home / "finisher" / "claims" / f"{ROW}.json").unlink()
    python = tmp_path / "repo" / "operator" / "runners" / "tasks" / ".venv" / "bin" / "python"
    _exe(python, '#!/bin/sh\ncase "$*" in *--check-kind*) exit 0 ;; -c*) echo 3600; exit 0 ;; esac\nexit 2\n')
    shutil.copy(BIN / "ops-coordinator-take", fake / "ops-coordinator-take")
    env = {
        **{"PATH": f"{fake}:{os.environ['PATH']}", "HOME": str(home), "OPS_WORKRUNNER_AGENT": "true"},
        **{"OPS_REPO": str(tmp_path / "repo"), "OPS_FINISHER_BIN": str(fake), "OPS_FINISHER_LAUNCH": "true"},
        **{"OPS_FINISHER_FREE_MB": "99999", "OPS_FINISHER_BOOT_ID": "boot-a", "OPS_FINISHER_NOW": "5000100"},
    }
    for attempt, state in (("1", "retry"), ("2", "held")):
        assert _claim(home, "start", ROW, KIND, "workrunner", now=5_000_000).split()[0] == "STARTED"
        subprocess.run([str(BIN / "ops-coordinator-run"), ROW, attempt], env=env, check=True, timeout=25)  # noqa: S603 - the script under test
        kept = json.loads((home / "finisher" / "claims" / f"{ROW}.json").read_text())
        assert (kept["state"], kept["reason"]) == (state, "crash_rc2")
    assert f"HELD {ROW}" in _claim(home, "report", now=5_000_200) and _tasks(tmp_path) == []
