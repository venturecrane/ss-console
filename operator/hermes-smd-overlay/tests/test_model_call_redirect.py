"""shared/model_call.py follows no redirect: the seat's model key stays on the
Messages API host.

``urlopen``'s default redirect handler follows a 302 to any host and copies the
request's non-content headers, ``x-api-key`` included, onto the new request.
These tests run the REAL ``https_post`` and the real urllib machinery against
two loopback servers: the first stands in for the Messages API and answers 302
to the second, which records whatever reaches it. Nothing leaves this machine.
"""

from __future__ import annotations

import http.server
import threading
import time
import urllib.request
from collections.abc import Iterator

import pytest

from shared import model_call

_PROXY_ENV = ("http_proxy", "HTTP_PROXY", "https_proxy", "HTTPS_PROXY", "all_proxy", "ALL_PROXY")


class _Quiet(http.server.BaseHTTPRequestHandler):
    def log_message(self, *_args: object) -> None:
        pass


class _Loopback:
    """A bouncer that answers 302 to a second server, and that second server."""

    def __init__(self, status: int) -> None:
        self.reached: list[dict[str, str]] = []
        reached = self.reached

        class Elsewhere(_Quiet):
            def _record(self) -> None:
                reached.append({k.lower(): v for k, v in self.headers.items()})
                self.send_response(200)
                self.send_header("content-type", "application/json")
                self.end_headers()
                self.wfile.write(b'{"content": [], "usage": {}}')

            do_GET = _record
            do_POST = _record

        self._elsewhere = http.server.HTTPServer(("127.0.0.1", 0), Elsewhere)
        target = f"http://127.0.0.1:{self._elsewhere.server_address[1]}/elsewhere"

        class Bouncer(_Quiet):
            def do_POST(self) -> None:
                self.rfile.read(int(self.headers.get("content-length") or 0))
                self.send_response(status)
                self.send_header("location", target)
                self.send_header("content-length", "0")
                self.end_headers()

        self._bouncer = http.server.HTTPServer(("127.0.0.1", 0), Bouncer)
        self.origin = f"http://127.0.0.1:{self._bouncer.server_address[1]}"
        for server in (self._elsewhere, self._bouncer):
            threading.Thread(target=server.serve_forever, daemon=True).start()

    def close(self) -> None:
        for server in (self._elsewhere, self._bouncer):
            server.shutdown()
            server.server_close()


@pytest.fixture
def messages_api_redirects(
    request: pytest.FixtureRequest, monkeypatch: pytest.MonkeyPatch
) -> Iterator[_Loopback]:
    """Point the Messages API origin (and only it) at the loopback bouncer."""
    net = _Loopback(request.param)
    api_origin = f"https://{model_call.API_HOST}"
    real_request = urllib.request.Request

    class LoopbackRequest(real_request):  # type: ignore[misc, valid-type]
        def __init__(self, url: str, *args: object, **kwargs: object) -> None:
            if url.startswith(api_origin):
                url = net.origin + url[len(api_origin) :]
            super().__init__(url, *args, **kwargs)  # type: ignore[arg-type]

    monkeypatch.setattr(urllib.request, "Request", LoopbackRequest)
    for name in _PROXY_ENV:
        monkeypatch.delenv(name, raising=False)
    try:
        yield net
    finally:
        net.close()


@pytest.mark.parametrize("messages_api_redirects", [301, 302, 303, 307, 308], indirect=True)
def test_a_redirect_is_refused_and_the_key_never_reaches_the_other_host(
    messages_api_redirects: _Loopback,
) -> None:
    with pytest.raises(model_call.ModelCallError, match=r"HTTP 30\d"):
        model_call.call(
            {"model": "m", "messages": []}, key="sk-stays-home", deadline=time.monotonic() + 5
        )
    assert messages_api_redirects.reached == [], "a redirect was followed off the Messages API host"
