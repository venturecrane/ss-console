"""The control on a seat: the four doors joined to the seat's own programs, the loop that drives them, and the
commands the firm's workspace calls. All of it does nothing until the seat's switch says otherwise (switch.py).
"""

from __future__ import annotations

import importlib.util
import os
import sys
from pathlib import Path

#: Root's alone: the record of every request, the finished files until they are filed, and the reads of Intake.
HOME = Path("/opt/data/control")
HOME_ENV = "SMD_CONTROL_HOME"
#: Where the seat image keeps this package (templates/Dockerfile).
IMPORTS = "/opt/smd-control"


def join_broker() -> None:
    """Let this process find the broker's own modules, last on the path, so its few copies of the overlay's never
    stand in front of the overlay's own."""
    if importlib.util.find_spec("workspace_broker") is None:
        from shared import seat_layout

        sys.path.append(seat_layout.BROKER_ROOT)


def home() -> Path:
    return Path(os.environ.get(HOME_ENV) or HOME)


def store(at: Path) -> Path:
    return at / "requests.db"


def spool(at: Path) -> Path:
    return at / "blobs"


def asks(at: Path) -> Path:
    return at / "asks"


__all__ = ["HOME", "HOME_ENV", "IMPORTS", "asks", "home", "join_broker", "spool", "store"]
