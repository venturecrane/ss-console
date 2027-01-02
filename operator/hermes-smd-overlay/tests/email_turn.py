"""An email's turn as Hermes runs it, for a unit test with no gateway.

The gateway names each webhook delivery and its turn
(``core.gatekeeper.inbound.delivery_of_turn``); ``tests_e2e/test_untrusted_mark.py`` runs the
real one. Here a delivery is named by its email's message id.
"""

from __future__ import annotations

import base64
import json
from collections.abc import Iterator
from contextlib import AbstractContextManager, contextmanager, nullcontext
from unittest.mock import patch

from core.gatekeeper import inbound


def chat_id(delivery: str, route: str = "msgraph") -> str:
    """Hermes' chat id for one webhook delivery."""
    coded = base64.urlsafe_b64encode(json.dumps(["operator", route, delivery]).encode()).decode()
    return inbound._CHAT_PREFIX + coded.rstrip("=")


def turn_for(prompt: str) -> AbstractContextManager[None]:
    """:func:`turn_of` the email ``prompt`` was rendered for; no webhook turn at all
    for a prompt that names none."""
    named = inbound.prompt_message_id(prompt)
    return turn_of(named) if named else nullcontext()


@contextmanager
def turn_of(delivery: str, route: str = "msgraph", *, event: str | None = None) -> Iterator[None]:
    """Run as a turn in ``delivery``'s session: its own, unless another ``event`` began it."""
    began = delivery if event is None else event
    with (
        patch.object(inbound, "delivery_of_turn", lambda: chat_id(delivery, route)),
        patch.object(inbound, "_event_of_turn", lambda: began),
    ):
        yield


def email_arrived(origin: inbound.InboundOrigin, *, trusted: bool = True) -> None:
    """What the webhook router records when it dispatches this email."""
    inbound.SESSION_INBOUND_ORIGIN.record(
        "", origin, delivery=chat_id(origin.message_id), trusted=trusted
    )


def open_email(session_id: str, message_id: str, user_message: str = "") -> bool:
    """Start ``session_id``'s turn on the email ``message_id``."""
    with turn_of(message_id):
        return inbound.bind_turn(session_id, user_message)
