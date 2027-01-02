"""The last hop, from our own forwarders to the gateway: was this delivery signed by one of them?

Every delivery reaches Hermes through a forwarder of ours, which signs it again under the route's secret
(``core/gatekeeper/forward_signature.py``). Hermes checks that signature itself and hands its hook no headers, so
these checks run only for a caller that does pass them. They read the two schemes Hermes' own adapter accepts:
Standard Webhooks, which our forwarders send, and the generic HMAC over ``<timestamp>.<body>``."""

from __future__ import annotations

import hashlib
import hmac
import json
import logging
import time
from collections.abc import Callable

from core.gatekeeper import forward_signature
from core.gatekeeper.replay import ReplayCache as ReplayCache

logger = logging.getLogger("hermes_smd.webhook_gate")

TIMESTAMP_TOLERANCE_SECONDS = 300

V2_SIGNATURE_HEADER = "x-webhook-signature-v2"
V2_TIMESTAMP_HEADER = "x-webhook-timestamp"


class WebhookVerificationError(Exception):
    """The delivery is not genuine; the message says why and carries no secret."""


def _to_bytes(body: object) -> bytes:
    if isinstance(body, str):
        return body.encode("utf-8")
    if not isinstance(body, bytes):
        raise WebhookVerificationError("raw body must be bytes or str")
    return body


def _check_fresh(timestamp: str) -> None:
    try:
        signed_at = float(timestamp)
    except ValueError as exc:
        raise WebhookVerificationError("invalid timestamp header") from exc
    if abs(time.time() - signed_at) > TIMESTAMP_TOLERANCE_SECONDS:
        raise WebhookVerificationError(f"timestamp outside {TIMESTAMP_TOLERANCE_SECONDS}s tolerance window")


def compute_signature(secret: str, raw_body: object, timestamp: str | None = None) -> str:
    """The generic scheme's hex HMAC-SHA256: of ``<timestamp>.<body>``, or of the body alone without a timestamp."""
    body = _to_bytes(raw_body)
    signed = f"{timestamp}.".encode() + body if timestamp else body
    return hmac.new(secret.encode("utf-8"), signed, hashlib.sha256).hexdigest()


def verify_signature(
    *, secret: str | None, raw_body: object, signature: str | None, timestamp: str | None = None
) -> None:
    """Raise unless the generic scheme verifies. ``signature`` is a hex digest, with or without ``sha256=``."""
    if not secret:
        raise WebhookVerificationError("no signing secret configured")
    if not signature:
        raise WebhookVerificationError("missing signature header")
    if timestamp is not None:
        _check_fresh(timestamp)
    provided = signature.strip().lower().removeprefix("sha256=")
    if not hmac.compare_digest(compute_signature(secret, raw_body, timestamp), provided):
        raise WebhookVerificationError("signature mismatch")


def verify_standard_signature(
    *, secret: str | None, raw_body: object, msg_id: str, timestamp: str, signature: str
) -> None:
    """Raise unless Standard Webhooks verifies: one of the space-separated ``v1,<signature>`` entries matches."""
    if not secret:
        raise WebhookVerificationError("no signing secret configured")
    if not (msg_id and timestamp and signature):
        raise WebhookVerificationError("missing webhook-id, webhook-timestamp or webhook-signature")
    _check_fresh(timestamp)
    try:
        expected = forward_signature.expected_signature(secret, msg_id, timestamp, _to_bytes(raw_body))
    except ValueError as exc:
        raise WebhookVerificationError(str(exc)) from exc
    for entry in signature.split():
        version, _, value = entry.partition(",")
        if version == "v1" and hmac.compare_digest(value, expected):
            return
    raise WebhookVerificationError("signature mismatch")


def verify_headers(*, secret: str | None, raw_body: object, header: Callable[[str], str]) -> None:
    """Raise unless the delivery verifies under the scheme Hermes' adapter would pick for its headers. The generic
    scheme's timestamp is required here: a missing one is ``""``, refused as invalid."""
    signature = header(forward_signature.SIGNATURE_HEADER)
    if signature:
        verify_standard_signature(
            secret=secret,
            raw_body=raw_body,
            msg_id=header(forward_signature.ID_HEADER),
            timestamp=header(forward_signature.TIMESTAMP_HEADER),
            signature=signature,
        )
        return
    verify_signature(
        secret=secret,
        raw_body=raw_body,
        signature=header(V2_SIGNATURE_HEADER),
        timestamp=header(V2_TIMESTAMP_HEADER),
    )


def stamp_source(body: bytes, route: str, event_id: str = "") -> bytes:
    """Write what the gate has settled about a delivery into its body, which is all the router gets to read.

    ``source`` is the route it was verified on, whatever the body said; a vendor's own ``source`` is kept as
    ``origin_source``. ``event_type`` comes from ``type`` or ``event`` where the vendor names it so. ``event_id`` is
    the vendor's id for the delivery, where the body carries none. Done before the hop is signed, so what is signed is
    what is sent. A body that is not a JSON object goes on unchanged and matches no trigger."""
    try:
        payload = json.loads(body)
    except (ValueError, RecursionError):
        return body
    if not isinstance(payload, dict):
        return body
    before = dict(payload)
    vendors_own = payload.get("source")
    if vendors_own != route:
        if isinstance(vendors_own, str) and vendors_own:
            payload.setdefault("origin_source", vendors_own)
        payload["source"] = route
    if not payload.get("event_type"):
        named = next((v for v in (payload.get("type"), payload.get("event")) if isinstance(v, str) and v), None)
        if named:
            payload["event_type"] = named
    if event_id and not payload.get("event_id"):
        payload["event_id"] = event_id
    logger.info("gate: stamped route=%s event_type=%r", route, payload.get("event_type"))
    return body if payload == before else json.dumps(payload, separators=(",", ":")).encode("utf-8")
