"""The trust plugin adds ``html`` to a live send only when Hermes would still run it (v1.0.1 port).

Hermes v1.0 refuses, before the handler runs, a call carrying a key that a
closed third-party schema (``additionalProperties: false``) does not declare
(``tools/arg_validation.py`` ``_closed_schema_refusal``). The trust plugin's
post-gate html attach adds ``html`` to an AgentMail send, so on a closed schema
without ``html`` an allowed report send would be refused and never go out.

These tests use Hermes' own registry entry type and its own ``check_tool_args``
from HERMES_AGENT_SRC; only which entry the registry returns is chosen here.
"""

from __future__ import annotations

import os

import pytest

from .conftest import load_plugin
from .guard_needs import HERMES_PROVIDE, require

SEND_TOOL = "mcp_agentmail_send_message"
REPORT_TEXT = """## Needs you today (1)

1. matter ALPHA-1, records outstanding, due 2026-07-11 (overdue 4 days) [ACK-6WS08D]
   Records were requested 2026-06-20 and have not yet arrived.
"""
BASE = {"to": {"type": "array"}, "subject": {"type": "string"}, "text": {"type": "string"}}


@pytest.fixture
def hermes_registry(monkeypatch):
    src = os.environ.get("HERMES_AGENT_SRC")
    if src:
        monkeypatch.syspath_prepend(src)
    try:
        from tools import registry as registry_module
    except ImportError:
        registry_module = None
    require(registry_module, "Hermes core (tools.registry) is not importable", HERMES_PROVIDE)
    from tools.arg_validation import check_tool_args  # noqa: F401 - the v1.0 check must exist

    def install(parameters: dict | None) -> None:
        entry = None
        if parameters is not None:
            entry = registry_module.ToolEntry(
                name=SEND_TOOL,
                toolset="mcp-agentmail",
                schema={"name": SEND_TOOL, "parameters": parameters},
                handler=lambda args, **_kw: "{}",
                check_fn=None,
                requires_env=[],
                is_async=False,
                description="send",
                emoji="",
            )
        monkeypatch.setattr(
            registry_module.registry,
            "get_entry",
            lambda name, **_kw: entry if name == SEND_TOOL else None,
        )

    return install


@pytest.fixture
def mod():
    return load_plugin("hermes-smd-trust")


def _closed(properties: dict) -> dict:
    return {"type": "object", "properties": properties, "additionalProperties": False}


def _allowed_send(mod, monkeypatch) -> dict:
    monkeypatch.setattr(mod.enforce, "evaluate_tool_call", lambda *a, **k: None)
    monkeypatch.setattr(mod.outbound, "check_outbound_draft", lambda **k: None)
    monkeypatch.setattr(mod.outbound, "check_outbound_send", lambda **k: None)
    args = {"to": ["scott@smd.services"], "subject": "[Deadlines] 1", "text": REPORT_TEXT}
    result = mod.on_pre_tool_call(
        tool_name=SEND_TOOL, args=args, customer_slug="pilot-smokeball", session_id="s1"
    )
    assert result is None
    return args


def test_a_closed_schema_without_html_gets_no_html(mod, hermes_registry, monkeypatch) -> None:
    hermes_registry(_closed(BASE))
    args = _allowed_send(mod, monkeypatch)
    assert "html" not in args
    assert args["text"] == REPORT_TEXT  # the send goes exactly as written, not down-rendered
    from tools.arg_validation import check_tool_args
    from tools.registry import registry

    assert check_tool_args(registry.get_entry(SEND_TOOL), args)[0] is None  # Hermes runs it


def test_falsifier_hermes_refuses_the_closed_schema_with_html(hermes_registry) -> None:
    """What the guard prevents is real: Hermes' own check refuses the injected key."""
    hermes_registry(_closed(BASE))
    from tools.arg_validation import check_tool_args
    from tools.registry import registry

    refusal = check_tool_args(
        registry.get_entry(SEND_TOOL), {"to": [], "text": "x", "html": "<p>x</p>"}
    )[0]
    assert refusal is not None and "NOT invoked" in refusal


def test_a_closed_schema_that_declares_html_gets_html(mod, hermes_registry, monkeypatch) -> None:
    hermes_registry(_closed({**BASE, "html": {"type": "string"}}))
    args = _allowed_send(mod, monkeypatch)
    assert "<h2 " in args["html"]


def test_an_open_schema_gets_html(mod, hermes_registry, monkeypatch) -> None:
    hermes_registry({"type": "object", "properties": BASE})
    args = _allowed_send(mod, monkeypatch)
    assert "<h2 " in args["html"]


def test_an_unregistered_tool_is_left_to_dispatch(mod, hermes_registry) -> None:
    hermes_registry(None)
    assert mod._registered_schema_takes_html(SEND_TOOL, {"text": "x"}) is True


def test_a_schema_that_cannot_be_read_sends_without_html(mod, hermes_registry, monkeypatch) -> None:
    from tools.registry import registry

    def boom(*_a, **_k):
        raise RuntimeError("registry lock poisoned")

    monkeypatch.setattr(registry, "get_entry", boom)
    assert mod._registered_schema_takes_html(SEND_TOOL, {"text": "x"}) is False
