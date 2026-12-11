"""The forward hop's signature: Standard Webhooks (id and timestamp bound).

Every inbound delivery reaches the Hermes webhook adapter on loopback through
one of our own forwarders: the gate (``webhook_gate.py``: the vendor routes,
``/webhooks/handoff``, ``/mcp``), the Graph mail poller
(``shared/msgraph_poller.py``) and its replay tool (``shared/msgraph_replay.py``).

Each signs that hop with the Standard Webhooks scheme, which the adapter
accepts on every generic route (``_SIGNATURE_SCHEMES["generic"]`` is
``{"v2", "standard"}`` in ``gateway/platforms/webhook.py``, at rc.2-v1.0.1 and
at v1.0.1 alike):

* ``webhook-id``: the caller's request id, the delivery's idempotency key;
* ``webhook-timestamp``: unix seconds, checked inside the adapter's 300 s
  replay window;
* ``webhook-signature``: ``"v1," + base64(HMAC-SHA256(key, "<id>.<timestamp>." + body))``.

Why not the generic HMAC V2 (``X-Webhook-Signature-V2`` over
``"<timestamp>.<body>"`` plus ``X-Request-ID``), which the hop used until
Hermes v1.0.1: from v1.0.1 the adapter keys an authenticated delivery on what
its signature covers (``_delivery_id``, ``_SIGNED_DELIVERY_IDS``). For V2 that is
``sha256("<timestamp>.<body>")`` and ``X-Request-ID`` is ignored, so a retried
forward, re-signed with a fresh timestamp, became a NEW delivery: a second turn
for one email or one handoff, and no ``{"status":"duplicate"}`` answer for the
poller and the replay tool to read. Standard Webhooks signs the id itself, so
the adapter keys the delivery on ``webhook-id`` and a re-signed retry is the
same delivery. At rc.2 the adapter picked its key from the first present of
``X-GitHub-Delivery``, ``svix-id``, ``webhook-id``, ``X-Request-ID``
(``_header_delivery_id``), so the key VALUE is the same request id before and
after the upgrade, and a receipt an earlier build committed still matches.

Only the Standard Webhooks headers are sent. The adapter commits a request to
the first signature family present and ``standard`` ranks first; a V2 header
alongside would be dead weight, and ``X-Request-ID`` is read by nothing on our
side (the router plugin reads ``webhook-id``).

The key derivation mirrors the adapter's ``_validate_svix_signature`` exactly:
a secret that starts with ``whsec_`` is base64 of the key, anything else is the
key's raw bytes. The router plugin verifies the same scheme with
:func:`expected_signature` on its header-bearing path.
"""

from __future__ import annotations

import base64
import binascii
import hashlib
import hmac
import time
import uuid

ID_HEADER = "webhook-id"
TIMESTAMP_HEADER = "webhook-timestamp"
SIGNATURE_HEADER = "webhook-signature"

_WHSEC_PREFIX = "whsec_"


def signing_key(secret: str) -> bytes:
    """The HMAC key the adapter derives from *secret*: the base64 decode of what
    follows ``whsec_``, else the secret's raw bytes. A malformed ``whsec_`` value
    raises ``ValueError``: the adapter refuses every signature under it."""
    if secret.startswith(_WHSEC_PREFIX):
        try:
            return base64.b64decode(secret.removeprefix(_WHSEC_PREFIX), validate=True)
        except (binascii.Error, ValueError) as exc:
            raise ValueError("whsec_ secret is not valid base64") from exc
    return secret.encode("utf-8")


def expected_signature(secret: str, msg_id: str, timestamp: str, body: bytes) -> str:
    """The base64 HMAC-SHA256 of ``"<msg_id>.<timestamp>." + body`` (no ``v1,``)."""
    signed = msg_id.encode() + b"." + timestamp.encode() + b"." + body
    digest = hmac.new(signing_key(secret), signed, hashlib.sha256).digest()
    return base64.b64encode(digest).decode()


def sign_forward(
    body: bytes, secret: str, *, request_id: str, now: float | None = None
) -> tuple[str, str]:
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
