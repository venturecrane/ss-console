"""Each readiness replay bounded, and the sweep's report kept whole after every one (readiness_sweep.py).

A sweep run by hand on a firm's workspace was killed by the operator's own outer limit two hours in, with no
report and nothing on the screen (2026-12-13): every finished replay was lost. So:

* ``bounded``: one replay runs in a child process of its own session, given ``timeout_s``. A child still
  running at its limit is killed with everything it started (its process group), and the replay ends
  ``replay_timeout:<step>``: the step its runner job had reached (its scratch runner state's cursor), or
  ``before_runner`` when it never got that far (a seat read, the lay-out). The sweep goes on with the next.
* ``write_report``: the report is written whole after every replay and every kind (to a temporary name, then
  moved over the old one), so a kill at any point leaves every result finished before it.
* ``say``: each replay's start line and each kind's line go to the screen at once (flushed), so a hang
  shows where it is.
"""

from __future__ import annotations

import contextlib
import json
import multiprocessing
import os
import signal
import sqlite3
import sys
import traceback
from collections.abc import Callable
from pathlib import Path
from typing import Any

#: How long one replay may run when ``--timeout-s`` is not given: the slowest stub replay measured is far
#: inside it, and a replay past it is cut and named, never left to hang the sweep.
DEFAULT_TIMEOUT_S = 900.0
#: How long the whole sweep may run when ``--total-wall-s`` is not given: replays not begun by then are
#: recorded ``not_run:sweep_wall`` and the report is written as it stands.
DEFAULT_TOTAL_WALL_S = 4 * 3600.0
#: The child's own grace past its limit before it is killed: its runner stops itself at the limit first.
GRACE_S = 30.0


def say(line: str) -> None:
    print(line, flush=True)


def write_report(path: Path, report: dict[str, Any]) -> None:
    """The report replaced whole or not at all: a kill mid-write leaves the last whole one."""
    tmp = path.with_name(f".{path.name}.tmp")
    tmp.write_text(json.dumps(report, indent=1, sort_keys=True), encoding="utf-8")
    os.replace(tmp, path)


def _child(fn: Callable[..., dict[str, Any]], args: tuple[Any, ...], result: Path) -> None:
    os.setsid()  # its own process group: a kill at its limit reaches everything it started
    for sig in (signal.SIGTERM, signal.SIGINT, signal.SIGHUP):
        signal.signal(sig, signal.SIG_DFL)  # the sweep's cleanup is the parent's, never a child's
    try:
        got = fn(*args)
    except BaseException as exc:  # noqa: BLE001 - the child's own crash is its result, never lost
        frames = traceback.extract_tb(exc.__traceback__)
        where = f"{Path(frames[-1].filename).name}:{frames[-1].lineno} {frames[-1].name}" if frames else "unknown"
        got = {"outcome": "crashed", "exception": type(exc).__name__, "first_frame": where}
    tmp = result.with_name(f".{result.name}.tmp")
    tmp.write_text(json.dumps(got, default=str), encoding="utf-8")
    os.replace(tmp, result)


def step_reached(scratch: Path) -> str:
    """The step a cut replay's runner job had reached: the newest scratch runner state's cursor."""
    best: tuple[float, str] | None = None
    for db in scratch.rglob("state.db") if scratch.is_dir() else []:
        with contextlib.suppress(sqlite3.Error):
            conn = sqlite3.connect(f"file:{db}?mode=ro", uri=True)
            try:
                row = conn.execute("SELECT cursor_step FROM jobs ORDER BY updated_at DESC LIMIT 1").fetchone()
            finally:
                conn.close()
            if row and row[0] and (best is None or db.stat().st_mtime > best[0]):
                best = (db.stat().st_mtime, str(row[0]))
    return best[1] if best else "before_runner"


#: The process groups of the replay children running now: killed when the sweep itself is stopped.
LIVE: set[int] = set()


def kill_group(pid: int) -> None:
    """A replay child's own process group (it called setsid), never the sweep's."""
    with contextlib.suppress(ProcessLookupError, PermissionError):
        if pid > 1 and pid != os.getpgrp():
            os.killpg(pid, signal.SIGKILL)


def kill_live() -> None:
    for pid in list(LIVE):
        kill_group(pid)
        LIVE.discard(pid)


def install_cleanup() -> None:
    """The sweep stopped from outside (a signal, or its own exit) takes its replay children with it: each runs in
    its own session, so nothing else would reach them (review of #4608)."""
    import atexit

    atexit.register(kill_live)

    def on_signal(signum: int, _frame: Any) -> None:
        kill_live()
        signal.signal(signum, signal.SIG_DFL)
        os.kill(os.getpid(), signum)

    for sig in (signal.SIGTERM, signal.SIGINT, signal.SIGHUP):
        signal.signal(sig, on_signal)


def bounded(
    fn: Callable[..., dict[str, Any]], args: tuple[Any, ...], scratch: Path, timeout_s: float
) -> dict[str, Any]:
    """``fn(*args)`` in a child bounded by ``timeout_s`` (plus a grace): its result, or ``replay_timeout``."""
    scratch.mkdir(parents=True, exist_ok=True)
    result = scratch / "replay-result.json"
    ctx = multiprocessing.get_context("fork" if sys.platform != "win32" else "spawn")
    proc = ctx.Process(target=_child, args=(fn, args, result), daemon=False)
    proc.start()
    if proc.pid is not None:
        LIVE.add(proc.pid)
    try:
        proc.join(timeout_s + GRACE_S)
        alive = proc.is_alive()
        if alive and proc.pid is not None:
            kill_group(proc.pid)
    finally:
        if proc.pid is not None:
            LIVE.discard(proc.pid)
    if alive:
        proc.join(10)
        if proc.is_alive():  # killed before its own setsid ran: the child alone, then
            proc.kill()
            proc.join(10)
        return {"outcome": "stopped", "code": f"replay_timeout:{step_reached(scratch)}", "timeout_s": timeout_s}
    if result.is_file():
        return dict(json.loads(result.read_text(encoding="utf-8")))
    return {"outcome": "crashed", "exception": "ReplayChildExited", "first_frame": f"exit {proc.exitcode}"}


__all__ = [
    "DEFAULT_TIMEOUT_S",
    "DEFAULT_TOTAL_WALL_S",
    "LIVE",
    "bounded",
    "install_cleanup",
    "kill_live",
    "say",
    "step_reached",
    "write_report",
]
