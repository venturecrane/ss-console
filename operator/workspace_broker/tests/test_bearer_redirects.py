"""The broker's bearer-carrying transports never follow a redirect off their host.

``urlopen``'s default redirect handler follows a 30x to ANY host and copies the
request's ``Authorization`` header onto the new request. The broker sends the
seat's AgentMail key and its Graph tokens through four call sites
(``agentmail_ops``, ``msgraph_ops``, ``msgraph_reply_files``, ``msgraph_upload``);
each opens through ``same_origin_redirects.open_same_origin`` (a generated copy
of the overlay's ``shared/same_origin_redirects.py``), which refuses any hop
that leaves the request's origin.

Each test drives the real call site and the real urllib machinery against two
loopback servers: the first answers 302 to the second, which records whatever
reaches it. Nothing leaves this machine.
"""

from __future__ import annotations

import http.server
import sys
import threading
import urllib.error
from collections.abc import Callable, Iterator
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from workspace_broker import msgraph_reply_files, msgraph_upload
from workspace_broker.agentmail_ops import AgentMailOps, AgentMailTransportError
from workspace_broker.msgraph_ops import MsGraphOps, MsGraphTransportError

TOKEN = "seat-bearer-must-stay-home"
_PROXY_ENV = ("http_proxy", "HTTP_PROXY", "https_proxy", "HTTPS_PROXY", "all_proxy", "ALL_PROXY")


class _Silent(http.server.BaseHTTPRequestHandler):
    def log_message(self, *_args: object) -> None:
        pass


class _TwoHosts:
    """``origin`` answers every request 302 -> the second host, which records."""

    def __init__(self) -> None:
        self.reached: list[str | None] = []
        reached = self.reached

        class Second(_Silent):
            def _answer(self) -> None:
                reached.append(self.headers.get("Authorization"))
                self.send_response(200)
                self.send_header("content-type", "application/json")
                self.end_headers()
                self.wfile.write(b"{}")

            do_GET = _answer
            do_POST = _answer

        self._second = http.server.HTTPServer(("127.0.0.1", 0), Second)
        target = f"http://127.0.0.1:{self._second.server_address[1]}/taken"

        class First(_Silent):
            def _bounce(self) -> None:
                self.rfile.read(int(self.headers.get("content-length") or 0))
                self.send_response(302)
                self.send_header("location", target)
                self.send_header("content-length", "0")
                self.end_headers()

            do_GET = _bounce
            do_POST = _bounce

        self._first = http.server.HTTPServer(("127.0.0.1", 0), First)
        self.origin = f"http://127.0.0.1:{self._first.server_address[1]}"
        for server in (self._second, self._first):
            threading.Thread(target=server.serve_forever, daemon=True).start()

    def close(self) -> None:
        for server in (self._second, self._first):
            server.shutdown()
            server.server_close()


@pytest.fixture
def hosts(monkeypatch: pytest.MonkeyPatch) -> Iterator[_TwoHosts]:
    for name in _PROXY_ENV:
        monkeypatch.delenv(name, raising=False)
    net = _TwoHosts()
    try:
        yield net
    finally:
        net.close()


def _graph(tmp_path: Path, origin: str, monkeypatch: pytest.MonkeyPatch) -> MsGraphOps:
    ops = MsGraphOps(
        tmp_path / "send.json",
        tmp_path / "customer.yaml",
        read_credential_path=tmp_path / "read.json",
        sleep=lambda _s: None,
    )
    # Constructed on https (the class refuses anything else); pointed at the
    # loopback origin afterwards, with the token mint replaced by a fixed bearer.
    ops._graph_base = origin
    monkeypatch.setattr(ops, "_bearer", lambda *_a, **_k: TOKEN)
    return ops


def _agentmail(tmp_path: Path, origin: str) -> AgentMailOps:
    key = tmp_path / "agentmail.key"
    key.write_text(TOKEN, encoding="utf-8")
    ops = AgentMailOps(key, tmp_path / "customer.yaml", "seat")
    ops._base_url = origin
    return ops


CALLS: dict[str, Callable[[Path, str, pytest.MonkeyPatch], object]] = {
    "agentmail_ops._request": lambda t, o, m: _agentmail(t, o)._request("/v0/inboxes", "GET", None),
    "msgraph_ops._request": lambda t, o, m: _graph(t, o, m)._request("/me/messages", "GET", None),
    "msgraph_reply_files._raw_get": lambda t, o, m: msgraph_reply_files._raw_get(
        _graph(t, o, m), "/me/messages/x/$value"
    ),
    "msgraph_upload._http": lambda t, o, m: msgraph_upload._http(
        _graph(t, o, m), "GET", o + "/me/messages", role="send"
    ),
}


@pytest.mark.parametrize("site", sorted(CALLS))
def test_a_redirect_off_the_host_is_refused_and_the_bearer_stays_home(
    site: str, hosts: _TwoHosts, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # Each site wraps the refusal in its own error class; checked below.
    with pytest.raises(Exception) as refused:
        CALLS[site](tmp_path, hosts.origin, monkeypatch)
    assert hosts.reached == [], f"{site} followed the redirect: the bearer reached the second host"
    assert isinstance(
        refused.value,
        (AgentMailTransportError, MsGraphTransportError, msgraph_upload._HttpFailure, urllib.error.HTTPError),
    ), f"{site} failed for another reason: {refused.value!r}"
