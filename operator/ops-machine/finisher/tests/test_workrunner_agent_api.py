"""The walled wrapper's direct call (``workrunner-agent --api``): one Messages API request on the client's own key,
made as root so the driver never holds the key, to the one host, for the five ops only, with no tools and no
redirect; an answer holding the key is never printed; and none at all where the Machine has no client key.

The wrapper runs as root on a workspace; here its root check is stood in for and its HTTPS opener captures the
request instead of sending it. Every value is a test string; no model is called.
"""

from __future__ import annotations

import importlib.machinery
import importlib.util
import io
import json
import os
import pwd
import signal
import sys
import time
import urllib.error
from pathlib import Path
from types import ModuleType
from typing import Any

import pytest

AGENT = Path(__file__).resolve().parents[2] / "bin" / "workrunner-agent"
KEY = "sk-ant-api03-test-direct-key-0123456789"


def _module() -> ModuleType:
    loader = importlib.machinery.SourceFileLoader("workrunner_agent_api", str(AGENT))
    spec = importlib.util.spec_from_loader("workrunner_agent_api", loader)
    assert spec is not None
    module = importlib.util.module_from_spec(spec)
    loader.exec_module(module)
    return module


class Opener:
    def __init__(self, answer: bytes = b"", fail: Exception | None = None) -> None:
        self.answer, self.fail, self.sent = answer, fail, []
        self.timeouts: list[float] = []

    def open(self, request: Any, timeout: float) -> Any:
        self.sent.append(request)
        self.timeouts.append(timeout)
        if self.fail is not None:
            raise self.fail
        return io.BytesIO(self.answer)


@pytest.fixture
def wall(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> dict[str, Any]:
    agent = _module()
    home = tmp_path / "home-ops"
    home.mkdir()
    (home / ".ops-secrets").write_text(f"export OPS_SEAT_APP=seat-x\nexport ANTHROPIC_API_KEY={KEY}\n")
    me = pwd.getpwuid(os.getuid())
    monkeypatch.setattr(agent, "OPS_USER", me.pw_name)
    monkeypatch.setattr(agent, "SECRETS", str(home / ".ops-secrets"))
    monkeypatch.setattr(agent, "WORKSPACE_MARKER", str(tmp_path / "no-marker"))
    monkeypatch.setattr(agent.os, "geteuid", lambda: 0)
    opener = Opener(b'{"type": "message", "content": [{"type": "text", "text": "{}"}]}')
    monkeypatch.setattr(agent.urllib.request, "build_opener", lambda *_h: opener)
    return {"agent": agent, "opener": opener, "home": home}


def _main(wall: dict[str, Any], monkeypatch: Any, capsys: Any, body: bytes, *argv: str) -> tuple[int, str]:
    monkeypatch.setattr(sys, "stdin", io.TextIOWrapper(io.BytesIO(body)))
    rc = wall["agent"].main(list(argv))
    return rc, capsys.readouterr().out


BODY = json.dumps({"model": "m", "max_tokens": 10, "system": "s", "messages": []}).encode()


def test_a_direct_call_goes_to_the_messages_api_on_the_client_key_and_prints_its_answer(
    wall: dict[str, Any], monkeypatch: Any, capsys: Any
) -> None:
    rc, out = _main(wall, monkeypatch, capsys, BODY, "--api", "messages")
    assert rc == 0 and json.loads(out)["type"] == "message"
    (sent,) = wall["opener"].sent
    assert sent.full_url == "https://api.anthropic.com/v1/messages" and sent.get_method() == "POST"
    assert sent.get_header("X-api-key") == KEY and sent.data == BODY
    rc, _out = _main(wall, monkeypatch, capsys, b"", "--api", "batch-results", "msgbatch_abc123")
    assert rc == 0 and wall["opener"].sent[-1].full_url.endswith("/v1/messages/batches/msgbatch_abc123/results")
    assert _main(wall, monkeypatch, capsys, b"", "--api-ready")[0] == 0


@pytest.mark.parametrize(
    "body,argv",
    [
        (json.dumps({"model": "m", "messages": [], "tools": [{"name": "x"}]}).encode(), ["messages"]),
        (json.dumps({"requests": [{"custom_id": "c", "params": {"tools": []}}]}).encode(), ["batch-create"]),
        (b"not json", ["messages"]),
        (b"", ["batch-get", "../../v1/files"]),
        (b"", ["batch-get"]),
        (BODY, ["messages", "msgbatch_abc"]),
        (BODY, ["files"]),
    ],
    ids=["tools", "batch tools", "not json", "a path for an id", "no id", "an id where none is", "another op"],
)
def test_anything_but_a_no_tools_request_to_one_of_the_five_ops_is_refused(
    wall: dict[str, Any], monkeypatch: Any, capsys: Any, body: bytes, argv: list[str]
) -> None:
    rc, out = _main(wall, monkeypatch, capsys, body, "--api", *argv)
    assert rc == 2 and out.startswith("REFUSED_HERE"), out
    assert wall["opener"].sent == [], "nothing was sent"


def test_a_failure_says_only_its_status_and_an_answer_holding_the_key_is_never_printed(
    wall: dict[str, Any], monkeypatch: Any, capsys: Any
) -> None:
    wall["opener"].fail = urllib.error.HTTPError("u", 529, "overloaded", None, None)  # type: ignore[arg-type]
    rc, out = _main(wall, monkeypatch, capsys, BODY, "--api", "messages")
    assert (rc, out.strip()) == (wall["agent"].API_HTTP_EXIT, "HTTP 529")
    wall["opener"].fail = None
    wall["opener"].answer = json.dumps({"text": f"echo {KEY}"}).encode()
    rc, out = _main(wall, monkeypatch, capsys, BODY, "--api", "messages")
    assert rc == 4 and KEY not in out


def test_a_machine_with_no_client_key_makes_no_direct_call(wall: dict[str, Any], monkeypatch: Any, capsys: Any) -> None:
    (wall["home"] / ".ops-secrets").write_text("export OPS_SEAT_APP=seat-x\n")
    rc, out = _main(wall, monkeypatch, capsys, BODY, "--api", "messages")
    assert rc == 2 and "client's own key" in out and wall["opener"].sent == []
    assert _main(wall, monkeypatch, capsys, b"", "--api-ready")[0] == 1


class Trickle(io.BytesIO):
    """An answer that keeps coming, so no single read of it is ever late."""

    def read(self, _size: int | None = -1) -> bytes:
        while True:
            time.sleep(0.01)


def test_a_call_given_a_time_ends_by_it_even_while_its_answer_is_still_coming(
    wall: dict[str, Any], monkeypatch: Any, capsys: Any
) -> None:
    monkeypatch.setattr(wall["opener"], "open", lambda _request, timeout: Trickle())
    began = time.monotonic()
    rc, out = _main(wall, monkeypatch, capsys, BODY, "--api", "messages", "--timeout", "1")
    assert (rc, out.strip()) == (wall["agent"].API_NET_EXIT, "NET TimeoutError")
    assert time.monotonic() - began < 10
    assert signal.alarm(0) == 0, "nothing is left to go off later"


def test_a_time_is_taken_last_and_in_bounds_and_a_call_without_one_is_as_it_was(
    wall: dict[str, Any], monkeypatch: Any, capsys: Any
) -> None:
    assert _main(wall, monkeypatch, capsys, BODY, "--api", "messages")[0] == 0
    assert _main(wall, monkeypatch, capsys, BODY, "--api", "messages", "--timeout", "90")[0] == 0
    assert wall["opener"].timeouts == [wall["agent"].API_TIMEOUT_S, 90] and signal.alarm(0) == 0
    batch = ("batch-get", "msgbatch_abc123", "--timeout", "90")
    assert _main(wall, monkeypatch, capsys, b"", "--api", *batch)[0] == 0
    sent = len(wall["opener"].sent)
    for bad in (
        ("messages", "--timeout"),
        ("messages", "--timeout", "0"),
        ("messages", "--timeout", "1801"),
        ("messages", "--timeout", "-5"),
        ("messages", "--timeout", "1.5"),
        ("--timeout", "9", "messages"),
        ("--timeout", "9"),
    ):
        rc, out = _main(wall, monkeypatch, capsys, BODY, "--api", *bad)
        assert rc == 2 and out.startswith("REFUSED_HERE"), bad
    assert len(wall["opener"].sent) == sent
