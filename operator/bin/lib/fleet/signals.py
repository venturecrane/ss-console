"""Termination signals become an unwinding exit, so every ``with`` lease is released.

Re-exported by cli (``cli.install_signal_exits``), which installs it first thing
in ``main``. The other halves of the rule: waves.take_lease frees a row a signal
interrupts mid-take, and release-tick.yml's run_fleet forwards the runner's
cancel to fleet.
"""

from __future__ import annotations

import signal
import threading

_EXIT_SIGNALS = (signal.SIGTERM, signal.SIGHUP)


class Terminated(SystemExit):
    """A termination signal, raised where the main thread is so leases unwind."""


def _exit_on_signal(signum: int, _frame: object) -> None:
    # Once: a second signal (the runner sends INT then TERM, and run_fleet
    # forwards both) would raise inside the __exit__ that is deleting the lease
    # row, and the row would stay for its TTL.
    for sig in _EXIT_SIGNALS:
        signal.signal(sig, signal.SIG_IGN)
    raise Terminated(128 + signum)


def install_signal_exits() -> None:
    """Turn SIGTERM/SIGHUP into an exception so every ``with`` lease is released.

    Python's default SIGTERM kills the process where it stands: no ``__exit__``
    runs, and a seat or fleet lease stays in D1 for its full 2 h TTL. On
    2026-10-30 a cancelled release-tick run died that way holding A&P's seat
    lease, and every tick for the next two hours recorded A&P waiting_idle and
    shipped nothing to any seat behind it. SIGINT already raises
    KeyboardInterrupt, which unwinds the same way.
    """
    if threading.current_thread() is not threading.main_thread():
        return
    for sig in _EXIT_SIGNALS:
        signal.signal(sig, _exit_on_signal)
