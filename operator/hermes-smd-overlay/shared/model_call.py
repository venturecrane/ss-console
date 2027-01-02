"""One Anthropic Messages call with no tools.

WHO CALLS IT. The sealed web reader (``shared/sealed_reader.py``) and the reply
reader (``shared/reply_reader.py``), both in the gateway.

WHAT IT OWNS. The request headers, the one POST, the response text and the
fractional cost of a response. The KEY is always passed in; nothing here reads
one from the environment.

THE TRANSPORT is a parameter. The sealed reader passes ``safe_fetch``'s own
(address checks on every hop, one deadline); the reply reader uses
``https_post`` below, which reaches one fixed host and nothing else. It follows
NO redirect: ``urlopen``'s default handler would follow a 30x to any host with
the ``x-api-key`` header copied onto the new request, and the Messages API
never answers a POST with one, so any redirect is refused before a byte goes to
the new location (``shared/same_origin_redirects.py`` states the rule; this
fixed-host POST takes its strictest form, no redirect at all).
"""

from __future__ import annotations

import json
import time
import urllib.error
import urllib.request
from collections.abc import Callable
from http.client import HTTPMessage
from pathlib import Path
from typing import IO, Any

API_HOST = "api.anthropic.com"
API_PATH = "/v1/messages"
API_VERSION = "2023-06-01"
KEY_ENV = "ANTHROPIC_API_KEY"
#: The overlay's pricing table, beside this file in the gateway's install.
PRICING_FILE = "anthropic_pricing.json"
MAX_RESPONSE_BYTES = 1_000_000

Post = Callable[[str, str, str, dict, bytes, float], Any]


class ModelCallError(RuntimeError):
    """The call could not be made, or its answer could not be read. The text is
    ours (a status code or a class name), never the vendor's body."""


class _RefuseRedirects(urllib.request.HTTPRedirectHandler):
    """Every 30x is an error: the key stays on the one host it was sent to."""

    def redirect_request(
        self,
        req: urllib.request.Request,
        fp: IO[bytes],
        code: int,
        msg: str,
        headers: HTTPMessage,
        newurl: str,
    ) -> urllib.request.Request | None:
        raise urllib.error.HTTPError(
            req.full_url,
            code,
            "redirect refused (the model key stays on the Messages API host)",
            headers,
            fp,
        )


#: The one opener ``https_post`` sends through (a test may replace it).
OPENER = urllib.request.build_opener(_RefuseRedirects)


def request_headers(key: str) -> dict[str, str]:
    return {"content-type": "application/json", "anthropic-version": API_VERSION, "x-api-key": key}


def https_post(
    host: str, method: str, path: str, headers: dict, body: bytes, deadline: float
) -> dict[str, Any]:
    """One HTTPS request to ``API_HOST`` only, inside ``deadline`` (monotonic)."""
    if host != API_HOST or not path.startswith("/v1/"):
        raise ModelCallError("refusing a request to any host but the Messages API")
    remaining = deadline - time.monotonic()
    if remaining <= 0:
        raise ModelCallError("deadline passed before the call")
    request = urllib.request.Request(
        f"https://{API_HOST}{path}", data=body, method=method, headers=headers
    )
    try:
        # The URL is the fixed Messages API host, checked above.
        # nosemgrep: python.lang.security.audit.dynamic-urllib-use-detected.dynamic-urllib-use-detected
        with OPENER.open(request, timeout=remaining) as response:
            raw = response.read(MAX_RESPONSE_BYTES + 1)
    except urllib.error.HTTPError as exc:
        raise ModelCallError(f"model call failed: HTTP {exc.code}") from exc
    except OSError as exc:
        raise ModelCallError(f"model call failed: {type(exc).__name__}") from exc
    if len(raw) > MAX_RESPONSE_BYTES:
        raise ModelCallError("model answer too large")
    try:
        parsed = json.loads(raw.decode("utf-8"))
    except ValueError as exc:
        raise ModelCallError("model answer is not JSON") from exc
    if not isinstance(parsed, dict):
        raise ModelCallError("model answer is not an object")
    return parsed


def call(
    request: dict[str, Any], *, key: str, deadline: float, post: Post | None = None
) -> dict[str, Any]:
    """POST one Messages request. ``request`` must carry no ``tools`` key."""
    if not key:
        raise ModelCallError("no model key")
    if "tools" in request:
        raise ModelCallError("a no-tools call may not carry tools")
    send = post or https_post
    body = json.dumps(request).encode("utf-8")
    return send(API_HOST, "POST", API_PATH, request_headers(key), body, deadline)


def response_text(response: dict[str, Any]) -> str:
    parts = []
    for block in (response or {}).get("content") or []:
        if isinstance(block, dict) and block.get("type") == "text":
            parts.append(str(block.get("text") or ""))
    return "".join(parts)


def usage_cents(response: dict[str, Any], rates: dict[str, Any]) -> float:
    """The response's cost in cents, unrounded (``rates``: cents per million)."""
    usage = (response or {}).get("usage") or {}
    in_tok = int(usage.get("input_tokens") or 0)
    out_tok = int(usage.get("output_tokens") or 0)
    return (
        in_tok * float(rates["input_per_million_cents"])
        + out_tok * float(rates["output_per_million_cents"])
    ) / 1_000_000


def pricing_table(path: Path | None = None) -> dict[str, Any]:
    """The models table of the pricing file (cents per million tokens)."""
    found = path or Path(__file__).with_name(PRICING_FILE)
    models = json.loads(found.read_text(encoding="utf-8")).get("models")
    return models if isinstance(models, dict) else {}


__all__ = [
    "API_HOST",
    "API_PATH",
    "API_VERSION",
    "KEY_ENV",
    "ModelCallError",
    "call",
    "https_post",
    "pricing_table",
    "request_headers",
    "response_text",
    "usage_cents",
]
