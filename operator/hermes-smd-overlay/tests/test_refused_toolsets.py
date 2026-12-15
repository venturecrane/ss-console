"""No tool a persona can never run stays on its menu (ss#2368).

The trust plugin refuses every CODE_EXECUTION call below autonomous, and each
refusal counts toward the seat's refusal brake. ``start_background_job`` was
classed that way and its toolset was never taken off the menu. The set is read
from the plugins as they register, so the next such tool fails here.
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


def test_every_toolset_holding_a_code_execution_tool_comes_off_the_menu(env):  # noqa: F811
    holding = {
        ts for ts, tools in _toolsets().items() if ActionClass.CODE_EXECUTION in tools.values()
    }
    assert "jobs" in holding, "the probe found no known case, so it measured nothing"
    assert holding <= set(_REFUSED_CODE_EXECUTION_TOOLSETS)


def test_taking_jobs_off_the_menu_costs_only_tools_about_background_jobs(env):  # noqa: F811
    """The rest of the toolset acts on a job ``start_background_job`` queued, so a
    persona that cannot start one loses nothing. FALSIFIER: an unrelated tool
    added to ``jobs`` would vanish from every firm's Operator."""
    assert set(_toolsets()["jobs"]) == {
        "start_background_job",
        "job_status",
        "job_cancel",
        "job_record_sideeffect",
    }
