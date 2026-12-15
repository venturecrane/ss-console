"""A route secret that cannot sign the forward hop answers 503, never a drop.

``shared.forward_signature.signing_key`` refuses a ``whsec_`` value that is not
strict base64 (Hermes' adapter refuses every signature under it). The gate's own
Svix check decodes leniently, so such a secret passes vendor verification and
used to raise at the re-sign, outside any try: the handler thread died, the
vendor got no HTTP answer, and Svix retried until it dropped the email. Each
door now answers 503 (the vendor retries), and the gate names such a secret at
boot.

These run the gate's real handler on a real socket, because what the vendor
sees on the wire (a status line, or a closed connection) is the property.
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import http.client
import json
import threading
import time
from collections.abc import Iterator
from http.server import ThreadingHTTPServer

import pytest

import webhook_gate as gate
from shared import forward_signature

_KEY = b"a-key-the-vendor-signs-with"
# Valid base64 with one character a lenient decode skips and a strict one refuses.
_B64 = base64.b64encode(_KEY).decode()
_LOOSE = "whsec_" + _B64[:4] + "!" + _B64[4:]


@pytest.fixture
def served(monkeypatch) -> Iterator[int]:
    """The gate's handler on a loopback port, every policy check stubbed open."""
    monkeypatch.setattr(gate, "_INBOUND_GUARD", None)
    monkeypatch.setattr(gate.gate_trigger_exclusions, "live_exclusions", lambda: {})
    monkeypatch.setattr(gate.gate_trigger_throttle, "live_throttles", lambda: {})
    monkeypatch.setattr(gate, "_route_untriggered", lambda route: False)
    monkeypatch.setattr(gate, "_breaker_hard_stopped", lambda: False)
    monkeypatch.setattr(gate.gate_envelope_capture, "capture", lambda **kw: None)
    server = ThreadingHTTPServer(("127.0.0.1", 0), gate._Handler)
    server.handle_error = lambda *a: None  # a dropped request is the observable, not a traceback
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        yield server.server_address[1]
    finally:
        server.shutdown()
        server.server_close()


def _post(port: int, path: str, body: bytes, headers: dict[str, str]) -> int | None:
    """The HTTP status the caller receives, or None when the connection drops."""
    conn = http.client.HTTPConnection("127.0.0.1", port, timeout=10)
    try:
        conn.request("POST", path, body=body, headers=headers)
        return conn.getresponse().status
    except (http.client.RemoteDisconnected, ConnectionResetError, http.client.BadStatusLine):
        return None
    finally:
        conn.close()


def _agentmail_delivery() -> tuple[bytes, dict[str, str]]:
    body = json.dumps({"event_type": "message.received", "message": {"message_id": "m-1"}}).encode()
    ts = str(int(time.time()))
    signed = b"msg_1." + ts.encode() + b"." + body
    sig = base64.b64encode(hmac.new(_KEY, signed, hashlib.sha256).digest()).decode()
    headers = {
        "Content-Type": "application/json",
        "svix-id": "msg_1",
        "svix-timestamp": ts,
        "svix-signature": "v1," + sig,
    }
    return body, headers


def test_the_secret_passes_the_vendor_check_and_cannot_sign_the_hop() -> None:
    # The premise: lenient vendor decode accepts it, the signer refuses it.
    body, headers = _agentmail_delivery()
    ok = gate.verify_svix_signature(
        body, headers["svix-id"], headers["svix-timestamp"], headers["svix-signature"], _LOOSE
    )
    assert ok is True
    with pytest.raises(forward_signature.UnusableSecret):
        forward_signature.signing_key(_LOOSE)


def test_a_vendor_delivery_under_it_answers_503_not_a_drop(served, monkeypatch, caplog) -> None:
    monkeypatch.setenv("WEBHOOK_SECRET_AGENTMAIL", _LOOSE)
    body, headers = _agentmail_delivery()
    with caplog.at_level("ERROR", logger=gate.logger.name):
        assert _post(served, "/webhooks/agentmail", body, headers) == 503
    assert "route agentmail" in caplog.text
    assert _LOOSE not in caplog.text and _B64 not in caplog.text


def test_falsifier_the_same_error_outside_the_try_is_a_dropped_connection(
    served, monkeypatch
) -> None:
    # The shape before the fix: the signing error raised before the forward's
    # try. The probe above must be able to tell that apart from a 503.
    monkeypatch.setenv("WEBHOOK_SECRET_AGENTMAIL", _LOOSE)

    def _raise(*a, **k):
        raise forward_signature.UnusableSecret("whsec_ secret is not strict base64")

    monkeypatch.setattr(gate, "_stamp_source", _raise)
    body, headers = _agentmail_delivery()
    assert _post(served, "/webhooks/agentmail", body, headers) is None


def test_a_handoff_under_it_answers_503(served, monkeypatch) -> None:
    monkeypatch.setenv("WEBHOOK_SECRET_MCP", _LOOSE)
    body = json.dumps({"handoff_id": "medchron-01A", "task": "run deliver mode"}).encode()
    headers = {"Authorization": f"Bearer {_LOOSE}", "Content-Type": "application/json"}
    assert _post(served, f"/webhooks/{gate.HANDOFF_ROUTE}", body, headers) == 503


def test_a_console_turn_under_it_answers_503(served, monkeypatch) -> None:
    monkeypatch.setenv("WEBHOOK_SECRET_MCP", _LOOSE)
    body = json.dumps({"message": "status?", "principal_subject": "user-1"}).encode()
    headers = {"Authorization": f"Bearer {_LOOSE}", "Content-Type": "application/json"}
    assert _post(served, "/mcp/turn", body, headers) == 503


def test_a_tools_call_under_it_answers_503_with_a_json_rpc_error(monkeypatch) -> None:
    monkeypatch.setenv("WEBHOOK_SECRET_MCP", _LOOSE)
    req = {
        "jsonrpc": "2.0",
        "id": 7,
        "method": "tools/call",
        "params": {"name": gate.ASK_TOOL_NAME, "arguments": {"message": "status?"}},
    }
    status, body = gate._mcp_dispatch(req, principal_subject="user-1")
    assert status == 503
    assert body is not None and body["id"] == 7 and "error" in body


def test_boot_names_each_unusable_route_secret_and_never_its_value() -> None:
    env = {
        "WEBHOOK_SECRET_AGENTMAIL": _LOOSE,
        "WEBHOOK_SECRET_HANDOFF": "whsec_" + base64.b64encode(b"\x00\x00").decode(),
        "WEBHOOK_SECRET_SMOKEBALL": "raw-bytes-secret",
        "WEBHOOK_SECRET_MCP": "whsec_" + _B64,
        "WEBHOOK_SECRET_EMPTY": "",
        "OTHER": _LOOSE,
    }
    names = forward_signature.unusable_route_secrets(env)
    assert names == ["WEBHOOK_SECRET_AGENTMAIL", "WEBHOOK_SECRET_HANDOFF"]
    assert all(_B64 not in n for n in names)


def test_boot_logs_the_unusable_secret_beside_the_self_checks(monkeypatch, caplog) -> None:
    # main() up to the listener: stop it there, after the boot checks have run.
    monkeypatch.setenv("WEBHOOK_SECRET_AGENTMAIL", _LOOSE)
    monkeypatch.setattr(gate.sentry_init, "init_sentry", lambda *_a: None)

    class _Stop(Exception):
        pass

    def _no_listener(*_a, **_k):
        raise _Stop

    monkeypatch.setattr(gate, "ThreadingHTTPServer", _no_listener)
    with caplog.at_level("CRITICAL", logger=gate.logger.name), pytest.raises(_Stop):
        gate.main()
    assert "WEBHOOK_SECRET_AGENTMAIL cannot sign the forward hop" in caplog.text
    assert _LOOSE not in caplog.text
