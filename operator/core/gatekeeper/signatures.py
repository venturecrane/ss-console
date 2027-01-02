"""The vendors' own signature schemes, and the gate's check at boot that it can read them.

Each vendor signs its deliveries in its own way, and Hermes knows neither. These functions take the header values
themselves, so they can be tested with the vendors' published examples; which header is which is
``core/gatekeeper/admission.py``'s. A missing field is always a refusal, and so is a signed time further than the
tolerance from now in either direction."""

from __future__ import annotations

import base64
import hashlib
import hmac
import time

SVIX_TIMESTAMP_TOLERANCE_SECONDS = 300
SMOKEBALL_TIMESTAMP_TOLERANCE_SECONDS = 300

# Smokeball's ``Timestamp`` is .NET ticks: 100 ns steps since 0001-01-01 UTC.
_TICKS_PER_SECOND = 10_000_000
_TICKS_EPOCH_OFFSET_SECONDS = 62_135_596_800


def _fresh(timestamp: int, tolerance: int, now: float | None) -> bool:
    return abs((time.time() if now is None else now) - timestamp) <= tolerance


def _svix_signature(key: bytes, svix_id: str, svix_ts: str, body: bytes) -> str:
    signed = svix_id.encode() + b"." + svix_ts.encode() + b"." + body
    return base64.b64encode(hmac.new(key, signed, hashlib.sha256).digest()).decode()


def verify_svix_signature(
    body: bytes,
    svix_id: str,
    svix_ts: str,
    svix_sig_header: str,
    secret: str,
    now: float | None = None,
) -> bool:
    """Svix, which AgentMail delivers by: base64 HMAC-SHA256 of ``<id>.<timestamp>.<body>`` under the key that is
    base64 after ``whsec_``. The header lists ``v1,<signature>`` entries; any one that matches is enough."""
    if not (svix_id and svix_ts and svix_sig_header and secret):
        return False
    try:
        timestamp = int(svix_ts)
        key = base64.b64decode(secret.split("_", 1)[1] if secret.startswith("whsec_") else secret)
    except ValueError:
        return False
    if not _fresh(timestamp, SVIX_TIMESTAMP_TOLERANCE_SECONDS, now):
        return False
    expected = _svix_signature(key, svix_id, svix_ts, body)
    for entry in svix_sig_header.split():
        version, _, signature = entry.partition(",")
        if version == "v1" and signature and hmac.compare_digest(signature, expected):
            return True
    return False


def _smokeball_signature(secret: str, timestamp: str, request_id: str, client_id: str) -> str:
    signed = f"{timestamp}|{request_id}|{client_id}".encode()
    return hmac.new(secret.encode(), signed, hashlib.sha256).hexdigest()


def verify_smokeball_signature(
    body: bytes,  # not covered by the signature, so not read
    timestamp: str,
    request_id: str,
    client_id: str,
    signature_header: str,
    secret: str,
    now: float | None = None,
) -> bool:
    """Smokeball: hex HMAC-SHA256 of ``<Timestamp>|<RequestId>|<ClientId>`` under the subscription key's raw bytes.

    The body is NOT signed, by Smokeball's design: whoever acts on a delivery reads the matter again from Smokeball
    and never trusts what the body says. ``client_id`` is our own API client id, which a delivery never carries."""
    if not (timestamp and request_id and client_id and signature_header and secret):
        return False
    timestamp = timestamp.strip()
    try:
        ticks = int(timestamp)
    except ValueError:
        return False
    signed_at = ticks // _TICKS_PER_SECOND - _TICKS_EPOCH_OFFSET_SECONDS
    if not _fresh(signed_at, SMOKEBALL_TIMESTAMP_TOLERANCE_SECONDS, now):
        return False
    expected = _smokeball_signature(secret, timestamp, request_id, client_id)
    return hmac.compare_digest(signature_header.strip().lower(), expected)


def svix_self_check() -> bool:
    """Whether a delivery signed just now verifies. Run at boot, so a fault in the signing maths stops the gate
    there instead of refusing every real email. The time must be now: a fixed one would be refused as stale."""
    key, timestamp = b"selfcheckkey", str(int(time.time()))
    signature = _svix_signature(key, "id1", timestamp, b"probe")
    secret = "whsec_" + base64.b64encode(key).decode()
    return verify_svix_signature(b"probe", "id1", timestamp, f"v1,{signature}", secret)


def smokeball_self_check() -> bool:
    """The same, for Smokeball's scheme."""
    secret, request_id, client_id = "selfcheckkey", "selfcheck-request", "selfcheckclient"
    timestamp = str((int(time.time()) + _TICKS_EPOCH_OFFSET_SECONDS) * _TICKS_PER_SECOND)
    signature = _smokeball_signature(secret, timestamp, request_id, client_id)
    return verify_smokeball_signature(b"probe", timestamp, request_id, client_id, signature, secret)
