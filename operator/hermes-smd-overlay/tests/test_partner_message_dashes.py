"""Which writes have their dashes fixed: messages to a person, and nothing else.

A partner's message is never refused for a dash (ADR 0097).

hermes-captain-mark, 2026-10-25 17:34:43Z: the first real partner message was
refused by the draft gate's em-dash marker, and the model reworded the
partner's words to get past it. The gate now normalizes the dash in
``partner_message_send`` text in place before it scans, so what is scanned is
what is delivered, and every other check still runs.
"""

from __future__ import annotations

import pytest

from shared import provenance
from tests.conftest import load_plugin

EM = "—"


@pytest.fixture
def gate(monkeypatch):
    monkeypatch.delenv("SMD_IDENTIFIER_GATE_MODE", raising=False)
    plugin = load_plugin("hermes-smd-trust")
    provenance._reset_for_tests()
    yield plugin
    provenance._reset_for_tests()


def _check(plugin, tool: str, args: dict):
    return plugin.outbound.check_outbound_draft(
        tool_name=tool, args=args, session_id="s", tool_call_id="c"
    )


def test_a_partner_message_with_an_em_dash_is_normalized_and_allowed(gate):
    """FALSIFIER: drop the normalize call in check_outbound_draft."""
    args = {"text": f"Dinner is at seven {EM} the usual place"}
    assert _check(gate, "partner_message_send", args) is None
    assert args["text"] == "Dinner is at seven, the usual place"


@pytest.mark.parametrize(
    ("tool", "key"),
    [
        ("write_file", "content"),
        ("patch", "content"),
        ("remember", "text"),
        ("mcp_smokeball_create_memo", "text"),
        ("mcp_smokeball_create_task", "note"),
        ("couples_settings_change", "text"),
    ],
)
def test_a_write_that_is_not_a_message_keeps_every_dash(gate, tool, key):
    """It may hold copied words. FALSIFIER: fix every gated write."""
    args = {key: f"the notes were read {EM} then copied"}
    _check(gate, tool, args)
    assert args == {key: f"the notes were read {EM} then copied"}


@pytest.mark.parametrize(
    "tool",
    [
        "mcp_msgraph_mail_create_draft",
        "mcp_agentmail_create_draft",
        "mcp_agentmail_update_draft",
        "workspace_gmail_create_draft",
    ],
)
def test_a_mail_draft_has_its_plain_dash_fixed(gate, tool):
    args = {"text": f"the brief is filed {EM} both exhibits too"}
    assert _check(gate, tool, args) is None
    assert args["text"] == "the brief is filed, both exhibits too"


def test_a_message_with_no_dash_is_untouched(gate):
    args = {"text": "I think you are cute"}
    assert _check(gate, "partner_message_send", args) is None
    assert args["text"] == "I think you are cute"
