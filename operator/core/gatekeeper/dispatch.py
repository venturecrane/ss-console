"""What happens to each webhook delivery before the gateway starts a turn on it.

Hermes asks the router's plugin, and the plugin asks :func:`dispatch`. Three answers: drop it (:data:`seat.SKIP`), run
the turn as it stands (None), or a directive naming the skill its trigger authors, with any change to the prompt.

Every delivery is admitted first and every outside one is fenced, whether or not a trigger names it. Hermes runs the
turn either way, so choosing a skill never decides whether the email's words are marked as data. A delivery that is
not genuine is dropped, never handed to the model unrouted."""

from __future__ import annotations

import logging
from dataclasses import dataclass
from typing import Any

from core.gatekeeper import (
    automatic,
    daily_limit,
    enrollment_redeem,
    inbound,
    inbound_message,
    origin,
    receipt,
    recovered,
    router,
)
from core.gatekeeper.admission import Genuine, HopMessage, Sender, admit
from core.gatekeeper.delivery import HANDOFF_SOURCE, MCP_SOURCE, Delivery
from core.gatekeeper.seat import SKIP, Seat

from shared import agentmail_broker, calendar_inbox, read_volume, rewake_outcome

logger = logging.getLogger(__name__)


@dataclass
class Arrival:
    """What is settled about one admitted delivery, step by step. A step that fails leaves the later ones unset and
    the turn still runs; the Enforcer's refusals never depend on them."""

    envelope: inbound.InboundEnvelope | None = None
    email: inbound_message.InboundMessage | None = None
    #: The turn's prompt, where the sender's standing or an attachment changes it.
    prompt: str | None = None


def dispatch(seat: Seat, hook: dict[str, Any]) -> dict | None:
    """The hook's answer, and the outcome of an SMD re-wake, which its caller can read nowhere else."""
    delivery = Delivery(hook)
    answer = _dispatch(seat, delivery)
    if answer == SKIP:
        seat.arrivals.forget_delivery(delivery.id)
    try:
        _note_rewake(delivery, dropped=answer == SKIP)
    except Exception:  # noqa: BLE001 - the journal never changes the dispatch
        logger.debug("router: re-wake outcome not recorded", exc_info=True)
    return answer


def _note_rewake(delivery: Delivery, *, dropped: bool) -> None:
    _present, rewake_id = rewake_outcome.marker(delivery.payload)
    if rewake_id is None:
        return
    if not dropped:
        rewake_outcome.dispatched(rewake_id)
    elif (rewake_outcome.read(rewake_id) or {}).get("state") != rewake_outcome.STATE_REFUSED:
        rewake_outcome.record(rewake_id, rewake_outcome.STATE_REFUSED, reason="dispatch skipped")


def _dispatch(seat: Seat, delivery: Delivery) -> dict | None:
    if taken_by_calendar(delivery.payload):
        return None
    source = delivery.source
    if source == MCP_SOURCE and delivery.payload.get("source") == MCP_SOURCE:
        # A conversation relayed by another model. The console has checked who is asking; the words are still data.
        _fence(delivery, source, inbound.VERIFICATION_VERIFIED)
        return None
    if source is None:
        return None
    trigger = _trigger(seat, delivery)
    if trigger is None and source == HANDOFF_SOURCE:
        # SMD's own channel: a finished task's wake, already checked at the gate.
        return None
    if seat.signing_secret is None:
        logger.warning("router: SMD_WEBHOOK_SIGNING_SECRET not configured; %r fenced and not routed", source)
        _fence(delivery, source, inbound.VERIFICATION_UNVERIFIED)
        return None

    message = HopMessage(source, delivery, seat.signing_secret, seat.arrivals)
    try:
        genuine, sender = admit(message)
    except Exception as exc:  # noqa: BLE001 - what cannot be checked is not genuine
        genuine, sender = Genuine(False, refusal=f"verification raised ({exc})"), message.sender()
    if not genuine:
        logger.warning("router: refusing delivery %r: %s", source, genuine.refusal)
        rewake_id = rewake_outcome.marker(delivery.payload)[1]
        if rewake_id is not None:
            rewake_outcome.record(rewake_id, rewake_outcome.STATE_REFUSED, reason=genuine.refusal)
        return dict(SKIP)
    if (
        automatic.settles(seat, sender)
        or enrollment_redeem.settles(seat, sender)
        or daily_limit.settles(seat, sender, delivery)
    ):
        return dict(SKIP)

    skill = trigger.skill if trigger is not None else ""
    arrival = Arrival()
    try:
        _receive(seat, delivery, sender, skill, arrival)
    except Exception as exc:  # noqa: BLE001 - provenance never stops an admitted email
        logger.warning("router: inbound envelope/enqueue failed (%s); the turn still runs", exc)
    _record(seat, trigger, arrival, delivery)
    recovered.index_request(arrival.envelope, arrival.email, delivery.turn_key, skill)
    return _directive(trigger, arrival, delivery)


def taken_by_calendar(payload: Any) -> bool:
    """Whether the calendar plugin, which Hermes asks first, has already dealt with this email."""
    try:
        email = inbound_message.normalize_inbound(inbound_message.PROVIDER_AGENTMAIL, payload)
        return email is not None and calendar_inbox.take(email.message_id)
    except Exception:  # noqa: BLE001 - an unreadable payload goes on as before
        return False


def _trigger(seat: Seat, delivery: Delivery) -> router.WebhookTrigger | None:
    try:
        return router.decide_route(router.build_routing_table(seat.yaml_path), delivery.payload).trigger
    except Exception as exc:  # noqa: BLE001 - fenced and delivered without a skill
        logger.warning("router: decide_route failed (%s); delivery is fenced unrouted", exc)
        return None


def _fence(delivery: Delivery, source: str, verification: str) -> None:
    """Mark a delivery nobody's standing is read from: an outsider's words, and no one to answer."""
    try:
        content = delivery.content
        envelope = inbound.make_envelope(content=content, source=source, verification=verification)
        inbound.PENDING.enqueue(inbound.InboundItem(delivery.turn_key, content, envelope))
    except Exception as exc:  # noqa: BLE001 - a turn with no mark is fenced as a stranger's all the same
        logger.warning("router: inbound quarantine failed (%s)", exc)


def _standing(seat: Seat, address: str) -> tuple[bool, bool]:
    """Whether the firm lists this address, and whether it is one of its administrators. Two lists and two rights:
    being listed earns an answer, and only an administrator directs the firm's work. Unreadable settings give neither."""
    try:
        config = seat.config()
        return config.sender_on_roster(address), config.sender_is_admin(address)
    except Exception:  # noqa: BLE001 - settings that will not read list nobody
        return False, False


def _receive(seat: Seat, delivery: Delivery, sender: Sender, skill: str, arrival: Arrival) -> None:
    """Settle who sent an admitted delivery, mark an outsider's as data, and keep the sender for the turn."""
    content = delivery.content
    email = arrival.email = sender.message
    who = origin.origin_of(email, content)
    listed = administrator = False
    detail = None
    if who is not None:
        authenticated, reason = sender.authenticated()
        if authenticated:
            listed, administrator = _standing(seat, who.sender_address)
            detail = inbound.ADMIN_VERIFICATION_DETAIL if administrator else None
        else:
            # Delivered, as a stranger's: nothing downstream may take the claimed address for the person.
            logger.warning("router: inbound From %s is NOT authenticated (%s)", who.sender_address, reason)
            detail, who = f"{inbound.SENDER_UNAUTHENTICATED_DETAIL} {reason}", None

    envelope = arrival.envelope = inbound.make_envelope(
        content=content,
        source=sender.source,
        verification=inbound.VERIFICATION_VERIFIED,
        verification_detail=detail,
        trust_class=inbound.TRUST_CLASS_INTERNAL if listed else inbound.TRUST_CLASS_UNKNOWN_EXTERNAL,
    )
    try:
        read_volume.record_route(delivery.session_id, skill)
    except Exception:  # noqa: BLE001 - the meter never stops an email
        logger.debug("router: read_volume route record failed", exc_info=True)
    if not listed:
        inbound.PENDING.enqueue(inbound.InboundItem(delivery.turn_key, content, envelope))
    logger.info("router: inbound is %s (sender recorded: %s)", envelope.trust_class, who is not None)
    if who is not None:
        origin.record(seat, who, delivery, trusted=listed)
        _reword(arrival, delivery, who.sender_address, listed=listed)


def _reword(arrival: Arrival, delivery: Delivery, address: str, *, listed: bool) -> None:
    """Say in the prompt itself, above the email's words, that an administrator sent it and that it carries
    attachments. The prompt is written per route and can say neither. Hermes makes the change from the directive: one
    made to the event in place is taken for what was received, and every retry of the email is then refused."""
    prompt = inbound.with_sender_status(delivery.text, envelope=arrival.envelope, address=address)
    if prompt != delivery.text:
        arrival.prompt = prompt
    email = arrival.email
    if listed and email is not None and email.provider == inbound_message.PROVIDER_AGENTMAIL:
        noticed = inbound.with_attachment_notice(prompt, _attachments(email.message_id))
        if noticed != prompt:
            arrival.prompt = noticed


def _attachments(message_id: str) -> list[dict[str, Any]]:
    try:
        return agentmail_broker.list_attachments(message_id)
    except Exception as exc:  # noqa: BLE001 - only the notice is lost
        logger.warning("router: could not list attachments (%s); no attachment notice", type(exc).__name__)
        return []


def _record(seat: Seat, trigger: router.WebhookTrigger | None, arrival: Arrival, delivery: Delivery) -> None:
    """The Record's entries. One that cannot be written is logged and the turn still runs."""
    if seat.slug is None:
        return
    try:
        if trigger is not None:
            seat.record(
                "WEBHOOK_ROUTED",
                {
                    "per_webhook_route": True,
                    "customer": seat.slug,
                    "source": trigger.source,
                    "event_type": trigger.event_type,
                    "persona": trigger.persona,
                    "skill": trigger.skill,
                },
                skill_name=trigger.skill,
            )
    except Exception as exc:  # noqa: BLE001 - an entry not written never stops the turn
        logger.warning("router: WEBHOOK_ROUTED emission failed (%s); the turn still runs", exc)
    try:
        if arrival.envelope is not None:
            receipt.write(seat, arrival.envelope, arrival.email, session_id=delivery.session_id)
    except Exception as exc:  # noqa: BLE001 - an entry not written never stops the turn
        logger.warning("router: INBOUND_RECEIVED emission failed (%s); the turn still runs", exc)


def _directive(trigger: router.WebhookTrigger | None, arrival: Arrival, delivery: Delivery) -> dict[str, Any] | None:
    reworded = {} if arrival.prompt is None else {"action": "rewrite", "text": arrival.prompt}
    if trigger is None:
        return reworded or None
    directive: dict[str, Any] = {
        "action": "route_to_skill",
        "persona": trigger.persona,
        "skill": trigger.skill,
        "payload": delivery.payload,
    }
    if arrival.envelope is not None:
        directive["inbound_envelope"] = arrival.envelope.as_dict()
    if arrival.email is not None:
        directive["inbound_message"] = arrival.email.to_dict()
    return {**directive, **reworded}
