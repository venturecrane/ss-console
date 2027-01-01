"""One exclusive lock per task, in the task's own dir: held for a whole seat-writer confirm
(``workspace_write.run``) and for every read-modify-write of the task's daemon state (``Daemon._write_state``).

WHY (review item 7, 2026-12-09). Nothing stopped two confirms of one task running at once (two review rows, a
failure recorded over a send), nor the daemon's unlocked read-modify-write of ``daemon.json`` racing a confirm
(the kind's review watch finishing a task while a confirm saves ``written``). The lock is ``flock`` on
:data:`NAME` in the task dir, so it ends with the process that held it: a confirm killed mid-run never leaves
the task locked.

Re-entrant within one thread (a confirm's own ``_write_state`` calls run under the lock it already holds);
another thread or process waits, or with ``wait=False`` is refused at once (:class:`Busy`).
"""

from __future__ import annotations

import fcntl
import os
import threading
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

#: The lock file's name in the task dir. Empty; it is never read.
NAME = ".job.lock"

_held = threading.local()


class Busy(Exception):
    """Another holder has the task's lock now (``wait=False``)."""


@contextmanager
def held(task_dir: Path | str, *, wait: bool = True) -> Iterator[None]:
    """The task's lock, held for the block. Raises ``FileNotFoundError`` when the task dir does not exist."""
    key = os.path.realpath(task_dir)
    depth: dict[str, int] = getattr(_held, "depth", None) or {}
    _held.depth = depth
    if depth.get(key):
        depth[key] += 1
        try:
            yield
        finally:
            depth[key] -= 1
        return
    fd = os.open(os.path.join(key, NAME), os.O_RDWR | os.O_CREAT | getattr(os, "O_NOFOLLOW", 0), 0o600)
    try:
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | (0 if wait else fcntl.LOCK_NB))
        except BlockingIOError as exc:
            raise Busy(f"task {os.path.basename(key)} is being written by another run now") from exc
        depth[key] = 1
        try:
            yield
        finally:
            depth.pop(key, None)
            fcntl.flock(fd, fcntl.LOCK_UN)
    finally:
        os.close(fd)


__all__ = ["Busy", "NAME", "held"]
