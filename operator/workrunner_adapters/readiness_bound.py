"""Each readiness replay bounded, and the sweep's report kept whole after every one (readiness_sweep.py).

A sweep run by hand on a firm's workspace was killed by the operator's own outer limit two hours in, with no
report and nothing on the screen (2026-12-13): every finished replay was lost. So:

* ``bounded``: one replay runs in a child process of its own session, given ``timeout_s``. A child still
  running at its limit is killed with everything it started (its process group), and the replay ends
  ``replay_timeout:<step>``: the step its runner job had reached (its scratch runner state's cursor), or
  ``before_runner:<op>`` when it never got that far: the seat call it was in (a read, the lay-out's pull), from
  the replay's own timing log. The sweep goes on with the next.
* ``Timed``: every seat call a replay makes, its op, seconds and code, written to ``<scratch>/seat-ops.log`` as
  it ends (and its start as it begins), so where a replay's time goes is measured, never guessed: the report
  carries each replay's calls by op (``seat_ops``). Ops and codes only.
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
import re
import sys
import time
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
    """The step a cut replay's runner job had reached: the newest scratch runner state's cursor; with none, the
    seat call it was in (``before_runner:<op>``), or ``before_runner``."""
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
    if best is not None:
        return best[1]
    op = in_flight(scratch)
    return f"before_runner:{op}" if op else "before_runner"


#: A replay's timing log, under its scratch: ``start <op>`` as a call begins, ``end <op> <seconds> <code>`` as it ends.
SEAT_OPS = "seat-ops.log"
OP = re.compile(r"^[a-z][a-z0-9_]{0,60}$")
CODE = re.compile(r"^[a-z0-9_:.-]{1,60}$")


class Timed:
    """The seat underneath a replay, each call timed into ``<out>/seat-ops.log`` (``SEAT_OPS``): its start before
    it runs, its seconds and code after. Every other attribute is the seat's own."""

    def __init__(self, inner: Any, out: Path) -> None:
        self.inner, self.out = inner, out

    def __getattr__(self, name: str) -> Any:
        return getattr(self.inner, name)

    def _line(self, text: str) -> None:
        self.out.mkdir(parents=True, exist_ok=True)
        with (self.out / SEAT_OPS).open("a", encoding="utf-8") as log:
            log.write(text + "\n")
            log.flush()

    def __call__(self, op: str, args: dict[str, Any]) -> dict[str, Any]:
        name = op if OP.match(op) else "unnamed"
        self._line(f"start {name} {time.time():.0f}")  # dated: a call still open when cut says how long it ran
        began = time.monotonic()
        try:
            got = self.inner(op, args)
        except BaseException as exc:
            self._line(f"end {name} {time.monotonic() - began:.1f} raised_{type(exc).__name__}")
            raise
        error = str(got.get("error") or "")
        code = "ok" if got.get("ok") else (error if CODE.match(error) else "error")
        self._line(f"end {name} {time.monotonic() - began:.1f} {code}")
        return got


def _ops_lines(scratch: Path) -> list[str]:
    logs = sorted(scratch.rglob(SEAT_OPS), key=lambda p: p.stat().st_mtime) if scratch.is_dir() else []
    return [line for log in logs for line in log.read_text(encoding="utf-8", errors="replace").splitlines()]


def in_flight(scratch: Path) -> str:
    """The seat call a replay was in when it was cut: the newest ``start`` with no ``end`` after it; "" when none."""
    open_ops: list[str] = []
    for line in _ops_lines(scratch):
        parts = line.split()
        if len(parts) >= 2 and parts[0] == "start":
            open_ops.append(parts[1])
        elif len(parts) >= 2 and parts[0] == "end" and parts[1] in open_ops:
            del open_ops[len(open_ops) - 1 - open_ops[::-1].index(parts[1])]  # the newest open call of that op
    return open_ops[-1] if open_ops else ""


def seat_ops(scratch: Path) -> dict[str, dict[str, float]]:
    """A replay's seat calls by op: how many, their seconds in all, the slowest one, and any still open."""
    out: dict[str, dict[str, float]] = {}
    for line in _ops_lines(scratch):
        parts = line.split()
        if len(parts) >= 3 and parts[0] == "end":
            with contextlib.suppress(ValueError):
                mine = out.setdefault(parts[1], {"calls": 0, "seconds": 0.0, "slowest": 0.0})
                mine["calls"] += 1
                mine["seconds"] = round(mine["seconds"] + float(parts[2]), 1)
                mine["slowest"] = max(mine["slowest"], float(parts[2]))
    op = in_flight(scratch)
    if op:
        mine = out.setdefault(op, {"calls": 0, "seconds": 0.0, "slowest": 0.0})
        mine["open"] = 1
        since = _opened_at(scratch, op)
        if since is not None:  # how long the open call had run when it was read: slow or stalled is read from this
            mine["open_s"] = round(max(0.0, time.time() - since), 1)
    return out


def _opened_at(scratch: Path, op: str) -> float | None:
    """When the newest ``start`` of ``op`` was logged (its epoch seconds), when the line carries one."""
    for line in reversed(_ops_lines(scratch)):
        parts = line.split()
        if len(parts) >= 3 and parts[0] == "start" and parts[1] == op:
            with contextlib.suppress(ValueError):
                return float(parts[2])
            return None
    return None


#: The process groups of the replay children running now: killed when the sweep itself is stopped.
LIVE: set[int] = set()
#: The quick pass's kind children running now (readiness_quick.py): each asked to stop (SIGTERM) when the sweep
#: is, so its own handler takes its replay children (each in a session of its own) with it.
TERM: set[int] = set()


def kill_group(pid: int) -> None:
    """A replay child's own process group (it called setsid), never the sweep's."""
    with contextlib.suppress(ProcessLookupError, PermissionError):
        if pid > 1 and pid != os.getpgrp():
            os.killpg(pid, signal.SIGKILL)


def kill_live() -> None:
    for pid in list(TERM):
        with contextlib.suppress(ProcessLookupError, PermissionError):
            if pid > 1 and pid != os.getpgrp():
                os.killpg(pid, signal.SIGTERM)
        TERM.discard(pid)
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
        return {"outcome": "stopped", "code": f"replay_timeout:{step_reached(scratch)}", "timeout_s": timeout_s,
                "seat_ops": seat_ops(scratch)}  # fmt: skip
    if result.is_file():
        return dict(json.loads(result.read_text(encoding="utf-8")))
    return {"outcome": "crashed", "exception": "ReplayChildExited", "first_frame": f"exit {proc.exitcode}"}


__all__ = [
    "DEFAULT_TIMEOUT_S",
    "DEFAULT_TOTAL_WALL_S",
    "LIVE",
    "SEAT_OPS",
    "TERM",
    "Timed",
    "bounded",
    "in_flight",
    "install_cleanup",
    "kill_live",
    "say",
    "seat_ops",
    "step_reached",
    "write_report",
]
