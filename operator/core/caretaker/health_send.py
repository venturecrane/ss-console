"""Starts the seat's health report to SMD.

It is sent from the gate's process, the one that is not the agent's and so holds the key the report is signed with."""

from __future__ import annotations

from collections.abc import Callable

from shared import heartbeat


def start(audit_db_path: Callable[[], str | None]) -> None:
    """Send the report on its own thread. A report that fails to send never touches the gate."""
    heartbeat.emitter_from_env(audit_db_path).start()
