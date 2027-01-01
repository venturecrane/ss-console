"""How long a filing waits for the independent read (result_verify.py), and what cuts a read short.

THE RULE. The read holds a filing only for a statement two readers found wrong. A read that cannot be had waits, and
only for a while: a cause that will not clear by waiting (no key the reader can use, a request the model refuses) is
set aside at once, and any other (the model unreachable, an answer that does not parse, the work not finished inside
its bound) once ``WAIT_S`` has passed since the first check that could not read. Set aside means the filing goes on as
it did before the read existed, with a note and ``verify`` in ``skipped``. The marker is ``<home>/verify-waiting``, an
empty file whose time is that first check; it is removed when a read completes or is set aside, and with the row home.
"""

from __future__ import annotations

import signal
import threading
import time
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

MARK = "verify-waiting"
#: Under the hour at which the Supervisor pages SMD about a row still pending, so a good document files first.
WAIT_S = 40 * 60.0


def over(home: Path, permanent: bool) -> bool:
    """Whether a read that could not be had is set aside now; starts the wait when it is not."""
    mark = Path(home) / MARK
    if not permanent:
        try:
            if time.time() - mark.stat().st_mtime <= WAIT_S:
                return False
        except OSError:
            mark.touch()
            return False
    clear(home)
    return True


def clear(home: Path) -> None:
    (Path(home) / MARK).unlink(missing_ok=True)


@contextmanager
def cut_short(exc: type[BaseException]) -> Iterator[None]:
    """While inside, a request to stop the process (SIGTERM, SIGHUP: a shell's timeout, a container stop) raises
    ``exc`` where the work is, so the read ends as out of time: its spend is settled and its check is written."""
    if threading.current_thread() is not threading.main_thread():
        yield
        return

    def stop(_n: int, _frame: object) -> None:
        raise exc

    kept = {s: signal.signal(s, stop) for s in (signal.SIGTERM, signal.SIGHUP)}
    try:
        yield
    finally:
        for s, was in kept.items():
            signal.signal(s, was)


__all__ = ["MARK", "WAIT_S", "clear", "cut_short", "over"]
