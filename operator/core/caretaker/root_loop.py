"""``python -m root_pollers``: every root poll loop in one process.

They share one interpreter because a seat has little memory to spare. Launched by the
Machine entrypoint as ROOT, through its respawn loop (``smd_root_poller``). A loop that
ends without a stop request is started again on its own thread while the others keep
running; a stop request ends them all and the process exits 130, which the entrypoint
does not restart. The boot's ``--once`` fetches stay separate, short-lived processes:
they must finish before anything reads what they installed. Signals are installed here, in the main
thread, because Python only delivers them there; each loop reads the shared
stop event instead of installing its own handlers.
"""

from __future__ import annotations

import argparse
import logging
import os
import signal
import sys
import threading
from collections.abc import Callable
from typing import Any

from core.caretaker import caretaker
from core.caretaker.loop import EXIT_STOPPED, LOG_FORMAT

logger = logging.getLogger("root_pollers")

RESTART_SECONDS = 5.0
JOIN_SECONDS = 30.0

Stop = Callable[[], bool]


def _polled(kind: str) -> Callable[[Stop], None]:
    """Run one of the Caretaker's installers on its timer. Built anew on every
    restart, so a loop that ended on a bad client starts again with a good one."""

    def run(stop: Stop) -> None:
        caretaker.POLLED[kind]().run_forever(stop=stop)

    return run


def _intake(stop: Stop) -> None:
    from establish_intake.__main__ import serve

    serve(stop)


#: name -> (run, the log-level env var the loop's own ``main`` read).
POLLERS: dict[str, tuple[Callable[[Stop], None], str]] = {
    "config_applier": (_polled("settings"), "SMD_APPLIER_LOG_LEVEL"),
    "spec_applier": (_polled("firm_files"), "SMD_SPEC_LOG_LEVEL"),
    "skills_applier": (_polled("skills"), "SMD_SKILLS_LOG_LEVEL"),
    "firm_inputs_applier": (_polled("firm_inputs"), "SMD_FIRM_INPUTS_LOG_LEVEL"),
    "establish_intake": (_intake, "SMD_ESTABLISH_LOG_LEVEL"),
}


def supervise(name: str, run: Callable[[Stop], None], stopping: threading.Event) -> None:
    """Run one loop until ``stopping`` is set, restarting it when it ends on its own."""
    while not stopping.is_set():
        try:
            run(stopping.is_set)
        except SystemExit as exc:  # a builder's "required env var unset"
            logger.error("%s: startup failed: %s", name, exc)
        except Exception:
            logger.exception("%s: exited with an error", name)
        if stopping.is_set():
            break
        logger.warning("%s: loop ended; restarting in %ss", name, RESTART_SECONDS)
        stopping.wait(RESTART_SECONDS)
    logger.info("%s: stopped", name)


def main(argv: list[str] | None = None, *, pollers: dict[str, Any] | None = None) -> int:
    logging.basicConfig(level="INFO", format=LOG_FORMAT)
    table = POLLERS if pollers is None else pollers
    for name, (_run, level_var) in table.items():
        logging.getLogger(name).setLevel(os.environ.get(level_var, "INFO"))

    stopping = threading.Event()

    def _request_stop(signum: int, _frame: Any) -> None:
        logger.info("root_pollers: received signal %s; stopping every loop", signum)
        stopping.set()

    signal.signal(signal.SIGTERM, _request_stop)
    signal.signal(signal.SIGINT, _request_stop)

    threads = [
        threading.Thread(target=supervise, args=(name, run, stopping), name=name, daemon=True)
        for name, (run, _level) in table.items()
    ]
    for thread in threads:
        thread.start()
    logger.info("root_pollers: running %s", ", ".join(table))
    while not stopping.wait(1.0):
        pass
    for thread in threads:
        thread.join(JOIN_SECONDS)
    return EXIT_STOPPED


if __name__ == "__main__":
    # No options: this only makes --help answer, in place of starting every loop.
    argparse.ArgumentParser(prog="python -m root_pollers").parse_args()
    sys.exit(main())
