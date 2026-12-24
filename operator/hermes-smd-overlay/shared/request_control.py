"""The seat's way to the request control (``operator/control/live``), which the image keeps outside the overlay.

An image without it, or one where it cannot be loaded, works as every seat did before it: each email is forwarded as
it comes, and the loop has nothing to do. Whether the control does anything where it is there is its own switch's to
say (``control/live/switch.py``).
"""

from __future__ import annotations

import logging
import os
import sys
import time
from collections.abc import Callable
from typing import Any

from shared import seat_layout
from shared.release_hold import Waiting

logger = logging.getLogger("request_control")

ROOT_ENV = "SMD_CONTROL_ROOT"


def _join() -> bool:
    root = os.environ.get(ROOT_ENV) or seat_layout.CONTROL_ROOT
    if not os.path.isdir(os.path.join(root, "control", "live")):
        return False
    if root not in sys.path:
        sys.path.append(root)
    return True


def taken(dto: dict[str, Any]) -> bool:
    """Whether the control answers for a new email, so the poller forwards it to no turn. Raises
    ``release_hold.Waiting`` while it has not said yet: the poller asks again next cycle."""
    if not _join():
        return False
    try:
        from control.live.listed import HOLD, TAKEN, listed
    except ImportError as exc:
        logger.error("request control: not loadable (%s); mail goes the older way", exc.name)
        return False
    said = listed(dto)
    if said == HOLD:
        raise Waiting
    return said == TAKEN


def waiting() -> dict[str, Any] | None:
    """The control's requests that need SMD, for the hourly triage; None where the control never wrote any."""
    if not _join():
        return None
    try:
        from control.live.waiting import told

        return told()
    except Exception as exc:  # noqa: BLE001 - what cannot be read is said, never taken for nothing waiting
        logger.error("request control: what waits could not be read (%s)", type(exc).__name__)
        return {"unreadable": True}


def run(stop: Callable[[], bool], sleep: Callable[[float], None] = time.sleep) -> None:
    """The control's loop, until ``stop``."""
    if _join():
        from control.live import driver_loop

        driver_loop.run(stop)
        return
    while not stop():
        sleep(1.0)


__all__ = ["run", "taken", "waiting"]
