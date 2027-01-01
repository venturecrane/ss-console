"""The child's model client in a $0 dry sitting (``TASKS_MODEL_CLIENT=stub``): no model is ever called.

A task run in a child process (the litigation status list on the firm's workspace, document_deliverables/support/
litigation_sitting.py) makes its model calls through its own doorway (llm.py ``Doorway``), so no stub in the
parent reaches them. In a dry sitting the parent names this client instead of the root wrapper's.

WHAT IT ANSWERS. A litigation run keeps no reply per request: what it paid for is kept as each matter's read
files (``data/m/<matter>/read1.json``, ``read2.json``, ``read3.json``: the extract, the verify and its
verdicts, the audit) and the store of paid page text (tasks/matter/store.py). The dry sitting lays the saved
ones in its own scratch copy before the child starts (document_deliverables/support/litigation_dry.py), and the task's own
resume serves them: a matter whose read is laid is never asked of a model again, and a page in the store is
never read again. Every call that is still made gets the reply that says nothing, in the SDK's shape (one
empty text block, ``end_turn``, no tokens); the stage's own checks judge it, so a stage with no saved answer
holds as it would on a reply that told it nothing, and nothing is made up.

THE PAID PATHS ARE SHUT: ``shut_paid_paths`` replaces the SDK's client classes with one that raises
``PaidPathRefused``, so a code path that builds its own client fails the step instead of calling a model; any
method this client does not offer raises the same.
"""

from __future__ import annotations

import itertools
from types import SimpleNamespace
from typing import Any

#: What every stubbed call is counted under in its usage (``usage.stub``).
STUB = "stub"


class PaidPathRefused(RuntimeError):
    """A dry sitting reached a path that would call a paid model: the step fails, and nothing is called."""


def _usage() -> Any:
    return SimpleNamespace(
        input_tokens=0, output_tokens=0, cache_read_input_tokens=0, cache_creation_input_tokens=0, stub=1
    )


def empty_message(model: str = "") -> Any:
    """A reply that says nothing, as the SDK's message reads: one empty text block, ``end_turn``, no tokens."""
    return SimpleNamespace(
        id="msg_stub",
        type="message",
        role="assistant",
        model=model,
        content=[SimpleNamespace(type="text", text="")],
        stop_reason="end_turn",
        stop_sequence=None,
        usage=_usage(),
    )


class _Stream:
    """``messages.stream(...)`` as a context manager over the empty reply."""

    def __init__(self, model: str) -> None:
        self._message = empty_message(model)

    def __enter__(self) -> _Stream:
        return self

    def __exit__(self, *_exc: Any) -> None:
        return None

    def __iter__(self) -> Any:
        return iter(())

    def get_final_message(self) -> Any:
        return self._message

    def close(self) -> None:
        return None


class _Batches:
    """A batch round answered at once: every request succeeded with the empty reply."""

    def __init__(self, calls: list[str]) -> None:
        self._calls = calls
        self._ids = itertools.count(1)
        self._held: dict[str, list[dict[str, Any]]] = {}

    def create(self, requests: list[dict[str, Any]]) -> Any:
        bid = f"batch_stub_{next(self._ids)}"
        self._held[bid] = list(requests)
        self._calls.extend(f"batch:{r.get('custom_id')}" for r in requests)
        return SimpleNamespace(id=bid, processing_status="ended")

    def retrieve(self, batch_id: str) -> Any:
        return SimpleNamespace(id=batch_id, processing_status="ended")

    def results(self, batch_id: str) -> Any:
        for r in self._held.get(batch_id, []):
            model = str((r.get("params") or {}).get("model") or "")
            yield SimpleNamespace(
                custom_id=r.get("custom_id"), result=SimpleNamespace(type="succeeded", message=empty_message(model))
            )

    def cancel(self, batch_id: str) -> Any:
        return SimpleNamespace(id=batch_id, processing_status="ended")


class _Messages:
    def __init__(self, client: StubClient) -> None:
        self._client = client
        self.batches = _Batches(client.calls)

    def create(self, **params: Any) -> Any:
        self._client.calls.append(str(params.get("model") or ""))
        return empty_message(str(params.get("model") or ""))

    def stream(self, **params: Any) -> _Stream:
        self._client.calls.append(str(params.get("model") or ""))
        return _Stream(str(params.get("model") or ""))

    def __getattr__(self, name: str) -> Any:
        raise PaidPathRefused(f"a dry sitting's model client has no {name!r}: nothing is called")


class StubClient:
    """The doorway's client in a dry sitting: every call answered with the empty reply, none sent anywhere.
    ``calls`` counts them (each a model name, or ``batch:<custom id>``)."""

    def __init__(self) -> None:
        self.calls: list[str] = []
        self.messages = _Messages(self)

    def with_options(self, **_kw: Any) -> StubClient:
        return self

    def __getattr__(self, name: str) -> Any:
        raise PaidPathRefused(f"a dry sitting's model client has no {name!r}: nothing is called")


class _Refused:
    def __init__(self, *_a: Any, **_k: Any) -> None:
        raise PaidPathRefused("a dry sitting never builds a model client of its own")


def shut_paid_paths() -> None:
    """The SDK's client classes, in this process, replaced by one that refuses: a path that builds its own
    client (not the doorway's) fails instead of calling a model. A process without the SDK has none to shut."""
    try:
        import anthropic  # pyright: ignore[reportMissingImports] - the task runner's venv
    except ImportError:
        return
    for name in ("Anthropic", "AsyncAnthropic"):
        if hasattr(anthropic, name):
            setattr(anthropic, name, _Refused)


__all__ = ["STUB", "PaidPathRefused", "StubClient", "empty_message", "shut_paid_paths"]
