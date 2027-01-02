"""Matters and people a trigger never fires for: the ``exclude`` block of a ``webhook_triggers`` entry.

A matter SMD keeps its own work in, or an attorney whose own edits need no memo. An excluded delivery is acknowledged,
recorded and never forwarded. This is the firm's preference and not a safety rule, so whatever cannot be read is
forwarded: a typing mistake must not silently stop a live trigger."""

from __future__ import annotations

import logging
from typing import Any

from core.gatekeeper import trigger_event
from core.gatekeeper.trigger_event import TriggerKey

logger = logging.getLogger(__name__)

Exclusions = dict[TriggerKey, dict[str, frozenset[str]]]


def _ids(exclude: dict[str, Any], kind: str) -> frozenset[str]:
    listed = exclude.get(kind)
    return frozenset(map(trigger_event.normal, listed if isinstance(listed, list) else [])) - {""}


def resolve_exclusions(config: Any) -> Exclusions:
    """Every authored exclusion by the event it is for. Two entries for one event add up."""
    found: Exclusions = {}
    for key, entry in trigger_event.authored(config):
        exclude = entry.get("exclude")
        if not isinstance(exclude, dict):
            continue
        ids = {kind: _ids(exclude, kind) for kind in ("matters", "actors")}
        if any(ids.values()):
            earlier = found.get(key, {})
            found[key] = {kind: listed | earlier.get(kind, frozenset()) for kind, listed in ids.items()}
    return found


def check_excluded(*, route: str, body: bytes, exclusions: Exclusions) -> str | None:
    """Why this delivery is held back, or None to forward it. Every id it carries is checked. Never raises."""
    if not exclusions:
        return None
    try:
        event = trigger_event.read(body)
        rule = exclusions.get((trigger_event.normal(route), event.event_type)) if event else None
        if event is None or rule is None:
            return None
        for matter in event.matters:
            if matter in rule["matters"]:
                return f"excluded-matter:{matter}"
        for actor in event.actors:
            if actor in rule["actors"]:
                return f"excluded-actor:{actor}"
    except Exception:  # noqa: BLE001 - what cannot be read is forwarded
        logger.warning("trigger-exclusions: check failed; forwarding", exc_info=True)
    return None


def live_exclusions() -> Exclusions:
    """The exclusions as the settings stand now."""
    return resolve_exclusions(trigger_event.live_config())
