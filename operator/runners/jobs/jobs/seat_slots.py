"""At most TWO calls from one client workspace read through its Operator at once, across every process there.

WHY (2026-12-16): several jobs and tests read one live Operator together (about four whole-case listings at once) and
its main loop stalled until its watchdog restarted it. Every call the workspace sends the seat goes through
``seat_bound.run_call``: RealSeat's root, connector and ssh-seat calls, and the ones a job it starts makes from its own
process (the litigation lane's ``WorkspaceSeat``). A slot is taken there, around the one command, so it is never held
while files download, and one op's calls never wait on each other.

- TWO SLOTS, two files locked with ``flock``: a process that dies, however it dies, frees its own.
- LIVE WORK FIRST. A rehearsal (``REHEARSAL_ENV``) may use the second slot only, and not while live work waits: a live
  call that waits holds ``waiting`` shared, which a rehearsal must be able to lock alone.
- WRITES (filing, replying, a job's take) never wait: they take no slot (``lane``).
- A WAIT IS NOT A FAILURE, and is not the call's own time: the call's bound starts when it has its slot. Past
  ``CEILING_S`` (or the caller's own ``patience``, or its job's deadline) it ends as a seat out of reach.

Locks that cannot be made at all (a full or read-only disk) never stop a firm's work: the call goes on without one.
"""

from __future__ import annotations

import contextlib
import fcntl
import os
import pwd
import random
import re
import sys
import threading
import time
from collections.abc import Callable, Iterator
from contextvars import ContextVar
from dataclasses import dataclass
from pathlib import Path

from . import seat_bound

#: Where the slots are: the account's own home as the system has it, never ``HOME`` (a rehearsal runs with its case's),
#: or ``DIR_ENV`` (the tests').
DIR_ENV = "SMD_SEAT_SLOTS_DIR"
#: The rehearsal switch (workrunner_adapters/rehearse_seat.py ``ENV``).
REHEARSAL_ENV = "OPS_REHEARSAL_CASE"
SLOTS = (1, 2)
REHEARSAL_SLOTS = (2,)
CEILING_S = 900.0
SAY_AFTER_S = 30.0
LOOK_EVERY_S = 1.0

READ, WRITE = "read", "write"
_LANE: ContextVar[str | None] = ContextVar("seat_call_lane", default=None)
#: The seconds this command may still spend waiting, all its calls together (``patience``); None: each up to CEILING_S.
_PATIENCE: ContextVar[list[float] | None] = ContextVar("seat_call_patience", default=None)
_WAITED = threading.local()


class SeatUnreachable(ConnectionRefusedError):
    """No slot came free in time. Nothing was sent, so any call is safe to ask again; the name is the code the
    workspace reads as a seat out of reach (workrunner_adapters/seat_errors.py ``UNREACHABLE``)."""

    slots_busy = True


@dataclass(frozen=True)
class Slot:
    """A read that needs a slot: whose Operator it reads, and whether it is a rehearsal's."""

    seat: str
    rehearsal: bool = False


def slot_for(seat: str, mark: str | None = None) -> Slot | None:
    """The slot a call to ``seat`` needs: None for one that is not a client workspace's, or is a write's."""
    if seat_bound.call_mark(mark) != seat_bound.WORKSPACE_MARK or _LANE.get() == WRITE:
        return None
    return Slot(seat, rehearsal=bool(os.environ.get(REHEARSAL_ENV)))


@contextlib.contextmanager
def lane(name: str) -> Iterator[None]:
    """Every call made inside is ``name``'s (READ or WRITE). A write stays one whatever it calls."""
    token = _LANE.set(WRITE if _LANE.get() == WRITE else name)
    try:
        yield
    finally:
        _LANE.reset(token)


@contextlib.contextmanager
def patience(seconds: float) -> Iterator[None]:
    """For a command someone waits on with a limit of their own: its calls together wait at most ``seconds``."""
    token = _PATIENCE.set([float(seconds)])
    try:
        yield
    finally:
        _PATIENCE.reset(token)


def waited() -> float:
    """The seconds this thread's calls have waited for a slot, in all: a caller timing its own tries takes them off."""
    return float(getattr(_WAITED, "seconds", 0.0))


def folder(seat: str) -> Path:
    root = os.environ.get(DIR_ENV)
    base = Path(root) if root else Path(pwd.getpwuid(os.getuid()).pw_dir) / ".seat-slots"
    return base / (re.sub(r"[^A-Za-z0-9-]", "_", seat) or "seat")


def _locked(path: Path, how: int) -> int | None:
    """The file locked ``how``, as an open descriptor no child inherits, or None when another process has it."""
    fd = os.open(path, os.O_RDWR | os.O_CREAT | os.O_CLOEXEC, 0o600)
    try:
        fcntl.flock(fd, how)
    except BlockingIOError:
        os.close(fd)
        return None
    except OSError:
        os.close(fd)
        raise
    return fd


def _free(at: Path, slot: Slot) -> int | None:
    """A free slot, held, or None. A rehearsal's is looked for only while no live call waits."""
    alone = None
    if slot.rehearsal:
        alone = _locked(at / "waiting", fcntl.LOCK_EX | fcntl.LOCK_NB)
        if alone is None:
            return None
    try:
        for n in REHEARSAL_SLOTS if slot.rehearsal else SLOTS:
            fd = _locked(at / f"slot-{n}", fcntl.LOCK_EX | fcntl.LOCK_NB)
            if fd is not None:
                return fd
        return None
    finally:
        if alone is not None:
            os.close(alone)


def _say(line: str) -> None:
    print(line, file=sys.stderr, flush=True)


def _wait(
    at: Path, slot: Slot, until: float | None, sleep: Callable[[float], None], clock: Callable[[], float]
) -> tuple[int, float]:
    """A slot, and how long it took; ``SeatUnreachable`` when the caller's time for waiting is up."""
    began, waiting, said = clock(), None, False
    left = _PATIENCE.get()
    most = min(CEILING_S, left[0]) if left is not None else CEILING_S
    try:
        while True:
            fd = _free(at, slot)
            spent = clock() - began
            if fd is not None:
                if said:
                    _say(f"seat slot: waited {spent:.0f} s for one of the {len(SLOTS)} calls to {slot.seat}")
                return fd, spent
            if not slot.rehearsal and waiting is None:
                waiting = _locked(at / "waiting", fcntl.LOCK_SH)  # held a moment at most by a rehearsal looking
            if spent >= most or (until is not None and time.time() + LOOK_EVERY_S > until):
                _say(f"seat slot: none free in {spent:.0f} s; {slot.seat} read as out of reach")
                raise SeatUnreachable("every slot busy")
            if spent > SAY_AFTER_S and not said:
                said = True
                _say(f"seat slot: both calls to {slot.seat} are in use; still waiting after {spent:.0f} s")
            sleep(LOOK_EVERY_S * random.uniform(0.5, 1.0))
    finally:
        if waiting is not None:
            os.close(waiting)
        spent = clock() - began
        _WAITED.seconds = waited() + spent
        if left is not None:
            left[0] = max(0.0, left[0] - spent)


@contextlib.contextmanager
def held(
    slot: Slot | None,
    *,
    until: float | None = None,
    sleep: Callable[[float], None] = time.sleep,
    clock: Callable[[], float] = time.monotonic,
) -> Iterator[None]:
    """One call's slot, for as long as the call runs. ``until``: the job's deadline (seconds since the epoch)."""
    fd = None
    if slot is not None:
        try:
            at = folder(slot.seat)
            at.mkdir(parents=True, exist_ok=True, mode=0o700)
            fd, _spent = _wait(at, slot, until, sleep, clock)
        except SeatUnreachable:
            raise
        except (OSError, KeyError) as exc:  # KeyError: the account has no entry
            _say(f"seat slot: no lock could be made ({type(exc).__name__}); the call goes on without one")
    try:
        yield
    finally:
        if fd is not None:
            os.close(fd)


__all__ = ["CEILING_S", "DIR_ENV", "READ", "SAY_AFTER_S", "SLOTS", "SeatUnreachable", "Slot", "WRITE", "folder", "held",
           "lane", "patience", "slot_for", "waited"]  # fmt: skip
