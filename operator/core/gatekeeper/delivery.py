"""One webhook delivery as Hermes' ``pre_gateway_dispatch`` hook hands it over.

Hermes calls the hook with its ``MessageEvent``: the parsed body is the event's ``raw_message``, the id it admits the
delivery under is the event's ``message_id``, and the chat id it gives the delivery's turn is the event source's.
A caller that has the request itself may pass ``payload``, ``headers`` and ``raw_body`` instead; with headers, the
signature is checked again (``core/gatekeeper/admission.py``)."""

from __future__ import annotations

import json
from collections.abc import Callable
from typing import Any

from core.gatekeeper import forward_signature

MCP_SOURCE = "mcp"
HANDOFF_SOURCE = "handoff"

_TEXT_KEYS = ("body", "body_plain", "text", "content", "message")
_EVENT_ID_HEADER = "x-webhook-id"


def _first_text(holders: tuple[Any, ...], keys: tuple[str, ...], usable: Callable[[str], Any] = bool) -> str | None:
    """The first usable string under any of ``keys``, one holder after another."""
    for holder in holders:
        if isinstance(holder, dict):
            for key in keys:
                value = holder.get(key)
                if isinstance(value, str) and usable(value):
                    return value
    return None


class Delivery:
    """What the hook was given, read once. Every field is the sender's claim until the delivery is admitted."""

    def __init__(self, hook: dict[str, Any]) -> None:
        self.event = hook.get("event")
        raw = getattr(self.event, "raw_message", None)
        if raw is None:
            raw = hook.get("payload")
        if isinstance(raw, str):
            try:
                raw = json.loads(raw)
            except ValueError:
                raw = None
        self.payload: Any = raw
        self._headers = hook.get("headers")
        self._raw_body = hook.get("raw_body")
        session_id = hook.get("session_id")
        self.session_id = session_id if isinstance(session_id, str) else ""
        message_id = getattr(self.event, "message_id", None)
        #: The id Hermes admits the delivery under: the signed ``webhook-id``.
        self.id = message_id if isinstance(message_id, str) else ""
        chat_id = getattr(getattr(self.event, "source", None), "chat_id", None)
        #: What the delivery's own turn finds its mark under (``inbound.delivery_of_turn``).
        self.turn_key = str(chat_id or session_id or "")

    def _holders(self) -> tuple[Any, ...]:
        return (self.payload, self.payload.get("metadata")) if isinstance(self.payload, dict) else ()

    @property
    def source(self) -> str | None:
        """The door it came through, or None when this is no webhook delivery (a chat message, a CLI turn)."""
        return _first_text(self._holders(), ("source",))

    @property
    def text(self) -> Any:
        """The prompt Hermes rendered for the turn."""
        return getattr(self.event, "text", None)

    @property
    def has_headers(self) -> bool:
        return self._headers is not None

    def header(self, name: str) -> str:
        """One header by its lower-case name, or ``""``."""
        if isinstance(self._headers, dict):
            for key, value in self._headers.items():
                if isinstance(key, str) and key.lower() == name:
                    return value if isinstance(value, str) else ""
        return ""

    @property
    def raw_body(self) -> bytes:
        """The bytes the signature covers. Without them only a body in our own canonical form can verify, so a real
        vendor's delivery whose bytes were not passed on is refused, never waved through."""
        if isinstance(self._raw_body, str):
            return self._raw_body.encode("utf-8")
        if isinstance(self._raw_body, bytes):
            return self._raw_body
        return json.dumps(self.payload, sort_keys=True, separators=(",", ":")).encode("utf-8")

    @property
    def event_id(self) -> str | None:
        """What a second copy of the same event also carries."""
        return (
            self.header(_EVENT_ID_HEADER)
            or self.header(forward_signature.ID_HEADER)
            or _first_text(self._holders(), ("event_id", "id"))
        )

    @property
    def content(self) -> str:
        """The outside text in it. A body of no known shape is taken whole, so there is always something to fence."""
        if isinstance(self.payload, str):
            return self.payload
        if isinstance(self.payload, dict):
            found = _first_text((self.payload, self.payload.get("data")), _TEXT_KEYS, str.strip)
            if found is not None:
                return found
        return json.dumps(self.payload, sort_keys=True, separators=(",", ":"), default=str)
