"""The on-box rules for ``sender_enrollment`` (ADR 0106; the console's are ``sections-sender-enrollment.ts``).
Split out of ``validate.py``, which is at its module-size ceiling.

Optional, ``enabled`` and ``daily_limit`` only, and only on a seat with ``seat.role: guide`` or ``seat.kind: demo``
(SMD's demo seat, amendment 2026-11-10). On any other seat who is listed is the client's own decision, made in
``scope.inbound_allow_from``.
"""

from __future__ import annotations

from typing import Any


def errors_for(cfg: dict[str, Any]) -> list[str]:
    """Every rule the seat's block breaks, as ``validate.py`` error lines."""
    block = cfg.get("sender_enrollment")
    if block is None:
        return []
    if not isinstance(block, dict):
        return [f"sender_enrollment: must be a mapping; got {type(block).__name__}"]
    out = [
        f"sender_enrollment.{key}: unknown key; sender_enrollment takes only enabled and daily_limit"
        for key in block
        if key not in ("enabled", "daily_limit")
    ]
    if not isinstance(block.get("enabled"), bool):
        out.append("sender_enrollment.enabled: must be true or false")
    # The per-sender daily limit (plugins/hermes-smd-webhook-router/daily_limit.py).
    limit = block.get("daily_limit")
    if "daily_limit" in block and (
        isinstance(limit, bool) or not isinstance(limit, int) or not 1 <= limit <= 1000
    ):
        out.append("sender_enrollment.daily_limit: must be a whole number from 1 to 1000")
    seat = cfg.get("seat")
    if not isinstance(seat, dict) or (seat.get("role") != "guide" and seat.get("kind") != "demo"):
        out.append(
            "sender_enrollment: accepted only on a seat with seat.role: guide or seat.kind: demo; on any other "
            "seat who is listed is the client's own decision, made in scope.inbound_allow_from"
        )
    return out


__all__ = ["errors_for"]
