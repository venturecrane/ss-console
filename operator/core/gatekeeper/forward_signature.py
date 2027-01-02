"""How our own forwarders sign a delivery for the gateway: Standard Webhooks, under the route's secret.

The gate, the Graph mail poller and its replay tool all post to Hermes on loopback, and Hermes checks each. Three
headers go: ``webhook-id``, the vendor's own id for the delivery; ``webhook-timestamp``, which Hermes holds to its
300-second window; and ``webhook-signature``, ``v1,`` and the base64 HMAC-SHA256 of ``<id>.<timestamp>.<body>``.

The scheme is this one because it signs the id. Hermes knows a delivery by what its signature covers, so a retry
signed again with a new time is still the same delivery and starts no second turn. Under the generic scheme each retry
was a new one."""

from __future__ import annotations

import base64
import binascii
import hashlib
import hmac
import time
import uuid
from collections.abc import Mapping

ID_HEADER = "webhook-id"
TIMESTAMP_HEADER = "webhook-timestamp"
SIGNATURE_HEADER = "webhook-signature"

_WHSEC_PREFIX = "whsec_"
_SECRET_ENV_PREFIX = "WEBHOOK_SECRET_"


class UnusableSecret(ValueError):
    """A route secret the adapter refuses every signature under. The message
    never carries the secret or any part of it."""


def signing_key(secret: str) -> bytes:
    """The HMAC key the adapter derives from *secret*: the base64 decode of what
    follows ``whsec_``, else the secret's raw bytes.

    Raises :class:`UnusableSecret` where the adapter (``_validate_svix_signature``)
    refuses every signature: a ``whsec_`` value that is not strict base64, or one
    that decodes to an empty or all-NUL/whitespace key. The gate's own vendor
    check decodes leniently, so such a secret passes vendor verification and is
    first refused here; a caller answers 503, so the vendor retries rather than
    the delivery being lost to a dropped connection."""
    if not secret.startswith(_WHSEC_PREFIX):
        return secret.encode("utf-8")
    try:
        key = base64.b64decode(secret.removeprefix(_WHSEC_PREFIX), validate=True)
    except (binascii.Error, ValueError):
        raise UnusableSecret("whsec_ secret is not strict base64") from None
    if not key.strip(b"\x00 \t\r\n\x0b\x0c"):
        raise UnusableSecret("whsec_ secret decodes to an empty key")
    return key


def unusable_route_secrets(environ: Mapping[str, str]) -> list[str]:
    """The names (never the values) of the set ``WEBHOOK_SECRET_*`` variables
    that cannot sign a forward: the gate checks them once at boot."""
    names = []
    for name, value in sorted(environ.items()):
        if not (name.startswith(_SECRET_ENV_PREFIX) and value):
            continue
        try:
            signing_key(value)
        except UnusableSecret:
            names.append(name)
    return names


def expected_signature(secret: str, msg_id: str, timestamp: str, body: bytes) -> str:
    """The base64 HMAC-SHA256 of ``"<msg_id>.<timestamp>." + body`` (no ``v1,``)."""
    signed = msg_id.encode() + b"." + timestamp.encode() + b"." + body
    digest = hmac.new(signing_key(secret), signed, hashlib.sha256).digest()
    return base64.b64encode(digest).decode()


def sign_forward(body: bytes, secret: str, *, request_id: str, now: float | None = None) -> tuple[str, str]:
    """Return ``(timestamp, signature)`` for *body* under *request_id*: the unix
    seconds as a decimal string and the ``webhook-signature`` value
    (``"v1,<base64>"``)."""
    if not request_id:
        raise ValueError("a forward needs a request id: it is the signed delivery id")
    timestamp = str(int(time.time() if now is None else now))
    return timestamp, "v1," + expected_signature(secret, request_id, timestamp, body)


def forward_headers(
    body: bytes,
    secret: str,
    *,
    request_id: str,
    content_type: str = "application/json",
    now: float | None = None,
) -> dict[str, str]:
    """The complete header set for one forward to the adapter: content type and
    the three Standard Webhooks headers, ``webhook-id`` = *request_id*.

    An empty *request_id* gets a fresh one, which is what the adapter itself
    does for a delivery with no id header: that forward dedupes against nothing."""
    request_id = request_id or uuid.uuid4().hex
    timestamp, signature = sign_forward(body, secret, request_id=request_id, now=now)
    return {
        "Content-Type": content_type,
        ID_HEADER: request_id,
        TIMESTAMP_HEADER: timestamp,
        SIGNATURE_HEADER: signature,
    }
