"""The gate: the one door the Operator has to the internet.

Every request comes here first, and nothing reaches the agent that this did not let through. A vendor's delivery is
checked against that vendor's own signature (``admission.py``), may be held back by a pause, the day's count or the
seat's triggers, and is then signed again and posted to Hermes on loopback. The console's requests carry its key.

  POST /webhooks/<vendor>     a vendor's delivery
  POST /webhooks/handoff      work the console hands over, answered once it is accepted
  POST /mcp/turn              one turn of a conversation the console relays, answered with the reply
  POST /sticky-stop/set|clear, /entitlement/set    pause, start again, change how far the Operator may go
  GET, POST /approve          the button in an email asking to send as a colleague
  GET  /health, /runtime/<kind>, /oauth/smokeball/callback

A vendor is told 202 for anything dealt with, held back or not, and 503 where its own retry should bring the delivery
back. A route this seat does not author answers as one that was never heard of.

Standard library only: it starts before, and runs without, anything of Hermes'."""

from __future__ import annotations

import argparse
import hmac
import http.client
import json
import logging
import os
import re
import time
import uuid
from collections.abc import Callable
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any
from urllib.parse import parse_qs, urlsplit

from core.caretaker import caretaker
from core.enforcer.pause import StickyStopLevel
from core.gatekeeper import (
    admission,
    console,
    forward_signature,
    gate_envelope_capture,
    gate_inbound_cap,
    gate_trigger_exclusions,
    gate_trigger_throttle,
    replay,
)
from core.gatekeeper.hop import stamp_source as _stamp_source
from core.gatekeeper.signatures import (
    SMOKEBALL_TIMESTAMP_TOLERANCE_SECONDS,
    SVIX_TIMESTAMP_TOLERANCE_SECONDS,
    smokeball_self_check,
    svix_self_check,
    verify_smokeball_signature,
    verify_svix_signature,
)
from core.recorder import client as record_client
from core.recorder import contract, table

from shared import (
    approve_page,
    capabilities,
    cost_breaker,
    customer_config,
    mcp_result_store,
    mcp_thread_store,
    oauth_callback,
    runtime_read,
    seat_doc,
    sentry_init,
)

logger = logging.getLogger("hermes_smd.webhook_gate")

DEFAULT_GATE_PORT = 8643
# Hermes on this machine. Only the route, a checked slug, ever varies in where a delivery is posted.
GATEWAY_HOST = os.environ.get("WEBHOOK_GATEWAY_HOST", "127.0.0.1")
GATEWAY_PORT = int(os.environ.get("WEBHOOK_GATEWAY_PORT", "8644"))
_MAX_BODY_BYTES = 1_048_576  # Hermes' own limit
_MAX_CLICK_BYTES = 4096

MCP_ROUTE = "mcp"
HANDOFF_ROUTE = "handoff"
ASK_TOOL_NAME = "ask_operator"
# Under what an MCP client waits for a tool, so it is told the turn ran long instead of giving up on us.
_MCP_POLL_TIMEOUT_S = 55.0
_MCP_POLL_INTERVAL_S = 0.25

_ROUTE_RE = re.compile(r"^[a-z0-9][a-z0-9-]{0,31}$")
_RUNTIME_PREFIX = "/runtime/"
_RUNTIME_KIND_RE = re.compile(r"^[a-z_]{1,32}$")
#: The connector a seat must author before its route is served at all.
_ROUTE_CONNECTOR = {"smokeball": "smokeball"}

# Set by main(). Until then nothing is held back for a pause or the day's count, and suppressions are only logged.
_INBOUND_GUARD: gate_inbound_cap.InboundWakeGuard | None = None
_GATE_AUDIT_CLIENT: Any = None
_TRIGGER_THROTTLE = gate_trigger_throttle.TriggerThrottle()

_RETRY = {"error": "gateway unavailable", "retry": True}
_PAUSED = {"error": "operator paused", "detail": "cost breaker hard stop (sticky_stop)"}


# The seat's settings and secrets, read on each request


def _route_secret(route: str) -> str | None:
    return os.environ.get(f"WEBHOOK_SECRET_{route.upper().replace('-', '_')}") or None


def _seat_authors_connector(name: str) -> bool:
    """False only when the live settings read and do not author it. Settings that will not read keep the route: a
    client's delivery must not be lost to one bad read, and the signature is still the wall."""
    doc = seat_doc.live_doc()
    if doc is None:
        logger.warning("gate: live config unreadable; serving %s routes as before", name)
        return True
    return capabilities.authors_connector(doc, name)


def _route_served(route: str) -> bool:
    connector = _ROUTE_CONNECTOR.get(route)
    return connector is None or _seat_authors_connector(connector)


def _route_untriggered(route: str) -> bool:
    """Whether no trigger names this route. Hermes then has no such route, and a forward would only invite the vendor
    to try again. Settings that will not read forward."""
    try:
        triggers = customer_config.CustomerConfig.from_volume()._data.get("webhook_triggers")
    except Exception:  # noqa: BLE001 - a bad read must not lose a delivery
        logger.warning("gate: live config read failed; forwarding %s", route, exc_info=True)
        return False
    return not any(
        isinstance(t, dict) and t.get("source") == route for t in (triggers if isinstance(triggers, list) else [])
    )


def _breaker_hard_stopped() -> bool:
    """Whether the Operator is paused. A level that will not read is not a pause."""
    try:
        return cost_breaker.read_level() == StickyStopLevel.HARD_STOP.value
    except Exception:  # noqa: BLE001 - a level that will not read is not a pause
        return False


# On to Hermes


def _forward(
    route: str, body: bytes, secret: str, *, request_id: str, content_type: str = "application/json"
) -> tuple[int, bytes]:
    """Sign ``body`` and post it to Hermes. Raises when it cannot be signed or Hermes cannot be reached."""
    headers = forward_signature.forward_headers(body, secret, request_id=request_id, content_type=content_type)
    conn = http.client.HTTPConnection(GATEWAY_HOST, GATEWAY_PORT, timeout=30)
    try:
        conn.request("POST", f"/webhooks/{route}", body=body, headers=headers)
        resp = conn.getresponse()
        return resp.status, resp.read()
    finally:
        conn.close()


# A vendor's delivery


def _audit_suppression(*, route: str, request_id: str, reason: str) -> None:
    """The Record's entry for a delivery a trigger held back. It stays held back when the entry cannot be written."""
    logger.info("gate: suppressed %s/%s (%s)", route, request_id, reason)
    if _GATE_AUDIT_CLIENT is None:
        logger.warning("gate: no audit client; the suppression above is only logged")
        return
    metadata = {"gate_trigger_exclusion": True, "reason": reason, "route": route, "request_id": request_id}
    try:
        params = contract.agent_event_params(action_type="WEBHOOK_SUPPRESSED", metadata=metadata)
        # Through the Broker the gate has a verb of its own: the general one takes only the gateway's process.
        append = getattr(_GATE_AUDIT_CLIENT, "execute_suppressed_webhook", None) or _GATE_AUDIT_CLIENT.execute
        append(table.INSERT_SQL, *params)
    except Exception as exc:  # noqa: BLE001 - it stays held back without its entry
        logger.error("gate: suppression entry not written for %s/%s (%s): %s", route, request_id, reason, exc)


def _suppression(route: str, body: bytes) -> str | None:
    """Why the seat's triggers hold this delivery back, or None. The cooldown is asked last: an answer of None opens
    its window."""
    excluded = gate_trigger_exclusions.check_excluded(
        route=route, body=body, exclusions=gate_trigger_exclusions.live_exclusions()
    )
    if excluded is not None:
        return excluded
    if _route_untriggered(route):
        return "untriggered-route"
    return _TRIGGER_THROTTLE.check(route=route, body=body, throttles=gate_trigger_throttle.live_throttles())


def _held_back(route: str, request_id: str, body: bytes) -> dict[str, str] | None:
    """What the vendor is told of a delivery the agent is not woken for, or None to forward it."""
    if _INBOUND_GUARD is not None:
        forward, park_reason = _INBOUND_GUARD.check(route=route, request_id=request_id)
        if not forward:
            return {"parked": str(park_reason)}
    reason = _suppression(route, body)
    if reason is None:
        return None
    _audit_suppression(route=route, request_id=request_id, reason=reason)
    return {"suppressed": reason}


def _vendor_delivery(h: Any) -> None:
    if not h.path.startswith("/webhooks/"):
        h._json(404, {"error": "unknown path"})
        return
    route = h.path[len("/webhooks/") :].strip("/").split("/")[0]
    if not _ROUTE_RE.match(route) or not _route_served(route):
        h._json(404, {"error": "unknown route"})
        return
    secret = _route_secret(route)
    if not secret:
        logger.warning("gate: no secret for route %r; refusing", route)
        h._json(401, {"error": "unconfigured route"})
        return
    body = _read_body(h)
    if body is None:
        return
    if route not in admission.VENDOR_CHECKS:
        logger.warning("gate: no signature check for route %r; refusing", route)
        h._json(401, {"error": "unconfigured route"})
        return
    message = admission.VendorMessage(route, h.headers, body, secret)
    genuine, _sender = admission.admit(message)
    if not genuine:
        # Header names only, never a value: enough to see a vendor change its scheme.
        logger.warning("gate: invalid signature for route %r (headers present: %s)", route, sorted(h.headers.keys()))
        h._json(401, {"error": genuine.refusal})
        return
    _deliver(h, message, genuine.request_id)


def _deliver(h: Any, message: admission.VendorMessage, request_id: str) -> None:
    """Hold back or forward a genuine delivery. It is remembered as handled only once one of the two is done, so the
    vendor's retry of one we could not forward is let in."""
    route = message.route
    gate_envelope_capture.capture(route=route, request_id=request_id, body=message.body)
    held = _held_back(route, request_id, message.body)
    if held is not None:
        message.handled(request_id)
        h._json(202, {"accepted": True, **held})
        return
    stamped = _stamp_source(message.body, route, event_id=request_id)
    try:
        status, answer = _forward(
            route,
            stamped,
            message.secret,
            request_id=request_id,
            content_type=h.headers.get("Content-Type", "application/json"),
        )
    except Exception as exc:  # noqa: BLE001 - Hermes is starting, or the secret cannot sign: the vendor retries
        logger.error("gate: forward on route %s failed: %s", route, exc)
        h._json(503, _RETRY)
        return
    if 200 <= status < 300:
        message.handled(request_id)
    _send(h, status, answer, "application/json")


# The console's requests


def _console_secret(h: Any, *, unset: str, no_bearer: str = "unauthorized", wrong: str = "unauthorized") -> str | None:
    """The console's key when the request carries it. Otherwise answers the request and returns None."""
    secret = os.environ.get("WEBHOOK_SECRET_MCP")
    if not secret:
        # nosemgrep: python.lang.security.audit.logging.logger-credential-leak.python-logger-credential-disclosure - logs the setting's name and a fixed sentence; the value is absent here
        logger.warning("gate: WEBHOOK_SECRET_MCP not set; %s", unset)
        h._json(503, {"error": unset})
        return None
    given = h.headers.get("Authorization", "")
    if not given.startswith("Bearer "):
        h._json(401, {"error": no_bearer})
        return None
    if not hmac.compare_digest(given[len("Bearer ") :], secret):
        h._json(401, {"error": wrong})
        return None
    return secret


def _command(act: Callable[[dict], console.Answer], *, unset: str) -> Callable[[Any], None]:
    """One of the console's commands. Each works while the Operator is paused."""

    def handle(h: Any) -> None:
        if _console_secret(h, unset=unset) is None:
            return
        raw = _read_body(h)
        if raw is None:
            return
        try:
            req = json.loads(raw.decode("utf-8")) if raw else {}
        except Exception:  # noqa: BLE001 - whatever will not parse is the caller's fault
            h._json(400, {"error": "invalid json"})
            return
        h._json(*act(req if isinstance(req, dict) else {}))

    return handle


def _drive_agent_turn(message: str, *, principal_subject: str, thread_id: str | None) -> dict | None:
    """Put one message to the agent and wait for its answer, or None when none came.

    Every call is a delivery of its own, so its id cannot name the conversation. The conversation's own key carries
    who is asking, so nobody reads another person's; its recent turns are written into the prompt. Raises
    ``UnusableSecret`` when the route's secret cannot sign."""
    secret = _route_secret(MCP_ROUTE)
    if not secret:
        logger.warning("mcp: the mcp route has no secret; cannot forward")
        return None
    thread = mcp_thread_store.thread_key(principal_subject, thread_id) if thread_id else None
    correlation_id = uuid.uuid4().hex
    body = json.dumps(
        {
            "source": MCP_ROUTE,
            "event_type": ASK_TOOL_NAME,
            "message": message,
            "history": mcp_thread_store.render(mcp_thread_store.history(thread)) if thread else "",
            "correlation_id": correlation_id,
        },
        separators=(",", ":"),
    ).encode("utf-8")
    try:
        status, _ = _forward(MCP_ROUTE, body, secret, request_id=correlation_id)
    except forward_signature.UnusableSecret:
        raise
    except Exception as exc:  # noqa: BLE001 - Hermes is starting or down
        logger.error("mcp: forward failed: %s", exc)
        return None
    if status not in (200, 202):
        logger.warning("mcp: forward returned %d", status)
        return None
    result = _await_answer(correlation_id)
    if result is not None and thread:
        mcp_thread_store.append(thread, message, _reply_text(result))
    return result


def _await_answer(correlation_id: str) -> dict | None:
    """The answer the agent's process stores under this id."""
    deadline = time.monotonic() + _MCP_POLL_TIMEOUT_S
    while time.monotonic() < deadline:
        result = mcp_result_store.take(correlation_id)
        if result is not None:
            return result
        time.sleep(_MCP_POLL_INTERVAL_S)
    logger.warning("mcp: the turn did not answer in time")
    return None


def _reply_text(result: dict) -> str:
    answer = result.get("answer")
    return answer if isinstance(answer, str) else json.dumps(answer)


def _mcp_turn(req: Any) -> console.Answer:
    """One turn, for the person the console says is asking."""
    if not isinstance(req, dict):
        return 400, {"error": "invalid body"}
    message, subject, thread_id = req.get("message"), req.get("principal_subject"), req.get("thread_id")
    if not isinstance(message, str) or not message.strip():
        return 400, {"error": "message (non-empty string) required"}
    if not isinstance(subject, str) or not subject:
        return 400, {"error": "principal_subject required"}
    if thread_id is not None and not isinstance(thread_id, str):
        return 400, {"error": "thread_id must be a string"}
    try:
        turn = _drive_agent_turn(message, principal_subject=subject, thread_id=thread_id)
    except forward_signature.UnusableSecret:
        logger.error("mcp: the route's secret cannot sign the forward hop")
        return 503, {"error": "operator unavailable", "retry": True}
    if turn is None:
        return 504, {"error": "turn_timeout"}
    return 200, {"reply": _reply_text(turn), "thread_id": thread_id}


def _console_turn(h: Any) -> None:
    if _console_secret(h, unset="mcp turn route not configured") is None:
        return
    if _breaker_hard_stopped():
        h._json(503, _PAUSED)
        return
    raw = _read_body(h)
    if raw is None:
        return
    try:
        req = json.loads(raw)
    except Exception:  # noqa: BLE001 - whatever will not parse is the caller's fault
        h._json(400, {"error": "invalid JSON"})
        return
    h._json(*_mcp_turn(req))


def _handoff(h: Any) -> None:
    """Take work from the console and answer once Hermes has it. Anything but a yes from Hermes is a failure the
    console can see and try again: answered 202, a hand-over that never ran looked like one that had."""
    secret = _console_secret(
        h, unset="handoff route not configured", no_bearer="bearer token required", wrong="invalid bearer"
    )
    if secret is None:
        return
    if _breaker_hard_stopped():
        h._json(503, _PAUSED)
        return
    raw = _read_body(h)
    if raw is None:
        return
    try:
        envelope = json.loads(raw)
    except json.JSONDecodeError:
        h._json(400, {"error": "invalid JSON"})
        return
    named = envelope if isinstance(envelope, dict) else {}
    handoff_id, task = named.get("handoff_id"), named.get("task")
    if not (isinstance(handoff_id, str) and handoff_id and isinstance(task, str) and task):
        h._json(400, {"error": "invalid envelope: handoff_id and task are required"})
        return
    try:
        status, _ = _forward(HANDOFF_ROUTE, _stamp_source(raw, HANDOFF_ROUTE), secret, request_id=handoff_id[:64])
    except Exception as exc:  # noqa: BLE001 - Hermes is starting, or the secret cannot sign
        logger.error("gate: forward on route %s failed: %s", HANDOFF_ROUTE, exc)
        h._json(503, _RETRY)
        return
    if not 200 <= status < 300:
        logger.error("gate: handoff forward returned %d", status)
        h._json(503, {"error": "gateway error", "retry": True})
        return
    h._json(202, {"accepted": True, "handoff_id": handoff_id})


def _approve_click(h: Any) -> None:
    """A press of the button on the approval page. The token is the whole permission, and the Broker reads it."""
    try:
        length = int(h.headers.get("Content-Length") or 0)
    except ValueError:
        length = 0
    raw = h.rfile.read(length).decode("utf-8", "replace") if 0 < length <= _MAX_CLICK_BYTES else ""
    from shared import msgraph_broker  # here, because a seat with no Microsoft mailbox starts without it

    status, page = approve_page.apply_click(approve_page.token_from_query(raw), msgraph_broker.send_as_decide_link)
    h._html(status, page)


def _gone(h: Any) -> None:
    h._json(410, {"error": "gone", "detail": "connect via the console MCP endpoint"})


_POSTS: dict[str, Callable[[Any], None]] = {
    "/approve": _approve_click,
    "/mcp": _gone,
    "/mcp/turn": _console_turn,
    "/sticky-stop/clear": _command(console.clear_stop, unset="clear route not configured"),
    "/sticky-stop/set": _command(console.set_stop, unset="set route not configured"),
    "/entitlement/set": _command(console.set_entitlement, unset="set route not configured"),
    f"/webhooks/{HANDOFF_ROUTE}": _handoff,
}


def _runtime_read(path: str, query: str) -> console.Answer:
    """One page of what the console reads of a running seat."""
    kind = path[len(_RUNTIME_PREFIX) :].strip("/").split("/")[0]
    if not _RUNTIME_KIND_RE.match(kind) or kind not in runtime_read.SUPPORTED_KINDS:
        return 404, {"error": "unknown kind"}
    params = {name: values[0] for name, values in parse_qs(query).items()}
    try:
        if kind == "config":
            return 200, runtime_read.read_config()
        result = runtime_read.read_runtime(
            kind,
            db_path=console.audit_db_path(),
            cursor=params.get("cursor"),
            limit=params.get("limit"),
            table=params.get("table"),
            observations_db_path=console.observations_db_path(),
            agent_state_db_path=console.agent_state_db_path(),
            section=params.get("section"),
        )
    except Exception as exc:  # noqa: BLE001 - the caller learns only that it failed
        logger.error("runtime read: error serving kind %r: %s", kind, exc)
        return 500, {"error": "read failed"}
    unknown = result.get("error") in ("unknown table", "unknown section")
    return (400, {"error": result["error"]}) if unknown else (200, result)


# The server


def _read_body(h: Any) -> bytes | None:
    """The request's body, or None once it has been answered as too large."""
    length = int(h.headers.get("Content-Length") or 0)
    if length > _MAX_BODY_BYTES:
        h._json(413, {"error": "payload too large"})
        return None
    return h.rfile.read(length) if length else b""


def _send(h: Any, status: int, data: bytes, content_type: str, *, no_store: bool = False) -> None:
    h.send_response(status)
    h.send_header("Content-Type", content_type)
    if no_store:
        h.send_header("Cache-Control", "no-store")
    h.send_header("Content-Length", str(len(data)))
    h.end_headers()
    h.wfile.write(data)


class _Handler(BaseHTTPRequestHandler):
    server_version = "hermes-smd-webhook-gate/1.0"
    _handle_handoff = _handoff

    def log_message(self, fmt: str, *args) -> None:
        logger.info("gate %s - " + fmt, self.address_string(), *args)

    def _json(self, status: int, obj: dict) -> None:
        _send(self, status, json.dumps(obj).encode(), "application/json")

    def _html(self, status: int, page: str) -> None:
        _send(self, status, page.encode(), "text/html; charset=utf-8", no_store=True)

    def do_GET(self) -> None:
        split = urlsplit(self.path)
        path = split.path.rstrip("/")
        if path == "/health":
            self._json(200, {"status": "ok", "platform": "webhook-gate"})
        elif path == "/oauth/smokeball/callback" and _seat_authors_connector("smokeball"):
            # Where Smokeball sends the firm's administrator back. The signed state is the whole permission.
            self._html(*oauth_callback.handle_smokeball_callback(split.query, self.headers.get("Host"), os.environ))
        elif path == "/approve":
            # Only ever shows the page. Mail scanners follow links, and one must not press the button.
            self._html(*approve_page.confirm_page(approve_page.token_from_query(split.query)))
        elif split.path.startswith(_RUNTIME_PREFIX):
            self._handle_runtime(split.path, split.query)
        else:
            self._json(404, {"error": "not found"})

    def _handle_runtime(self, path: str, query: str) -> None:
        """The console's reads, under a key of their own. A refusal never says which check failed. The seat's name is
        under either variable: only the agent's process is always given the first."""
        allowed = runtime_read.verify_runtime_auth(
            self.headers.get("Authorization"),
            self.headers.get("X-Tenant-Slug"),
            key=os.environ.get("OPERATOR_RUNTIME_READ_KEY"),
            own_slug=_own_slug(),
        )
        if not allowed:
            logger.warning("runtime read: unauthorized from %s", self.address_string())
        status, answer = _runtime_read(path, query) if allowed else (401, {"error": "unauthorized"})
        _send(self, status, json.dumps(answer).encode(), "application/json", no_store=True)

    def do_POST(self) -> None:
        _POSTS.get(urlsplit(self.path).path.rstrip("/"), _vendor_delivery)(self)


def _own_slug() -> str | None:
    return os.environ.get("SMD_CUSTOMER_SLUG") or os.environ.get("CUSTOMER_SLUG")


def _start_mail_poller() -> None:
    """Microsoft 365 mail comes by asking, not by delivery. The poller posts each email to the same Hermes route
    family this gate does; on a seat without that mailbox it does not start."""
    try:
        from shared.msgraph_poller import poller_from_env

        poller_from_env(audit_db_path_fn=console.audit_db_path).start()
    except Exception as exc:  # noqa: BLE001 - the gate serves without it
        logger.warning("gate: msgraph poller launch failed: %s", exc)


def _arm_guard() -> None:
    global _INBOUND_GUARD, _GATE_AUDIT_CLIENT
    try:
        _GATE_AUDIT_CLIENT = record_client.audit_client_from_env(customer_slug=_own_slug())
    except Exception as exc:  # noqa: BLE001 - it still parks, and logs instead
        logger.warning("gate: no audit client; what is held back is only logged: %s", exc)
        _GATE_AUDIT_CLIENT = None
    _INBOUND_GUARD = gate_inbound_cap.InboundWakeGuard(
        cap_resolver=gate_inbound_cap.default_cap_resolver, audit_client=_GATE_AUDIT_CLIENT
    )
    logger.info("gate: inbound wake guard armed")


def main() -> int:
    logging.basicConfig(
        level=os.environ.get("WEBHOOK_GATE_LOG_LEVEL", "INFO"),
        format="%(asctime)s %(levelname)s %(name)s %(message)s",
    )
    sentry_init.init_sentry("gate")
    port = int(os.environ.get("WEBHOOK_GATE_PORT", DEFAULT_GATE_PORT))
    # A gate that cannot verify a good signature must fail to start, not refuse every delivery.
    if not svix_self_check() or not smokeball_self_check():
        raise AssertionError("webhook-gate signature self-check failed")
    for name in forward_signature.unusable_route_secrets(os.environ):
        logger.critical("gate: %s cannot sign the forward hop; its route answers 503", name)
    httpd = ThreadingHTTPServer(("0.0.0.0", port), _Handler)
    logger.info("webhook-gate listening on 0.0.0.0:%d -> %s:%d", port, GATEWAY_HOST, GATEWAY_PORT)
    caretaker.report(console.audit_db_path)
    _start_mail_poller()
    _arm_guard()
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        httpd.server_close()
    return 0


# Names the gate's own tests and the settings answer key read it by.
_audit_db_path = console.audit_db_path
_sticky_stop_clear = console.clear_stop
_sticky_stop_set = console.set_stop
_entitlement_set = console.set_entitlement
_message_id = admission.message_id
_smokeball_route_verify = admission.smokeball_check
_VERIFIERS = admission.VENDOR_CHECKS
_replay_seen = replay.HANDLED.expiry
_replay_seen_recently = replay.HANDLED.seen
_replay_record = replay.HANDLED.record
_REPLAY_TTL_SECONDS = replay.HANDLED_TTL_SECONDS

__all__ = [
    "SMOKEBALL_TIMESTAMP_TOLERANCE_SECONDS",
    "SVIX_TIMESTAMP_TOLERANCE_SECONDS",
    "main",
    "smokeball_self_check",
    "svix_self_check",
    "verify_smokeball_signature",
    "verify_svix_signature",
]


if __name__ == "__main__":
    argparse.ArgumentParser(description="The gate: serves until stopped, and takes no argument.").parse_args()
    raise SystemExit(main())
