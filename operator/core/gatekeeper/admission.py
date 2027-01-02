"""The Gatekeeper's one question, asked at both of its doors: is this message genuine, and who sent it?

:func:`admit` is the interface. A :class:`VendorMessage` is a vendor's request at the gate, signed in the vendor's own
way. A :class:`HopMessage` is the same delivery when the gateway is about to start a turn on it: our forwarder signed
that hop and Hermes checked it, so what is left is the replay check and, where headers are passed, the signature.

Genuine and sent-by are separate answers. A vendor's signature proves the vendor made the delivery, never that the
person named in ``From`` wrote it. Whoever gives the sender any standing asks :meth:`Sender.authenticated` first."""

from __future__ import annotations

import json
import logging
import os
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from functools import cached_property
from typing import Any, NamedTuple, Protocol

from core.gatekeeper import hop, inbound_message, sender_auth
from core.gatekeeper.delivery import Delivery
from core.gatekeeper.replay import HANDLED, ReplayCache
from core.gatekeeper.signatures import verify_smokeball_signature, verify_svix_signature

from shared import rewake_outcome

logger = logging.getLogger("hermes_smd.webhook_gate")


@dataclass(frozen=True)
class Genuine:
    """Whether a message is admitted. ``request_id`` is the id its vendor gave it; ``refusal`` says why it is not."""

    ok: bool
    request_id: str = ""
    refusal: str = ""

    def __bool__(self) -> bool:
        return self.ok


class Sender:
    """Who a message says it is from. Read when asked for, because settling it may mean asking the vendor."""

    def __init__(self, source: str, payload: Any) -> None:
        self.source = source
        self._payload = payload

    @cached_property
    def message(self) -> inbound_message.InboundMessage | None:
        """The email in the one shape every provider's is read into, or None when this is no email."""
        payload = self._payload
        if isinstance(payload, bytes):
            try:
                payload = json.loads(payload)
            except (ValueError, RecursionError):
                return None
        return inbound_message.normalize_inbound(self.source, payload)

    @property
    def address(self) -> str:
        return self.message.from_addr if self.message is not None else ""

    def authenticated(self) -> tuple[bool, str]:
        """Whether the address is really the sender's, and the reason. Asked afresh each time, so one failed read of
        the vendor's verdict does not decide for every later question about the same email."""
        return sender_auth.sender_authenticated(self.message)


class Admission(NamedTuple):
    genuine: Genuine
    sender: Sender


class Message(Protocol):
    def check(self) -> Genuine: ...

    def sender(self) -> Sender: ...


def admit(message: Message) -> Admission:
    """Whether ``message`` is genuine, and who sent it."""
    return Admission(message.check(), message.sender())


def message_id(body: bytes) -> str | None:
    """The id an AgentMail body gives its email."""
    try:
        payload = json.loads(body)
    except (ValueError, RecursionError):
        return None
    email = payload.get("message") if isinstance(payload, dict) else None
    found = (email.get("message_id") or email.get("id")) if isinstance(email, dict) else None
    return str(found) if found else None


def agentmail_check(headers: Any, body: bytes, secret: str) -> tuple[bool, str]:
    """AgentMail signs by Svix. A copy of one delivery is admitted again here: Hermes holds it to one by its id."""
    svix_id = headers.get("svix-id", "")
    ok = verify_svix_signature(
        body, svix_id, headers.get("svix-timestamp", ""), headers.get("svix-signature", ""), secret
    )
    return ok, svix_id or (message_id(body) or "")[:64]


def smokeball_check(headers: Any, body: bytes, secret: str) -> tuple[bool, str]:
    """Smokeball signs its metadata and our API client id, which it never sends; without ours set, nothing verifies.
    Its signature does not cover the body, so an id already handled is refused at this door."""
    request_id = headers.get("RequestId", "")
    client_id = os.environ.get("WEBHOOK_SMOKEBALL_CLIENT_ID", "")
    ok = verify_smokeball_signature(
        body, headers.get("Timestamp", ""), request_id, client_id, headers.get("Signature", ""), secret
    )
    if ok and HANDLED.seen(request_id):
        logger.warning("gate: smokeball replay rejected (RequestId already handled)")
        ok = False
    return ok, request_id


#: Each route the gate serves, and how its vendor signs. A route that is not here is refused.
VENDOR_CHECKS: dict[str, Callable[[Any, bytes, str], tuple[bool, str]]] = {
    "agentmail": agentmail_check,
    "smokeball": smokeball_check,
}
#: The routes whose vendor's ids are remembered once handled.
_REMEMBERED_ROUTES = frozenset({"smokeball"})


@dataclass(frozen=True)
class VendorMessage:
    """A vendor's request at the gate."""

    route: str
    headers: Mapping[str, str] | Any
    body: bytes
    secret: str

    def check(self) -> Genuine:
        ok, request_id = VENDOR_CHECKS[self.route](self.headers, self.body, self.secret)
        return Genuine(ok, request_id, "" if ok else "invalid signature")

    def sender(self) -> Sender:
        return Sender(self.route, self.body)

    def handled(self, request_id: str) -> None:
        """The gate has dealt with it: forwarded and accepted, parked or suppressed."""
        if self.route in _REMEMBERED_ROUTES:
            HANDLED.record(request_id)


@dataclass(frozen=True)
class HopMessage:
    """A delivery the gateway is about to start a turn on."""

    source: str
    delivery: Delivery
    secret: str
    arrivals: ReplayCache

    def check(self) -> Genuine:
        refusal = self._refusal()
        return Genuine(refusal is None, self.delivery.id, refusal or "")

    def _refusal(self) -> str | None:
        if self.delivery.has_headers:
            try:
                hop.verify_headers(secret=self.secret, raw_body=self.delivery.raw_body, header=self.delivery.header)
            except hop.WebhookVerificationError as exc:
                return f"signature verification failed: {exc}"
        event_id = self.delivery.event_id
        if not event_id:
            return "missing event id required for replay protection"
        # SMD waking the seat again for an email it already had: the signed marker makes each re-wake an event of its
        # own, so the email's id being known does not refuse it. The same re-wake twice is still a replay.
        present, rewake_id = rewake_outcome.marker(self.delivery.payload)
        if present:
            if rewake_id is None:
                return "malformed re-wake marker"
            if self.source != inbound_message.PROVIDER_MSGRAPH:
                return "re-wake marker on a non-msgraph delivery"
            event_id = rewake_outcome.replay_key(event_id, rewake_id)
        if not self.arrivals.check_and_record(event_id, delivery=self.delivery.id):
            return f"replayed event id {event_id!r}"
        return None

    def sender(self) -> Sender:
        return Sender(self.source, self.delivery.payload)
