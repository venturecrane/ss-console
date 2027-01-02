"""An email carrying an invite code: redeemed here, by code, and never shown to a model.

On a guide or demo seat that switches enrollment on, an email from someone the seat does not know that carries a
code-shaped token is an attempt to enroll. It is dropped whether or not the code is good, so the code reaches no
model, no transcript, no request card and no Record entry of ours; the Broker writes the attempt's own. When the
Broker enrolls the sender, they get the fixed welcome and SMD is told."""

from __future__ import annotations

import logging
from typing import Any

from core.gatekeeper import inbound_message, sender_auth, sender_enrollment
from core.gatekeeper.admission import Sender
from core.gatekeeper.seat import Seat

from shared import agentmail_broker, send_anchor
from shared.customer_config import OPS_REPLY_DOMAINS

logger = logging.getLogger(__name__)


def start_training(config: Any, address: str) -> bool:
    """Start a representative's training record on a seat that authors training, and say whether it did: the welcome
    then points them at the lessons. Never raises."""
    try:
        from shared import library_notice, training

        if not training.authored(config):
            return False
        if not training.start_progress(address, config=config):
            logger.warning("router: progress record not created at enrollment")
        # The newest entry, so no change made before they joined is emailed to them.
        return library_notice.mark_newest(config, address) or True
    except Exception as exc:  # noqa: BLE001 - the enrollment stands; the first lesson creates it
        logger.warning("router: training start failed (%s)", type(exc).__name__)
        return False


def _redeem(sender: Sender, email: inbound_message.InboundMessage, code: str) -> dict | None:
    """The Broker's answer when it enrolled the sender, else None. The Broker is told whether the address is really
    theirs, and decides."""
    try:
        authenticated, reason = sender.authenticated()
    except Exception:  # noqa: BLE001 - could not tell is not authenticated
        authenticated, reason = False, sender_auth.READ_FAILED
    try:
        result = sender_enrollment.redeem(
            message_id=email.message_id,
            sender=email.from_addr,
            code=code,
            authenticated=authenticated,
            auth_reason=reason,
        )
    except Exception as exc:  # noqa: BLE001 - nothing enrolled; the message is dropped
        logger.warning(
            "router: invite-code redeem failed (%s); nothing enrolled",
            type(exc).__name__,
        )
        return None
    outcome = result.get("outcome") if isinstance(result, dict) else None
    logger.info("router: invite-code attempt from %s: %s", email.from_addr, outcome)
    return result if isinstance(result, dict) and result.get("enrolled") is True else None


def _notify_smd(config: Any, email: Any, result: dict, name: Any, label: Any, demo: bool) -> None:
    smd = [a for a in config.admins if a.rsplit("@", 1)[-1] in OPS_REPLY_DOMAINS]
    if not smd:
        return
    try:
        agentmail_broker.send_message(
            {
                "to": smd,
                "subject": sender_enrollment.notice_subject(demo=demo),
                "text": sender_enrollment.notice_text(
                    address=email.from_addr,
                    slug=config.slug,
                    code_id=str(result.get("code_id") or ""),
                    name=name,
                    demo=demo,
                    label=label,
                ),
            }
        )
    except Exception as exc:  # noqa: BLE001 - the audit row and heartbeat still say it
        logger.warning("router: enrollment notice to SMD not sent (%s)", type(exc).__name__)


def redeem(seat_config: Any, sender: Sender, email: inbound_message.InboundMessage, code: str) -> None:
    """Ask the Broker to redeem ``code``; on an enrollment welcome the person and tell SMD. Never raises."""
    result = _redeem(sender, email, code)
    if result is None:
        return
    name = result.get("name") if isinstance(result.get("name"), str) else None
    # The label on file, not the redeemed code's: someone already enrolled keeps their first.
    on_file = sender_enrollment.enrolled_label(email.from_addr)
    label = on_file if on_file is not None else result.get("label")
    demo = sender_enrollment.is_demo(seat_config.raw)
    champion = not demo and sender_enrollment.is_champion(email.from_addr)
    trains = False if demo or champion else start_training(seat_config, email.from_addr)
    try:
        agentmail_broker.send_reply(
            email.message_id,
            text=sender_enrollment.welcome_text(name, demo=demo, training=trains, champion=champion),
            anchor=send_anchor.message_anchor(email.message_id, "agentmail"),
        )
    except Exception as exc:  # noqa: BLE001 - the enrollment stands; SMD is told below
        logger.warning("router: welcome not sent (%s)", type(exc).__name__)
    _notify_smd(seat_config, email, result, name, label if isinstance(label, str) else None, demo)


def settles(seat: Seat, sender: Sender) -> bool:
    """Whether this email is an attempt to enroll, and so is dropped once redeemed. Never raises: an email that
    cannot be settled is handled as any unknown sender's is."""
    if sender.source != inbound_message.PROVIDER_AGENTMAIL:
        return False
    try:
        config = seat.config()
        if not sender_enrollment.enabled_in(config.raw):
            return False
        email = sender.message
        if email is None or not email.from_addr or not email.message_id:
            return False
        if config.sender_on_roster(email.from_addr) or config.sender_is_admin(email.from_addr):
            return False
        code = sender_enrollment.find_code(email.subject, email.reply_text, email.body_text)
    except Exception:  # noqa: BLE001 - what cannot be settled is no enrollment
        logger.debug("router: enrollment check skipped", exc_info=True)
        return False
    if code is None:
        return False
    redeem(config, sender, email, code)
    return True
