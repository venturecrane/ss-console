"""One task's memory ceiling: a task past it stops with a named code, never a silent kill of the box.

A workspace runs several tasks on one machine. On 2026-12-09 one discovery task's driver grew to 11 GB cutting
exhibits and the kernel killed it ("rc=137 no driver line", held ``crash_rc137``), with other tasks on the same
box at risk of the same kill. Here a thread in the driver reads the task's resident memory every
``INTERVAL_S``: the driver and every process in its process group (bin/ops-coordinator-run starts the driver
as a group of its own, so its step children and the tools they run are counted). Past the ceiling it prints
the driver's ending, ``WORKRUNNER_END <task> memory_ceiling``, which bin/ops-coordinator-run reads as held
``workrunner_memory_ceiling`` (mailed to SMD once), and then kills the group: nothing more is filed or sent.
A task's state is written whole or not at all (document_deliverables/runs/core/kept.py), so the kill leaves it resumable.

Resident memory, not address space: a limit on address space (RLIMIT_AS) is inherited by the walled agent
and by every tool the task runs, and a runtime that reserves address space it never touches fails under it.

The ceiling is ``OPS_WORKRUNNER_MEMORY_MB`` when set, else PERCENT of the machine's memory.
"""

from __future__ import annotations

import os
import resource
import signal
import sys
import threading
from collections.abc import Callable
from pathlib import Path

#: A task may take this share of the machine's memory: one task alone, at 40%, leaves the rest to the others.
PERCENT = 40
INTERVAL_S = 0.5
CODE = "memory_ceiling"
PROC = Path("/proc")


def ceiling_bytes(env: dict[str, str] | None = None) -> int:
    """The ceiling in bytes: OPS_WORKRUNNER_MEMORY_MB, else PERCENT of the machine's physical memory."""
    raw = (env if env is not None else os.environ).get("OPS_WORKRUNNER_MEMORY_MB", "").strip()
    if raw.isdigit() and int(raw) > 0:
        return int(raw) * 1024 * 1024
    total = os.sysconf("SC_PHYS_PAGES") * os.sysconf("SC_PAGE_SIZE")
    return total * PERCENT // 100


def _pgrp_of(stat: str) -> int:
    """The process group in a /proc/<pid>/stat line (the fields after the command's closing parenthesis)."""
    return int(stat.rsplit(")", 1)[1].split()[2])


def group_rss(pgrp: int, proc: Path = PROC) -> int:
    """Resident bytes of every process in process group ``pgrp``, read from ``proc``. Without /proc (a
    laptop), this process's own peak, which is never below its resident memory."""
    if not proc.is_dir():
        peak = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
        return peak if sys.platform == "darwin" else peak * 1024
    page = os.sysconf("SC_PAGE_SIZE")
    total = 0
    for entry in proc.iterdir():
        if not entry.name.isdigit():
            continue
        try:
            if _pgrp_of((entry / "stat").read_text()) != pgrp:
                continue
            total += int((entry / "statm").read_text().split()[1]) * page
        except (OSError, ValueError, IndexError):
            continue  # a process that ended between the listing and the read
    return total


def stop(task: str, used: int, ceiling: int, kill: Callable[[], None]) -> None:
    """The named ending, printed before anything is killed, so the runner reads it whatever the kill does."""
    print(f"memory ceiling: {used // 2**20} MB used, ceiling {ceiling // 2**20} MB", file=sys.stderr, flush=True)
    print(f"WORKRUNNER_END {task} {CODE} not_read=0 second=0", flush=True)
    kill()


def _kill_group() -> None:
    """The driver's whole group when it leads one (as bin/ops-coordinator-run starts it), else itself only."""
    if os.getpgrp() == os.getpid():
        os.killpg(os.getpgrp(), signal.SIGKILL)
    os._exit(137)


def guard(
    task: str,
    *,
    ceiling: int | None = None,
    read: Callable[[], int] | None = None,
    kill: Callable[[], None] = _kill_group,
    interval: float = INTERVAL_S,
) -> threading.Event:
    """Start the watch; set the returned event to end it."""
    limit = ceiling if ceiling is not None else ceiling_bytes()
    reader = read or (lambda: group_rss(os.getpgrp()))
    done = threading.Event()

    def watch() -> None:
        while not done.wait(interval):
            used = reader()
            if used > limit:
                stop(task, used, limit, kill)
                return

    threading.Thread(target=watch, name="memory-ceiling", daemon=True).start()
    return done
