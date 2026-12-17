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


# The longest the main thread sits in one wait. A signal only marks itself pending; the handler runs when the
# main thread next executes Python. One that lands just as the main thread starts to wait is acted on when that
# wait ends, so every wait of the main thread is made of slices this long.
MAIN_SLICE_S = 0.2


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
# leaves a "cut" for the thread's SeatLease, which then keeps its row while the
# seat may still be changing (each step's own settle bound) instead of deleting
# it. That holds whatever the caller's error path does with the timeout.
# FLY_SIDE_S is the bound for a deploy or restart Fly carries on after flyctl
# is killed: I'm inferring it from flyctl taking its machine leases for
# minutes; ten covers that and the update behind it.
FLY_SIDE_S = 600.0
# An exec's request can still reach the Machine just after flyctl dies: Fly's
# --timeout clock starts there, so an exec's bound is its timeout plus this.
EXEC_TRANSIT_S = 10.0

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
def changing(step: str, settle: float = FLY_SIDE_S) -> Iterator[None]:
    """A call that may change the seat; ``settle`` is its Fly-side bound.

    One rule for every step: the seat may go on changing until ``settle``
    seconds after our command died (killed or exited), counted from that
    moment, because a request flyctl delivered arrived before it died. A deploy
    or restart is carried on by Fly: FLY_SIDE_S. An exec is ended by Fly at the
    ``--timeout`` it was given, a clock Fly starts only once the Machine begins
    the command (after flyctl connects), so its bound is that timeout plus
    EXEC_TRANSIT_S, from our command's death, never from our call's start.
    The runner reaps the child before the error reaches here, so "now" is
    that moment.
    """
    if getattr(_local, "reading", False):
        yield
        return
    ident = threading.get_ident()
    _local.refused = False
    with _steps_lock:
        _in_step[ident] = (step, settle)
    try:
        yield
    except TimeoutError:
        _note_cut(f"timed-out-mid-{step}", time.monotonic() + settle)  # the caller reports it; the seat may change
        raise
    except Exception:
        raise  # an answer the step reports itself: the command ended, nothing is left running
    except BaseException:
        if not getattr(_local, "refused", False):  # a refused start changed nothing
            _note_cut(f"cancelled-mid-{step}", time.monotonic() + settle)
        raise
    finally:
        with _steps_lock:
            _in_step.pop(ident, None)


def _note_cut(reason: str, settled_at: float) -> None:
    if settled_at <= time.monotonic():
        return  # Fly has already ended whatever the command started: nothing is still changing
    cut = getattr(_local, "cut", None)
    if cut is None or settled_at > cut[1]:  # the seat is settled when its last unfinished step is
        _local.cut = (reason, settled_at)


def _remaining(cut: tuple[str, float] | None) -> tuple[str, float] | None:
    if cut is None:
        return None
    left = cut[1] - time.monotonic()
    return (cut[0], left) if left > 0 else None


# The longest settle worth waiting out rather than leaving held: past every
# exec's bound here (run_python's 90 s --timeout plus transit), far short of a
# deploy's or restart's FLY_SIDE_S, which the lease row's own expiry and the
# marker's TTL bound instead of blocking the ring for ten minutes.
SETTLE_WAIT_MAX_S = 120.0


def _cancelled_within(seconds: float) -> bool:
    """Wait up to ``seconds`` for a cancel; True when there is one.

    A worker waits on CANCELLED itself. The main thread never does (2026-12-16): the handler runs there, and sets
    CANCELLED, so a signal landing while the main thread held the event's own lock (inside ``Event.wait``) made
    the handler wait for that lock forever; and one landing just before it parked was not acted on until the
    whole wait had passed. It sleeps in slices instead, holding nothing.
    """
    if threading.current_thread() is not threading.main_thread():
        return CANCELLED.wait(max(0.0, seconds))
    deadline = time.monotonic() + seconds
    while not CANCELLED.is_set():
        left = deadline - time.monotonic()
        if left <= 0:
            return False
        time.sleep(min(left, MAIN_SLICE_S))
    return True


def _pause_for(seconds: float, interruptible: bool) -> bool:
    """Sleep ``seconds``; True when a cancel cut an interruptible sleep short. Tests move the clock here."""
    if interruptible:
        return _cancelled_within(seconds)
    time.sleep(max(0.0, seconds))
    return False


def wait_out_cut() -> bool:
    """Wait for this thread's unfinished step to settle, when that is short; True once nothing remains.

    The rule releases a hold once the seat is settled, so a short remaining
    settle (an exec's) is waited out and the caller then clears and frees as
    usual; skipping it would leave the marker to its own expiry. A long one (a
    deploy's or restart's) returns False at once. Once the run is cancelled it
    never waits, and a cancel arriving during the wait stops it: the caller
    keeps the row for the seconds left, which expire on their own. Waiting
    there would stack with the clear and the delete past the runner's kill
    (~10 s), and a row the kill cut off sits for its 2 h TTL.
    """
    cut = peek_cut()
    if cut is None:
        return True
    left = cut[1]
    if left > SETTLE_WAIT_MAX_S or CANCELLED.is_set():
        return False
    if _pause_for(left + 0.05, interruptible=True):
        return False  # a cancel arrived while waiting: the hold stands to its own bounds
    return peek_cut() is None


def peek_cut() -> tuple[str, float] | None:
    """The cut take_cut would return, left in place."""
    return _remaining(getattr(_local, "cut", None))


def take_cut() -> tuple[str, float] | None:
    """Why a seat-changing call on this thread ended unfinished, and how long the seat may still change."""
    cut = getattr(_local, "cut", None)
    _local.cut = None
    return _remaining(cut)


def step_of(ident: int) -> tuple[str, float] | None:
    """A cancel's view of a thread inside a seat-changing step: why, and its settle bound from now.

    Its command is still alive; the runner's kill ends it about now, so the
    seat may change for the step's own settle bound from here.
    """
    with _steps_lock:
        entry = _in_step.get(ident)
    if entry is None:
        return None
    step, settle = entry
    return f"cancelled-mid-{step}", settle


def check() -> None:
    """A step boundary: raise Cancelled once the run has been cancelled."""
    if CANCELLED.is_set():
        raise Cancelled("the run was cancelled")


def pause(seconds: float) -> None:
    """``time.sleep`` that a cancel cuts short, raising Cancelled."""
    if _cancelled_within(seconds):
        raise Cancelled("the run was cancelled")
