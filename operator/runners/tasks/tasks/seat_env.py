"""The environment variable names a seat's jobs daemon reads, in one stdlib-only module.

A caller outside the runner (the client workspace's seat calls) names these without
importing the daemon and everything it loads.
"""

from __future__ import annotations

#: The jobs run dir (``seat_layout.TASKS_RUN`` when unset).
RUN_DIR_ENV = "SMD_JOBS_RUN_DIR"
#: The workspace broker's socket.
SOCKET_ENV = "SMD_WORKSPACE_BROKER_SOCKET"

__all__ = ["RUN_DIR_ENV", "SOCKET_ENV"]
