"""The environment variable names a seat's tasks daemon reads, and the workspace's seat token, in one stdlib-only module.

A caller outside the runner (the client workspace's seat calls) names these without
importing the daemon and everything it loads.
"""

from __future__ import annotations

import os
import subprocess
from pathlib import Path

#: The tasks run dir (``seat_layout.TASKS_RUN`` when unset).
RUN_DIR_ENV = "SMD_TASKS_RUN_DIR"
#: The workspace broker's socket.
SOCKET_ENV = "SMD_WORKSPACE_BROKER_SOCKET"
#: The seat token's name on a client workspace. Kept from the agents: only a seat call of ours holds it.
SEAT_TOKEN = "FLY_API_TOKEN"


def seat_token(secrets: Path) -> None:
    """The seat token from the workspace's tool secrets, when this process was given none."""
    if os.environ.get(SEAT_TOKEN) or not secrets.is_file():
        return
    script = f'. "$1" >/dev/null 2>&1; printf %s "${{{SEAT_TOKEN}:-}}"'
    got = subprocess.run(["/bin/bash", "-c", script, "_", str(secrets)], capture_output=True, text=True, timeout=10,  # noqa: S603 - bash reads the secrets file as the shells do
                         env={}, check=False)  # fmt: skip
    if got.stdout:
        os.environ[SEAT_TOKEN] = got.stdout


__all__ = ["RUN_DIR_ENV", "SEAT_TOKEN", "SOCKET_ENV", "seat_token"]
