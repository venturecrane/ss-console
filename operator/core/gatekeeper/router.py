"""Which skill a delivery is for: ``customer.yaml``'s ``webhook_triggers``, looked up by source and event type.

The table is built afresh for every delivery, so an edit to the triggers takes effect on the next one. Anything that
cannot be read gives an empty table and a warning: deliveries still run, fenced, with no skill named."""

from __future__ import annotations

import logging
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import yaml

from shared import seat_config

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class WebhookTrigger:
    """One entry of ``webhook_triggers``. Its four values were checked when the settings were."""

    source: str
    event_type: str
    skill: str
    persona: str


@dataclass(frozen=True)
class RoutingTable:
    """The triggers by ``(source, event_type)``."""

    entries: dict[tuple[str, str], WebhookTrigger]

    @classmethod
    def empty(cls) -> RoutingTable:
        return cls(entries={})

    def lookup(self, source: str, event_type: str) -> WebhookTrigger | None:
        return self.entries.get((source, event_type))

    def size(self) -> int:
        return len(self.entries)


#: What a trigger names, in ``WebhookTrigger``'s order.
_FIELDS = ("source", "event_type", "skill", "persona")


def _table_of(triggers: list[Any]) -> RoutingTable:
    """A malformed entry is skipped; of two for one event, the first wins."""
    entries: dict[tuple[str, str], WebhookTrigger] = {}
    for index, raw in enumerate(triggers):
        given = raw if isinstance(raw, dict) else {}
        fields = [value for name in _FIELDS if isinstance(value := given.get(name), str)]
        if len(fields) != len(_FIELDS):
            logger.warning("router: webhook_triggers[%d] is malformed; skipped", index)
            continue
        trigger = WebhookTrigger(*fields)
        key = (trigger.source, trigger.event_type)
        if key in entries:
            logger.warning("router: a second trigger for %s; the first wins", key)
            continue
        entries[key] = trigger
    return RoutingTable(entries)


def build_routing_table(customer_yaml_path: Path) -> RoutingTable:
    """The table as the settings stand now."""
    if not customer_yaml_path.exists():
        logger.warning("router: customer.yaml not found at %s; nothing is routed", customer_yaml_path)
        return RoutingTable.empty()
    try:
        with customer_yaml_path.open() as handle:
            triggers = (seat_config.parse(handle) or {}).get("webhook_triggers") or []
    except yaml.YAMLError as exc:
        logger.warning("router: customer.yaml parse failed (%s); nothing is routed", exc)
        return RoutingTable.empty()
    if not isinstance(triggers, list):
        logger.warning("router: webhook_triggers must be a list; got %s", type(triggers).__name__)
        return RoutingTable.empty()
    return _table_of(triggers)


def detect_webhook_markers(payload: Any) -> tuple[str, str] | None:
    """The delivery's ``(source, event_type)``, both at the top level or both under ``metadata``, or None."""
    if not isinstance(payload, dict):
        return None
    for holder in (payload, payload.get("metadata")):
        if isinstance(holder, dict):
            source, event_type = holder.get("source"), holder.get("event_type")
            if isinstance(source, str) and isinstance(event_type, str):
                return source, event_type
    return None


@dataclass(frozen=True)
class RouteDecision:
    trigger: WebhookTrigger | None
    matched_key: tuple[str, str] | None


def decide_route(table: RoutingTable, payload: Any) -> RouteDecision:
    """The trigger this delivery is for, and the markers it was looked up by."""
    markers = detect_webhook_markers(payload)
    return RouteDecision(table.lookup(*markers) if markers else None, markers)
