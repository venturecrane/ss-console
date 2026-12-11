"""shared/forward_signature: the forward hop signs Standard Webhooks.

From Hermes v1.0.1 the webhook adapter keys an authenticated delivery on what
its signature covers (``gateway/platforms/webhook.py`` ``_delivery_id``). Under
the generic HMAC V2 the hop used before, that was the signed timestamp and
body, so a retried forward re-signed at a later second was a NEW delivery.
Standard Webhooks signs the id, and the adapter keys on it.

The adapter-facing tests run the pinned Hermes source's own functions
(``HERMES_AGENT_SRC``, the overlay CI job checks it out at the Dockerfile's
sha), never a re-implementation of them.
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import importlib.util
import os
import sys
import time
from pathlib import Path
from types import ModuleType, SimpleNamespace

import pytest

from shared import forward_signature
from tests.guard_needs import HERMES_PROVIDE, require

SECRET = "route-secret"
BODY = b'{"source":"handoff","task":"x"}'
# A Svix-style secret: base64 of the key after the prefix (AgentMail's route
# secret has this shape, and the gate re-signs the hop with it).
WHSEC_KEY = b"\x01\x02smd-test-key-bytes\xfe"
WHSEC = "whsec_" + base64.b64encode(WHSEC_KEY).decode()


def _router_verify() -> ModuleType:
    root = Path(__file__).parent.parent
    path = root / "plugins" / "hermes-smd-webhook-router" / "verify.py"
    spec = importlib.util.spec_from_file_location("router_verify_for_forward_test", path)
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = mod
    spec.loader.exec_module(mod)
    return mod


class _Headers(dict):
    """Case-insensitive, as aiohttp's request headers are."""

    def __init__(self, items: dict[str, str]) -> None:
        super().__init__({k.lower(): v for k, v in items.items()})

    def get(self, key, default=None):  # type: ignore[override]
        return super().get(key.lower(), default)

    def __getitem__(self, key):  # type: ignore[override]
        return super().__getitem__(key.lower())

    def __contains__(self, key) -> bool:  # type: ignore[override]
        return super().__contains__(key.lower())


@pytest.fixture
def adapter(monkeypatch: pytest.MonkeyPatch) -> ModuleType:
    """The pinned Hermes webhook adapter module."""
    src = os.environ.get("HERMES_AGENT_SRC")
    if src:
        monkeypatch.syspath_prepend(src)
    try:
        from gateway.platforms import webhook as module
    except ImportError:
        module = None
    require(module, "Hermes core (gateway.platforms.webhook) is not importable", HERMES_PROVIDE)
    assert module is not None
    return module


def _admit(adapter: ModuleType, headers: dict[str, str], body: bytes, secret: str):
    """What the adapter decides for one request on an unpinned generic route:
    ``(family, delivery_id)``, the family None when it refuses the signature."""
    request = SimpleNamespace(headers=_Headers(headers), match_info={"route_name": "handoff"})
    shim = SimpleNamespace(_v1_signature_warned=set())
    family = adapter.WebhookAdapter._validate_signature(shim, request, body, secret, None)
    if family is None:
        return None, None
    return family, adapter._delivery_id(family, request.headers, body)


# ---- the header set ---------------------------------------------------------


def test_forward_headers_are_standard_webhooks_only() -> None:
    headers = forward_signature.forward_headers(BODY, SECRET, request_id="evt-1", now=1_757_950_000)
    assert set(headers) == {"Content-Type", "webhook-id", "webhook-timestamp", "webhook-signature"}
    assert headers["webhook-id"] == "evt-1"
    assert headers["webhook-timestamp"] == "1757950000"
    signed = b"evt-1.1757950000." + BODY
    digest = hmac.new(SECRET.encode(), signed, hashlib.sha256).digest()
    assert headers["webhook-signature"] == "v1," + base64.b64encode(digest).decode()


def test_content_type_passes_through_for_vendor_routes() -> None:
    headers = forward_signature.forward_headers(
        BODY, SECRET, request_id="r", content_type="text/plain"
    )
    assert headers["Content-Type"] == "text/plain"


def test_an_empty_request_id_gets_a_fresh_one_and_signing_needs_one() -> None:
    headers = forward_signature.forward_headers(BODY, SECRET, request_id="")
    assert len(headers["webhook-id"]) == 32
    with pytest.raises(ValueError):
        forward_signature.sign_forward(BODY, SECRET, request_id="")


# ---- the key rule -----------------------------------------------------------


def test_a_whsec_secret_signs_with_its_decoded_key_and_a_raw_one_with_its_bytes() -> None:
    assert forward_signature.signing_key(WHSEC) == WHSEC_KEY
    assert forward_signature.signing_key(SECRET) == SECRET.encode()
    ts, sig = forward_signature.sign_forward(BODY, WHSEC, request_id="evt-1", now=1_757_950_000)
    signed = b"evt-1." + ts.encode() + b"." + BODY
    assert (
        sig
        == "v1," + base64.b64encode(hmac.new(WHSEC_KEY, signed, hashlib.sha256).digest()).decode()
    )


def test_a_malformed_whsec_secret_is_refused() -> None:
    with pytest.raises(ValueError):
        forward_signature.signing_key("whsec_***not-base64***")


# ---- against the pinned Hermes adapter --------------------------------------


@pytest.mark.parametrize("secret", [SECRET, WHSEC], ids=["raw", "whsec"])
def test_a_forward_verifies_under_the_adapters_own_check(adapter, secret) -> None:
    headers = forward_signature.forward_headers(BODY, secret, request_id="medchron-01A")
    family, delivery_id = _admit(adapter, headers, BODY, secret)
    assert family == "standard"
    assert delivery_id == "medchron-01A"


def test_a_retry_re_signed_later_is_the_same_delivery(adapter) -> None:
    now = time.time()
    first = forward_signature.forward_headers(BODY, SECRET, request_id="evt-7", now=now)
    retry = forward_signature.forward_headers(BODY, SECRET, request_id="evt-7", now=now + 60)
    assert first["webhook-signature"] != retry["webhook-signature"]
    assert _admit(adapter, first, BODY, SECRET) == _admit(adapter, retry, BODY, SECRET)


def test_the_v2_form_the_hop_used_before_keys_a_retry_as_new(adapter) -> None:
    # The regression this module answers: under V2 the adapter ignores
    # X-Request-ID and keys on the signed timestamp, so a re-signed retry differs.
    def v2(ts: str) -> dict[str, str]:
        sig = hmac.new(SECRET.encode(), ts.encode() + b"." + BODY, hashlib.sha256).hexdigest()
        return {"X-Webhook-Signature-V2": sig, "X-Webhook-Timestamp": ts, "X-Request-ID": "evt-7"}

    now = int(time.time())
    first, retry = (
        _admit(adapter, v2(str(now)), BODY, SECRET),
        _admit(adapter, v2(str(now + 60)), BODY, SECRET),
    )
    assert first[0] == retry[0] == "v2"
    assert first[1] != retry[1]


def test_a_forward_under_another_secret_is_refused(adapter) -> None:
    headers = forward_signature.forward_headers(BODY, "not-the-route-secret", request_id="evt-1")
    assert _admit(adapter, headers, BODY, SECRET) == (None, None)


def test_a_forward_whose_body_changed_is_refused(adapter) -> None:
    headers = forward_signature.forward_headers(BODY, SECRET, request_id="evt-1")
    assert _admit(adapter, headers, BODY + b" ", SECRET) == (None, None)


# ---- the router plugin's header-bearing check -------------------------------


@pytest.mark.parametrize("secret", [SECRET, WHSEC], ids=["raw", "whsec"])
def test_the_router_plugin_verifies_what_the_forwarders_send(secret) -> None:
    verify = _router_verify()
    headers = forward_signature.forward_headers(BODY, secret, request_id="evt-1")
    verify.verify_headers(secret=secret, raw_body=BODY, header=lambda n: headers.get(n, ""))


def test_the_router_plugin_refuses_a_tampered_forward() -> None:
    verify = _router_verify()
    headers = forward_signature.forward_headers(BODY, SECRET, request_id="evt-1")
    headers["webhook-id"] = "evt-2"  # the id is signed: changing it breaks the signature
    with pytest.raises(verify.WebhookVerificationError):
        verify.verify_headers(secret=SECRET, raw_body=BODY, header=lambda n: headers.get(n, ""))


def test_the_router_plugin_still_reads_v2_when_no_standard_header_is_present() -> None:
    verify = _router_verify()
    ts = str(int(time.time()))
    sig = verify.compute_signature(SECRET, BODY, ts)
    headers = {"x-webhook-signature-v2": sig, "x-webhook-timestamp": ts}
    verify.verify_headers(secret=SECRET, raw_body=BODY, header=lambda n: headers.get(n, ""))
    stale = {"x-webhook-signature-v2": sig, "x-webhook-timestamp": ""}
    with pytest.raises(verify.WebhookVerificationError):
        verify.verify_headers(secret=SECRET, raw_body=BODY, header=lambda n: stale.get(n, ""))
