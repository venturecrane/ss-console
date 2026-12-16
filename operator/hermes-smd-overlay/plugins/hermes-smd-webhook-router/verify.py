"""Inbound webhook signature + replay verification (issue #13).

The webhook router refuses to route an inbound webhook it cannot
cryptographically attribute to the configured provider. Three checks:

  1. **HMAC-SHA256 signature** over the raw request body, compared in
     constant time (``hmac.compare_digest``) against the per-customer
     signing secret. Defeats forged events from anyone who learns the
     dispatch URL.
  2. **Signed-timestamp freshness window.** Defeats replay of an old,
     once-valid request body.
  3. **Event-ID de-duplication.** Defeats replay of the *same* request
     within the cache TTL.

The exact header names and signing scheme vary by provider; the security
properties (HMAC + constant-time compare + freshness + dedupe) do not.
``compute_signature`` is Hermes' generic HMAC V2: the signing input is
``"{timestamp}.{body}"`` when a timestamp is present (Stripe-style), else the
bare body. Our forwarders sign the hop with Standard Webhooks instead
(``shared/forward_signature.py``), verified here by
``verify_standard_signature``; ``verify_headers`` picks between the two the way
the adapter does. Both checks matter only on the header-bearing path: the real
Hermes hook carries no headers, the adapter having verified the hop already.
"""

from __future__ import annotations

import hashlib
import hmac
import logging
import time
from collections.abc import Callable
from dataclasses import dataclass, field

from shared import forward_signature

logger = logging.getLogger(__name__)

# How far an inbound signed timestamp may drift from now before the
# request is rejected as stale. Five minutes is the common default.
DEFAULT_TIMESTAMP_TOLERANCE_SECONDS = 300

# How long a seen event ID is remembered for replay protection.
_REPLAY_TTL_SECONDS = 3600


class WebhookVerificationError(Exception):
    """Raised when an inbound webhook fails signature / freshness checks."""


def _to_bytes(body: object) -> bytes:
    if isinstance(body, bytes):
        return body
    if isinstance(body, str):
        return body.encode("utf-8")
    raise WebhookVerificationError("raw body must be bytes or str")


def _strip_prefix(signature: str) -> str:
    """Accept ``sha256=<hex>`` (GitHub-style) or a bare hex digest."""
    if "=" in signature and signature.lower().startswith("sha256="):
        return signature.split("=", 1)[1]
    return signature


def compute_signature(secret: str, raw_body: object, timestamp: str | None = None) -> str:
    """Compute the expected HMAC-SHA256 hex digest for a request body.

    Signing input is ``"{timestamp}.".encode + body`` when a timestamp is
    supplied, else the bare body. Returns a lowercase hex digest.
    """
    body = _to_bytes(raw_body)
    signing_input = (f"{timestamp}.".encode() + body) if timestamp else body
    return hmac.new(secret.encode("utf-8"), signing_input, hashlib.sha256).hexdigest()


def verify_signature(
    *,
    secret: str | None,
    raw_body: object,
    signature: str | None,
    timestamp: str | None = None,
    tolerance_seconds: int = DEFAULT_TIMESTAMP_TOLERANCE_SECONDS,
    now: float | None = None,
) -> None:
    """Raise :class:`WebhookVerificationError` unless the request verifies.

    Order: secret present → signature present → timestamp fresh (when
    supplied) → HMAC matches in constant time.
    """
    if not secret:
        raise WebhookVerificationError("no signing secret configured")
    if not signature:
        raise WebhookVerificationError("missing signature header")
    if timestamp is not None:
        try:
            ts = float(timestamp)
        except (TypeError, ValueError) as exc:
            raise WebhookVerificationError("invalid timestamp header") from exc
        current = now if now is not None else time.time()
        if abs(current - ts) > tolerance_seconds:
            raise WebhookVerificationError(
                f"timestamp outside {tolerance_seconds}s tolerance window"
            )
    expected = compute_signature(secret, raw_body, timestamp)
    provided = _strip_prefix(signature.strip()).lower()
    if not hmac.compare_digest(expected, provided):
        raise WebhookVerificationError("signature mismatch")


# Header names, lower-cased (the router looks them up case-insensitively).
STANDARD_ID_HEADER = forward_signature.ID_HEADER
STANDARD_TIMESTAMP_HEADER = forward_signature.TIMESTAMP_HEADER
STANDARD_SIGNATURE_HEADER = forward_signature.SIGNATURE_HEADER
V2_SIGNATURE_HEADER = "x-webhook-signature-v2"
V2_TIMESTAMP_HEADER = "x-webhook-timestamp"


def verify_standard_signature(
    *,
    secret: str | None,
    raw_body: object,
    msg_id: str,
    timestamp: str,
    signature: str,
    tolerance_seconds: int = DEFAULT_TIMESTAMP_TOLERANCE_SECONDS,
    now: float | None = None,
) -> None:
    """Raise :class:`WebhookVerificationError` unless a Standard Webhooks request
    verifies: base64 HMAC-SHA256 of ``"<id>.<timestamp>." + body`` under the key
    Hermes derives from the secret (``shared.forward_signature.signing_key``),
    one of the space-separated ``v1,<sig>`` entries matching."""
    if not secret:
        raise WebhookVerificationError("no signing secret configured")
    if not (msg_id and timestamp and signature):
        raise WebhookVerificationError("missing webhook-id, webhook-timestamp or webhook-signature")
    try:
        ts = float(timestamp)
    except ValueError as exc:
        raise WebhookVerificationError("invalid timestamp header") from exc
    if abs((now if now is not None else time.time()) - ts) > tolerance_seconds:
        raise WebhookVerificationError(f"timestamp outside {tolerance_seconds}s tolerance window")
    try:
        expected = forward_signature.expected_signature(
            secret, msg_id, timestamp, _to_bytes(raw_body)
        )
    except ValueError as exc:
        raise WebhookVerificationError(str(exc)) from exc
    for part in signature.split():
        version, sep, value = part.partition(",")
        if sep and version == "v1" and hmac.compare_digest(value, expected):
            return
    raise WebhookVerificationError("signature mismatch")


def verify_headers(*, secret: str | None, raw_body: object, header: Callable[[str], str]) -> None:
    """Verify a header-bearing delivery as Hermes' adapter would pick its scheme:
    Standard Webhooks when ``webhook-signature`` is present (what our forwarders
    send), else the generic HMAC V2, whose timestamp is required (a missing one
    is "", refused as invalid). Raises :class:`WebhookVerificationError`."""
    if header(STANDARD_SIGNATURE_HEADER):
        verify_standard_signature(
            secret=secret,
            raw_body=raw_body,
            msg_id=header(STANDARD_ID_HEADER),
            timestamp=header(STANDARD_TIMESTAMP_HEADER),
            signature=header(STANDARD_SIGNATURE_HEADER),
        )
        return
    verify_signature(
        secret=secret,
        raw_body=raw_body,
        signature=header(V2_SIGNATURE_HEADER),
        timestamp=header(V2_TIMESTAMP_HEADER),
    )


@dataclass
class ReplayCache:
    """In-memory event-ID dedupe with a sliding TTL.

    Per-process and best-effort: a Machine restart clears it (acceptable —
    the signature + timestamp window still bound the replay surface). For
    a single long-lived per-customer Machine this defeats same-event
    replay within the window.
    """

    ttl_seconds: int = _REPLAY_TTL_SECONDS
    _seen: dict[str, float] = field(default_factory=dict)
    #: event id -> the delivery this router last let through for it.
    _passed: dict[str, str] = field(default_factory=dict)

    def check_and_record(
        self, event_id: str, *, now: float | None = None, delivery: str = ""
    ) -> bool:
        """Return ``True`` if the event is fresh (and record it); ``False``
        if it was already seen within the TTL.

        ``delivery`` is the id Hermes admits the delivery under. Hermes answers
        a delivery it already committed from its own ledger, before this hook
        runs, so the SAME delivery reaching the hook again means nothing was
        committed for it: the admission write failed after the first pass.
        Refusing that retry lost the email for good, because Hermes answers a
        skipped delivery ``accepted`` (2026-12-16). Another delivery of the same
        event is still a replay, and so is one this router skipped
        (:meth:`forget_delivery`)."""
        current = now if now is not None else time.time()
        # Prune expired entries so the cache cannot grow unbounded.
        expired = [k for k, seen_at in self._seen.items() if current - seen_at > self.ttl_seconds]
        for k in expired:
            del self._seen[k]
            self._passed.pop(k, None)
        if event_id in self._seen:
            return bool(delivery) and self._passed.get(event_id) == delivery
        self._seen[event_id] = current
        if delivery:
            self._passed[event_id] = delivery
        return True

    def forget_delivery(self, delivery: str) -> None:
        """The router skipped ``delivery``: it was handled here, so a second
        copy of it is a replay, not a retry."""
        for event_id in [e for e, d in self._passed.items() if d == delivery]:
            del self._passed[event_id]
