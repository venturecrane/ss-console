"""No tool the pinned Hermes offers a seat is one our limits always refuse.

A tool name the trust plugin does not know is refused on every call, and each
refusal counts toward the seat's refusal brake. Hermes renamed its to-do tool and
kept offering its own memory and vendor sign-in tools, and all three were refused
on every scheduled turn with nothing saying so (2026-12-30). The menu is resolved
as a real turn resolves it (``_get_platform_tools`` then ``get_tool_definitions``
with the seat's ``disabled_toolsets``), so a Hermes promotion that renames or
adds a tool fails here.
"""

from __future__ import annotations

from typing import Any

import pytest
import yaml

from tests_e2e._seat import SHADOW_PLUGIN

PLATFORMS = ("cron", "telegram", "webhook")


def _menu(harness: Any, config: dict[str, Any], platform: str) -> set[str]:
    """What the turn is offered, less the tools of the harness's own planted plugin."""
    from hermes_cli.tools_config import _get_platform_tools
    from tools.schemas import get_tool_definitions

    offered = get_tool_definitions(
        enabled_toolsets=sorted(_get_platform_tools(config, platform)),
        disabled_toolsets=config["agent"]["disabled_toolsets"],
        quiet_mode=True,
    )
    planted = {name for name, owner in harness.tool_owners.items() if owner == SHADOW_PLUGIN.name}
    assert planted, "the planted plugin registered nothing under its own name"
    return {tool["function"]["name"] for tool in offered} - planted


def _always_refused(menu: set[str]) -> set[str]:
    from shared.action_classes import ActionClass, classify_tool
    from shared.mcp_tool_names import canonical_tool_name

    # Through the door every hook's name goes through (the overlay's ``__init__``).
    return {
        name
        for name in menu
        if classify_tool(canonical_tool_name(name)).action_class is ActionClass.REFUSED
    }


@pytest.fixture
def config(harness: Any) -> dict[str, Any]:
    return yaml.safe_load((harness.profile / "config.yaml").read_text(encoding="utf-8"))


@pytest.mark.parametrize("platform", PLATFORMS)
def test_every_offered_tool_is_one_the_limits_know(
    harness: Any, config: dict[str, Any], platform: str
) -> None:
    menu = _menu(harness, config, platform)
    assert "clarify" in menu, "the menu holds no Hermes tool, so this measured nothing"
    assert _always_refused(menu) == set()


def test_the_runtimes_own_note_tool_is_not_offered_and_its_to_do_list_works(
    harness: Any,
    config: dict[str, Any],
) -> None:
    menu = _menu(harness, config, "cron")
    assert "memory" not in menu
    assert "todo_list" in menu


def test_a_tool_left_on_the_menu_is_caught(harness: Any, config: dict[str, Any]) -> None:
    """The control: the menu with the vendor sign-in toolset put back fails the check above."""
    off = [ts for ts in config["agent"]["disabled_toolsets"] if ts != "connections"]
    config["agent"]["disabled_toolsets"] = off
    assert _always_refused(_menu(harness, config, "cron")) == {"manage_connections"}
