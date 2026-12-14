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


def check() -> None:
    """A step boundary: raise Cancelled once the run has been cancelled."""
    if CANCELLED.is_set():
        raise Cancelled("the run was cancelled")


def pause(seconds: float) -> None:
    """``time.sleep`` that a cancel cuts short, raising Cancelled."""
    if CANCELLED.wait(max(0.0, seconds)):
        raise Cancelled("the run was cancelled")
