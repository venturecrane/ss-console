"""The background threads the gateway starts once, when its plugins load.

Each target gates itself to the gateway process (:mod:`shared.gateway_identity`)
and starts at most once, so a short-lived python that registers plugins starts
nothing. The hermes-smd-webhook-router plugin's register calls :func:`start_all`.
"""

from __future__ import annotations

import logging

from core.scheduler import skipped_sessions

from shared import lost_turns

logger = logging.getLogger(__name__)


def start_all() -> None:
    """Start each one; a failure in one is logged and never stops the next, or the plugin load."""
    for name, start in (
        # Emails whose turn the last process died in: nothing re-runs them, so
        # their NO REPLY check is brought forward.
        ("lost turns", lost_turns.start_thread),
        # The empty sessions every skipped scheduled check leaves are deleted
        # through Hermes' own prune.
        ("cron session sweep", skipped_sessions.start_sweeper_thread),
    ):
        try:
            start()
        except Exception as exc:  # noqa: BLE001 - never break plugin registration
            logger.warning("gateway threads: %s did not start (%s)", name, exc)


__all__ = ["start_all"]
