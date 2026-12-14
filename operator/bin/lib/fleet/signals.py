"""Termination signals become an unwinding exit, so every ``with`` lease is released.

Re-exported by cli (``cli.install_signal_exits``), which installs it first thing
in ``main``. Python raises a signal only in the main thread, so the first one
also sets CANCELLED: every wait in fleet is ``pause`` (the default ``sleep`` of
Ctx and of each poller), which wakes at once and raises Cancelled in a worker
thread, and ``check`` stops a worker at a step boundary, so a parallel ring
stops its seats and frees their leases instead of running on past the runner's
kill (waves.Waves._ring bounds that at CANCEL_GRACE_S). The other halves of the
rule: waves.take_lease frees a row a signal interrupts mid-take, and
release-tick.yml's run_fleet forwards the runner's cancel to fleet.
"""

from __future__ import annotations

import signal
import threading
import time
from contextlib import contextmanager
from typing import Iterator

_EXIT_SIGNALS = (signal.SIGTERM, signal.SIGHUP, signal.SIGINT)

# Process-wide by nature: a signal is delivered to the process, not to an object.
CANCELLED = threading.Event()


class Terminated(SystemExit):
    """A termination signal, raised where the main thread is so leases unwind."""


class Cancelled(BaseException):
    """A worker thread stopping at a wait or step boundary after a cancel.

    BaseException, as Terminated is: an ``except Exception`` in a deploy step
    must not swallow it and carry on to the next step.
    """


def _exit_on_signal(signum: int, _frame: object) -> None:
    # Once: a second signal (the runner sends INT then TERM, and run_fleet
    # forwards both) would raise inside the __exit__ that is deleting the lease
    # row, and the row would stay for its TTL.
    for sig in _EXIT_SIGNALS:
        signal.signal(sig, signal.SIG_IGN)
    CANCELLED.set()
    raise Terminated(128 + signum)


def install_signal_exits() -> None:
    """Turn SIGTERM/SIGHUP/SIGINT into an exception so every ``with`` lease is released.

    Python's default SIGTERM kills the process where it stands: no ``__exit__``
    runs, and a seat or fleet lease stays in D1 for its full 2 h TTL. On
    2026-10-30 a cancelled release-tick run died that way holding A&P's seat
    lease, and every tick for the next two hours recorded A&P waiting_idle and
    shipped nothing to any seat behind it. SIGINT goes through the same handler
    (exit 130), so the once-guard covers it too.
    """
    if threading.current_thread() is not threading.main_thread():
        return
    for sig in _EXIT_SIGNALS:
        signal.signal(sig, _exit_on_signal)


# A seat lease means "this seat may be changing", so it is deleted only when the
# seat is known not to be. A call that may change a seat (a deploy, a restart, an
# exec that writes on the Machine) runs inside ``changing``; one a cancel cuts
# short, or whose command times out (runner.CommandTimeout, a TimeoutError),
# leaves a "cut" for the thread's SeatLease, which then keeps its row for
# FLY_SIDE_S instead of deleting it, because Fly may carry on with an update
# after flyctl is killed. That holds whatever the caller's error path does with
# the timeout. I'm inferring the figure from flyctl taking its machine leases
# for minutes: ten covers that and the update behind it.
FLY_SIDE_S = 600.0

_local = threading.local()
_steps_lock = threading.Lock()
_in_step: dict[int, tuple[str, float]] = {}  # thread ident -> (step, monotonic deadline)


@contextmanager
def reading() -> Iterator[None]:
    """Calls inside this only read the seat: a cut one leaves nothing held (the busy probe)."""
    before = getattr(_local, "reading", False)
    _local.reading = True
    try:
        yield
    finally:
        _local.reading = before


# A cancel stops NEW work only. Bookkeeping (every D1 call, the lease rows among
# them) and our own cleanup (clearing this run's quiesce marker) always run, in
# ``unwinding``: the runner neither refuses nor kills them, and after a cancel
# caps each at UNWIND_TIMEOUT_S, inside the runner's ~10 s to its kill.
UNWIND_TIMEOUT_S = 8.0


@contextmanager
def unwinding() -> Iterator[None]:
    """Bookkeeping and cleanup: runs after a cancel, bounded by UNWIND_TIMEOUT_S."""
    before = getattr(_local, "unwinding", False)
    _local.unwinding = True
    try:
        yield
    finally:
        _local.unwinding = before


def is_unwinding() -> bool:
    return bool(getattr(_local, "unwinding", False))


def refuse_new_work() -> None:
    """The runner's check before starting a command in a worker: none after a cancel, unless unwinding."""
    if CANCELLED.is_set() and not is_unwinding():
        _local.refused = True  # nothing started: changing() records no cut for it
        raise Cancelled("the run was cancelled")


@contextmanager
def changing(step: str, timeout: float) -> Iterator[None]:
    """A call that may change the seat, for at most ``timeout`` s here and FLY_SIDE_S at Fly after."""
    if getattr(_local, "reading", False):
        yield
        return
    ident = threading.get_ident()
    _local.refused = False
    with _steps_lock:
        _in_step[ident] = (step, time.monotonic() + timeout + FLY_SIDE_S)
    try:
        yield
    except TimeoutError:
        _note_cut(f"timed-out-mid-{step}")  # the caller reports the error; the seat may still be changing
        raise
    except Exception:
        raise  # an answer the step reports itself: the command ended, nothing is left running
    except BaseException:
        if not getattr(_local, "refused", False):  # a refused start changed nothing
            _note_cut(f"cancelled-mid-{step}")
        raise
    finally:
        with _steps_lock:
            _in_step.pop(ident, None)


def _note_cut(reason: str) -> None:
    if getattr(_local, "cut", None) is None:  # the first cut names the seat's state
        _local.cut = (reason, FLY_SIDE_S)


def peek_cut() -> tuple[str, float] | None:
    """The cut take_cut would return, left in place."""
    return getattr(_local, "cut", None)


def take_cut() -> tuple[str, float] | None:
    """Why a seat-changing call on this thread ended unfinished, and how long Fly may still change the seat."""
    cut = getattr(_local, "cut", None)
    _local.cut = None
    return cut


def step_of(ident: int) -> tuple[str, float] | None:
    """A cancel's view of a thread inside a seat-changing step: why, and the most it may still take."""
    with _steps_lock:
        entry = _in_step.get(ident)
    if entry is None:
        return None
    step, deadline = entry
    return f"cancelled-mid-{step}", max(FLY_SIDE_S, deadline - time.monotonic())


def check() -> None:
    """A step boundary: raise Cancelled once the run has been cancelled."""
    if CANCELLED.is_set():
        raise Cancelled("the run was cancelled")


def pause(seconds: float) -> None:
    """``time.sleep`` that a cancel cuts short, raising Cancelled."""
    if CANCELLED.wait(max(0.0, seconds)):
        raise Cancelled("the run was cancelled")
