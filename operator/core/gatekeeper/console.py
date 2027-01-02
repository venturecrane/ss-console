"""What the console asks of the Operator at the gate, and the answer to each: ``(status, body)``.

The console has already checked who is asking; the gate has checked that it is the console. None of these is written to
the Record here, because only the gateway's process may append to it: the console records each where the person signed
in."""

from __future__ import annotations

import logging
import os
from typing import Any

from shared import cost_breaker, exposure_override

logger = logging.getLogger("hermes_smd.webhook_gate")

Answer = tuple[int, dict[str, Any]]

#: In every clear's answer, because a stop that comes straight back reads as a clear that failed.
STICKY_STOP_CLEAR_COST_NOTE = (
    "Clearing does not reset today's recorded spend. If the stop was the daily "
    "cost cap, the next charged turn will stop the Operator again "
    "until the spend day resets at 00:00 UTC."
)


def _text(req: dict, name: str) -> str:
    return str(req.get(name) or "").strip()


def _failed(what: str, exc: Exception) -> Answer:
    logger.error("gate: %s: %s", what, exc)
    return 500, {"error": what, "detail": str(exc)}


def clear_stop(req: dict) -> Answer:
    """Start a paused Operator again. Works at any level, and while paused: it is the only way back."""
    captain_id, reason = _text(req, "captain_id"), _text(req, "reason")
    if not captain_id or not reason:
        return 400, {"error": "captain_id and reason are required"}
    try:
        cleared = cost_breaker.clear_hard_stops(captain_id=captain_id, reason=reason)
        level = cost_breaker.read_level() or "OK"
        return 200, {"cleared": cleared, "level": level, "cost_note": STICKY_STOP_CLEAR_COST_NOTE}
    except Exception as exc:  # noqa: BLE001 - said to whoever pressed it
        return _failed("clear failed", exc)


def set_stop(req: dict) -> Answer:
    """Pause the Operator. It stays paused through a restart, and pausing it twice is no error."""
    actor_id, reason = _text(req, "actor_id"), _text(req, "reason")
    if not actor_id or not reason:
        return 400, {"error": "actor_id and reason are required"}
    try:
        pinned = cost_breaker.pin_hard_stops(actor_id=actor_id, reason=reason)
        return 200, {"pinned": pinned, "level": cost_breaker.read_level() or "OK"}
    except Exception as exc:  # noqa: BLE001 - said to whoever pressed it
        return _failed("set failed", exc)


def set_entitlement(req: dict) -> Answer:
    """Change how far the Operator may go without asking. Anything above what the firm signed for is refused here,
    whatever the console sent. The next tool call is held to it."""
    persona, actor_id, reason = _text(req, "persona"), _text(req, "actor_id"), _text(req, "reason")
    changes = req.get("changes")
    if not persona or not actor_id or not reason:
        return 400, {"error": "persona, actor_id and reason are required"}
    if not isinstance(changes, list) or not changes:
        return 400, {"error": "changes must be a non-empty list"}
    try:
        return 200, exposure_override.set_overrides(persona=persona, changes=changes, actor_id=actor_id, reason=reason)
    except ValueError as exc:
        return 409, {"error": "rejected", "detail": str(exc)}
    except Exception as exc:  # noqa: BLE001 - said to whoever pressed it
        return _failed("set failed", exc)


def _store_path(binding_env: str) -> str | None:
    """A store's file: the variable holds the path itself, or the name of the variable that does."""
    binding = os.environ.get(binding_env) or ""
    if not binding or binding.startswith("/"):
        return binding or None
    return os.environ.get(binding) or None


def audit_db_path() -> str | None:
    """The Record's file, or None: a read then shows an empty page, never a guess."""
    if os.environ.get("SMD_D1_AUDIT_BINDING"):
        return _store_path("SMD_D1_AUDIT_BINDING")
    return os.environ.get("CUSTOMER_DB") or None


def observations_db_path() -> str | None:
    return _store_path("SMD_D1_OBSERVATIONS_BINDING")


def agent_state_db_path() -> str | None:
    return _store_path("SMD_D1_AGENT_STATE_BINDING") or audit_db_path()
