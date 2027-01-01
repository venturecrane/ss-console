"""A work run cut short goes on from what it had written, never from an empty folder (2026-12-11).

Until then a run that met its account's usage limit, ran out of time or budget, or was killed with the runner,
was started again from nothing: its out folder was emptied (core/work.py ``_folder``; the worker's account
loop, document_deliverables/support/worker_cli.py), and the next run paid again for every turn the first had already
made. Now what it had written is kept beside the task's work folders, keyed by the run's step, call key and
request (``key_of``: the same brief and the same inputs; a retry's own idem key differs, spend.py
``_try_hash``), and the next run of that request starts with it in
its out folder and a note that says so (``NOTE``). A run that comes back as its key's answer, any other way,
leaves nothing to resume.

A run asked again after a second agent's note is a new request (its brief changed) and starts clean: what
the first run wrote was what the note sent back.
"""

from __future__ import annotations

import hashlib
import json
import shutil
from typing import Any
from pathlib import Path

from document_deliverables.runs.core.runtime import Runtime, StepRun
from document_deliverables.runs.ports.worker import RESUME_NOTE

#: A run's endings after which what it wrote is kept to go on from: it stopped, it did not finish.
RESUMABLE = ("usage_limit", "timeout", "budget", "no_time_left")
NOTE = RESUME_NOTE


def key_of(idem_key: str, request: dict[str, Any]) -> str:
    """What a run goes on from is keyed by: its task, generation, step and call key (the idem key's first four
    parts) and its request, never the try (a run asked again after a usage limit has its own idem key)."""
    canonical = json.dumps(request, sort_keys=True, separators=(",", ":"), default=str)
    return ":".join(idem_key.split(":")[:4]) + ":" + hashlib.sha256(canonical.encode()).hexdigest()


def _held(rt: Runtime, run: StepRun, idem_key: str) -> Path:
    tag = hashlib.sha256(idem_key.encode()).hexdigest()[:16]
    return rt.state_dir / "work" / str(run.task_id) / f"resume-{tag}"


def _has_files(folder: Path) -> bool:
    return folder.is_dir() and any(p.is_file() and not p.is_symlink() for p in folder.rglob("*"))


def keep(rt: Runtime, run: StepRun, idem_key: str, out: Path) -> None:
    """What ``out`` holds, kept for the next run of this key (replacing anything kept before); nothing when
    it holds nothing."""
    if not _has_files(out):
        return
    held = _held(rt, run, idem_key)
    shutil.rmtree(held, ignore_errors=True)
    shutil.copytree(out, held, symlinks=False)


def settle(rt: Runtime, run: StepRun, idem_key: str, out: Path, error_code: str | None) -> None:
    """After a run came back: kept to go on from when it stopped short, else nothing is left to resume."""
    if error_code in RESUMABLE:
        keep(rt, run, idem_key, out)
    else:
        shutil.rmtree(_held(rt, run, idem_key), ignore_errors=True)


def take(rt: Runtime, run: StepRun, idem_key: str, out: Path) -> bool:
    """Put what an earlier run of this key had written into the new run's empty ``out``; whether it did."""
    held = _held(rt, run, idem_key)
    if not _has_files(held):
        return False
    shutil.copytree(held, out, symlinks=False, dirs_exist_ok=True)
    return True


def briefed(brief: str, resumed: bool) -> str:
    """The brief the program is given: the task's own, with ``NOTE`` after it when it goes on from a run."""
    return f"{brief.rstrip()}\n\n{NOTE}\n" if resumed else brief
