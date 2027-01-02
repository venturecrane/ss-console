"""Is the ``From`` on an email its sender, or only a claim?

Everything a person may do with the Operator hangs on their address: being answered at all, directing its work, saying
yes to a held act, reading a record. A vendor's signature proves the vendor made the delivery, and anyone can write
any ``From``. So on an AgentMail seat the address is taken for the sender's only when AgentMail's own verdicts
(``message.authentication_results``) say so:

1. DMARC passed for exactly the ``From`` domain; or
2. DKIM passed and its named domain is the ``From`` domain, or one is a parent of the other.

Nothing else does. SPF alone vouches for the envelope and not the ``From``; a DKIM pass that names no domain may be an
attacker's own; no verdicts, an unreadable ``From`` and a failed read are all no. The email is still delivered, as a
stranger's. Microsoft 365 has already authenticated its senders, so those always pass."""

from __future__ import annotations

import logging
from typing import Any

logger = logging.getLogger(__name__)

PASS = "pass"

#: Reasons, as stable tokens for logs and the envelope's audit detail.
OK_DMARC = "dmarc_pass_aligned"
OK_DKIM = "dkim_pass_aligned"
OK_TENANT = "tenant_authenticated"
NO_RESULTS = "no_authentication_results"
NO_FROM = "unparseable_from"
NOT_ALIGNED = "no_aligned_pass"
READ_FAILED = "authentication_results_unreadable"


def _domain_of(address: object) -> str:
    if not isinstance(address, str) or address.count("@") != 1:
        return ""
    local, _, domain = address.strip().lower().rpartition("@")
    domain = domain.strip().rstrip(".")
    if not local or "." not in domain or domain.startswith("."):
        return ""
    return domain


def _norm_domain(raw: object) -> str:
    if not isinstance(raw, str):
        return ""
    return raw.strip().lower().rstrip(".")


def _aligned(signing: str, from_domain: str) -> bool:
    """DMARC's relaxed alignment without a public-suffix list: equal, or one a parent of the other. A domain with no dot never
    aligns."""
    if not signing or "." not in signing or not from_domain:
        return False
    if signing == from_domain:
        return True
    return from_domain.endswith("." + signing) or signing.endswith("." + from_domain)


def evaluate(from_addr: object, results: object) -> tuple[bool, str]:
    """Whether ``results`` authenticate ``from_addr``, and why. No network, never raises."""
    from_domain = _domain_of(from_addr)
    if not from_domain:
        return False, NO_FROM
    if not isinstance(results, dict) or not results:
        return False, NO_RESULTS
    dmarc = _norm_domain(results.get("dmarc"))
    if dmarc == PASS and _norm_domain(results.get("dmarc_domain")) == from_domain:
        return True, OK_DMARC
    dkim = _norm_domain(results.get("dkim"))
    if dkim == PASS and _aligned(_norm_domain(results.get("dkim_domain")), from_domain):
        return True, OK_DKIM
    return False, NOT_ALIGNED


def _fetch_results(message_id: str) -> Any:
    """AgentMail's verdicts on one message of this seat's, for a payload that came without them. Raises when it cannot read."""
    from shared import agentmail_broker  # local: keeps this module import-light

    return agentmail_broker.message_authentication(message_id)


def sender_authenticated(dto: Any) -> tuple[bool, str]:
    """Whether an email's ``from_addr`` is really its sender's, and why. Never raises: what cannot be told is no."""
    try:
        provider = getattr(dto, "provider", "")
        if provider == "msgraph":
            return True, OK_TENANT
        if provider != "agentmail":
            return False, NO_RESULTS
        from_addr = getattr(dto, "from_addr", "")
        results = getattr(dto, "authentication_results", None)
        if results is None:
            message_id = getattr(dto, "message_id", "")
            if not isinstance(message_id, str) or not message_id.strip():
                return False, NO_RESULTS
            try:
                results = _fetch_results(message_id.strip())
            except Exception as exc:  # noqa: BLE001 - could-not-tell is not a pass
                logger.warning(
                    "sender_auth: authentication results unreadable for an inbound (%s); "
                    "treating the sender as unauthenticated",
                    exc.__class__.__name__,
                )
                return False, READ_FAILED
        return evaluate(from_addr, results)
    except Exception:  # noqa: BLE001 - never raise into the dispatch path
        logger.warning("sender_auth: evaluation failed; sender unauthenticated", exc_info=True)
        return False, READ_FAILED


__all__ = [
    "NOT_ALIGNED",
    "NO_FROM",
    "NO_RESULTS",
    "OK_DKIM",
    "OK_DMARC",
    "OK_TENANT",
    "READ_FAILED",
    "evaluate",
    "sender_authenticated",
]
