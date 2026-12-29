"""No tool a persona can never run stays on its menu (ss#2368).

The trust plugin refuses every CODE_EXECUTION call below autonomous, and each
refusal counts toward the seat's refusal brake. A background-task tool, removed
2026-12-28, was classed that way and its toolset was never taken off the menu.
The set is read from the plugins as they register, so the next such tool fails
here.
"""

from __future__ import annotations

from bootstrap.translate import _REFUSED_CODE_EXECUTION_TOOLSETS
from shared.action_classes import ActionClass, classify_tool
from tests.test_overlay_fanout import RecordingCtx, _load_umbrella
from tests.test_tool_handler_dispatch_contract import _REPO, env  # noqa: F401 - env is a fixture


def _toolsets() -> dict[str, dict[str, ActionClass]]:
    """``{toolset: {tool: class}}`` across every declared sub-plugin."""
    mod = _load_umbrella()
    out: dict[str, dict[str, ActionClass]] = {}
    for rel in mod.declared_subplugins():
        register = getattr(mod._load_subplugin_module(_REPO / rel), "register", None)
        if register is None:
            continue
        ctx = RecordingCtx()
        register(ctx)
        for _args, kwargs in ctx.tools:
            name = kwargs["name"]
            out.setdefault(kwargs["toolset"], {})[name] = classify_tool(name).action_class
    return out


def _holding(toolsets: dict[str, dict[str, ActionClass]]) -> set[str]:
    return {ts for ts, tools in toolsets.items() if ActionClass.CODE_EXECUTION in tools.values()}


def test_every_toolset_holding_a_code_execution_tool_comes_off_the_menu(env):  # noqa: F811
    toolsets = _toolsets()
    assert toolsets, "no plugin registered a tool, so this measured nothing"
    assert _holding(toolsets) <= set(_REFUSED_CODE_EXECUTION_TOOLSETS)


def test_a_planted_code_execution_tool_on_a_shown_toolset_is_caught() -> None:
    """The control: no overlay plugin registers such a tool today, so the test
    above passes with an empty set. FALSIFIER: this one must see the plant."""
    planted = {"planted": {"execute_code": classify_tool("execute_code").action_class}}
    assert _holding(planted) == {"planted"}
    assert not _holding(planted) <= set(_REFUSED_CODE_EXECUTION_TOOLSETS)
