"""At most two whole-case listings at once from one client workspace, as far as waiting can give it.

WHY (2026-12-16): about four listings of a 46,000-file case read through one live Operator together, its main loop
stalled and its watchdog restarted it. A listing is the one read long enough to pile up (188 to 214 s), so only it
takes a turn: a lock file held with ``flock`` while it runs, gone when its process is.

A TURN IS NEVER A CONDITION. Only a command that says it can wait (``may_wait``) waits, at most ``WAIT_S`` in all, and
then lists anyway, saying so. Every other listing (a filing's read-back, a finish, a claim, the Supervisor) takes a turn
when one is free, so a waiting one sees it, and goes at once when none is. No lock is ever waited on by the kernel, and
one that cannot be made, for any reason, is gone without.
"""

from __future__ import annotations

import contextlib
import fcntl
import os
import pwd
import sys
import time
from collections.abc import Iterator
from contextvars import ContextVar
from pathlib import Path

from document_deliverables.seat.wire import seat_bound

#: Where the locks are: the account's home as the system has it, not ``HOME`` (a rehearsal's is its case's), or the
#: tests' own.
DIR_ENV = "SMD_CASE_TURNS_DIR"
#: The rehearsal switch (document_deliverables/support/rehearse_seat.py ``ENV``): a rehearsal holds the second turn or none.
REHEARSAL_ENV = "OPS_REHEARSAL_CASE"
#: Longer than the longest listing measured (214 s), so two running end before a third gives up on them; with that
#: listing after it, 454 s, inside the ten minutes a lead's shell gives a command.
WAIT_S = 240.0
LOOK_EVERY_S = 1.0

#: [seconds this command may still wait, seconds it has waited]; None: it never waits.
_WAIT: ContextVar[list[float] | None] = ContextVar("case_turn_wait", default=None)


@contextlib.contextmanager
def may_wait() -> Iterator[None]:
    """The listings made inside may wait for a turn, WAIT_S in all."""
    token = _WAIT.set([WAIT_S, 0.0])
    try:
        yield
    finally:
        _WAIT.reset(token)


def waited() -> float:
    """The seconds this command has waited for turns: no part of how long the seat has been out of reach."""
    had = _WAIT.get()
    return had[1] if had else 0.0


def _free() -> int | None:
    """A turn, held, or None when none is free."""
    root = os.environ.get(DIR_ENV)
    at = Path(root) if root else Path(pwd.getpwuid(os.getuid()).pw_dir) / ".case-turns"
    at.mkdir(parents=True, exist_ok=True)
    for n in (2,) if os.environ.get(REHEARSAL_ENV) else (1, 2):
        fd = os.open(at / str(n), os.O_RDWR | os.O_CREAT | os.O_CLOEXEC | os.O_NONBLOCK, 0o600)
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
            return fd
        except OSError as exc:
            os.close(fd)
            if not isinstance(exc, BlockingIOError):
                raise
    return None


def _take() -> int | None:
    had, began = _WAIT.get(), time.monotonic()
    while (fd := _free()) is None and had is not None:
        left = had[0] - (time.monotonic() - began)
        if left <= 0:
            print(f"case listing: two others still running after {WAIT_S:.0f} s; listing anyway", file=sys.stderr)
            break
        time.sleep(min(LOOK_EVERY_S, left))
    if had is not None:
        spent = time.monotonic() - began
        had[:] = [max(0.0, had[0] - spent), had[1] + spent]
    return fd


@contextlib.contextmanager
def turn(mark: str | None = None) -> Iterator[None]:
    """One whole-case walk of the seat, with a turn held while it runs if there is one to have. Only a client
    workspace's (``seat_bound.call_mark``)."""
    fd = None
    if seat_bound.call_mark(mark) == seat_bound.WORKSPACE_MARK:
        with contextlib.suppress(OSError, KeyError):  # KeyError: the account has no entry
            fd = _take()
    try:
        yield
    finally:
        if fd is not None:
            with contextlib.suppress(OSError):
                os.close(fd)


__all__ = ["DIR_ENV", "LOOK_EVERY_S", "REHEARSAL_ENV", "WAIT_S", "may_wait", "turn", "waited"]
