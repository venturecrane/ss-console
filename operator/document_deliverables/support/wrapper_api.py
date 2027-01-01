"""The Messages API as the task runner's doorway calls it, reached through the root wrapper, never with a key here.

The driver never holds the client's key (bin/ops-coordinator-run unsets it; 2026-12-11): the walled wrapper
(ops-machine/bin/workrunner-agent) reads it as root. Its ``--api <op> [<batch id>]`` mode makes one Messages API
request with that key, the body on stdin, and prints the API's answer; ``--api-ready`` exits 0 only on a client
workspace whose wrapper has that mode. This module is the client object the doorway (runners/tasks/tasks/llm.py
``Doorway``) is given: ``messages.create`` and ``messages.batches`` with the SDK's own shapes, so the doorway's
request shaping, caching, retries, ledger and batch lifecycle run unchanged.

An answer the wrapper could not get is raised as the SDK's own error class (``anthropic.APIStatusError`` with the
HTTP status, or ``anthropic.APIConnectionError``), so the doorway retries what it retries and raises what it raises
(tasks/deadline.py ``classify_error``).
"""

from __future__ import annotations

import json
import subprocess
from collections.abc import Callable, Iterator
from types import SimpleNamespace
from typing import Any

from document_deliverables.support.worker_cli import WALLED_AGENT

#: The longest one call through the wrapper may take: the doorway's own deadline for a long answer is shorter.
CALL_TIMEOUT_S = 1800
URL = "https://api.anthropic.com/v1/messages"
Run = Callable[..., Any]


def namespace(value: Any) -> Any:
    """JSON as the SDK's objects read: attributes for keys, all the way down."""
    if isinstance(value, dict):
        return SimpleNamespace(**{k: namespace(v) for k, v in value.items()})
    if isinstance(value, list):
        return [namespace(v) for v in value]
    return value


def api_error(said: str) -> Exception:
    """The SDK's error for the wrapper's failure line: ``HTTP <status> <the API's type: message>`` (the status alone
    from an older wrapper), or anything else (the network)."""
    import anthropic  # pyright: ignore[reportMissingImports] - the task runner's venv
    import httpx  # pyright: ignore[reportMissingImports] - the task runner's venv

    request = httpx.Request("POST", URL)
    parts = said.split()
    if len(parts) >= 2 and parts[0] == "HTTP" and parts[1].isdigit():
        response = httpx.Response(int(parts[1]), request=request)
        why = f"model call failed: {' '.join(parts)[:420]}"
        return anthropic.APIStatusError(why, response=response, body=None)
    return anthropic.APIConnectionError(message=f"model call failed: {said[:80] or 'no answer'}", request=request)


class WrapperClient:
    """The doorway's client over ``workrunner-agent --api``."""

    def __init__(self, run: Run = subprocess.run, argv: tuple[str, ...] = WALLED_AGENT) -> None:
        self._run, self._argv = run, argv
        self.messages = _Messages(self)

    def ready(self) -> bool:
        """True only where the wrapper holds a client's key and has the ``--api`` mode (an older image does not)."""
        try:
            done = self._run([*self._argv, "--api-ready"], capture_output=True, timeout=60, check=False)
        except (OSError, subprocess.SubprocessError):
            return False
        return done.returncode == 0

    def api(self, op: str, ident: str = "", body: Any = None) -> str:
        """The API's answer text for one op, or the SDK's error."""
        argv = [*self._argv, "--api", op, *([ident] if ident else [])]
        data = b"" if body is None else json.dumps(body).encode("utf-8")
        try:
            done = self._run(argv, input=data, capture_output=True, timeout=CALL_TIMEOUT_S, check=False)
        except (OSError, subprocess.SubprocessError) as exc:
            raise api_error(type(exc).__name__) from exc
        out = done.stdout.decode("utf-8", "replace") if isinstance(done.stdout, bytes) else str(done.stdout)
        if done.returncode != 0:
            raise api_error(out.strip().splitlines()[0] if out.strip() else f"exit {done.returncode}")
        return out


class _Messages:
    def __init__(self, client: WrapperClient) -> None:
        self._client = client
        self.batches = _Batches(client)

    def create(self, **params: Any) -> Any:
        return namespace(json.loads(self._client.api("messages", body=params)))


class _Batches:
    def __init__(self, client: WrapperClient) -> None:
        self._client = client

    def create(self, requests: list[dict[str, Any]]) -> Any:
        return namespace(json.loads(self._client.api("batch-create", body={"requests": requests})))

    def retrieve(self, batch_id: str) -> Any:
        return namespace(json.loads(self._client.api("batch-get", batch_id)))

    def results(self, batch_id: str) -> Iterator[Any]:
        for line in self._client.api("batch-results", batch_id).splitlines():
            if line.strip():
                yield namespace(json.loads(line))

    def cancel(self, batch_id: str) -> Any:
        return namespace(json.loads(self._client.api("batch-cancel", batch_id)))
