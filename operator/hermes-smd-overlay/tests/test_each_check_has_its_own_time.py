"""A check that hangs costs its own answer and nothing else, and slow checks do not add up.

The overlay as it loads, asked through the pinned Hermes's own dispatch with its 30 seconds shortened to one. Run in a
process of its own, because that source is not installed beside these tests.
"""

from __future__ import annotations

import functools
import os
import subprocess
import sys
import threading
import time
from pathlib import Path
from typing import Any

import pytest

OVERLAY = Path(__file__).resolve().parents[1]
BANNED, PERMITTED = "calendar_delete_event", "read_file"


def main() -> int:
    from hermes_cli import plugins

    from tests.test_overlay_fanout import _fake_overlay, _load_umbrella

    plugins._resolve_hook_callback_timeout = lambda: 1.0
    ran: list[str] = []
    waits: dict[str, float] = {}
    woken = threading.Event()
    overlay = _load_umbrella()
    registered = overlay._CanonicalizingCtx.register_hook

    def slowed(ctx: Any, hook: str, check: Any, *rest: Any, **more: Any) -> Any:
        """What a plugin registers, made to wait inside the check, where a real one would."""
        name = overlay._check_name(ctx.plugin, check)

        @functools.wraps(check)
        def callback(**facts: Any) -> Any:
            ran.append(name)
            woken.wait(waits.get(name, 0))
            return check(**facts)

        slow = callback if hook == "pre_tool_call" else check
        return registered(ctx, hook, slow, *rest, **more)

    overlay._CanonicalizingCtx.register_hook = slowed

    def hermes(*overlay_at: Path) -> list[str]:
        """A Hermes that has seen no check hang, with the overlay loaded; the checks it holds."""
        manager = plugins.PluginManager()
        manager._discovered = True
        plugins.get_plugin_manager = lambda: manager
        context = plugins.PluginContext(plugins.PluginManifest(name="hermes-smd-overlay"), manager)
        overlay.load_and_register_subplugins(context, *overlay_at)
        return [check.check_name for check in manager._hooks["pre_tool_call"]]

    def ask(tool: str, call: str) -> tuple[Any, Any]:
        ran.clear()
        return plugins.get_pre_tool_call_directive(
            tool, {"path": "/tmp/a"}, session_id="s-1", tool_call_id=call
        )

    names = hermes()
    refused = ask(BANNED, "c-1")
    assert refused[0] == "block" and "deletion is forbidden" in refused[1], refused
    assert ask(PERMITTED, "c-2") == (None, None)

    waits.update(dict.fromkeys(names[:5], 0.4))  # two seconds between them, each under its own one
    assert ask(PERMITTED, "c-3") == (None, None) and ran == names
    waits.clear()

    waits[names[-1]] = 60.0
    assert ask(BANNED, "c-4") == refused and ran == names, "while it hangs"
    assert ask(BANNED, "c-5") == refused and ran == names[:-1], "and after"
    assert "timed out" in ask(PERMITTED, "c-6")[1], "the hung check itself refuses"

    waits.clear()
    hermes()  # the one before remembers a hang for a minute
    waits[names[0]] = 60.0
    assert "timed out" in ask(PERMITTED, "c-7")[1] and ran == names
    woken.set()
    time.sleep(0.5)
    assert ran == names, "a check that wakes late finishes alone and starts no other"

    later = """async def later(**facts): return {'action': 'block', 'message': 'awaited'}
    ctx.register_hook('pre_tool_call', later)"""
    hermes(_fake_overlay(Path(os.environ["HERMES_HOME"]) / "fake", smd_later=later))
    assert ask(PERMITTED, "c-8") == ("block", "awaited"), "an async check is awaited"
    return 0


def test_a_hung_check_costs_its_own_answer_and_slow_ones_do_not_add_up(tmp_path: Path) -> None:
    src = os.environ.get("HERMES_AGENT_SRC", "")
    if not src:
        if os.environ.get("CI"):
            pytest.fail("CI must check out the pinned Hermes and set HERMES_AGENT_SRC")
        pytest.skip("HERMES_AGENT_SRC not set")
    config = tmp_path / "customer.yaml"
    config.write_text('schema_version: "1"\ncustomer_id: acme\n')
    run = subprocess.run(
        [sys.executable, "-m", "tests.test_each_check_has_its_own_time"],
        cwd=OVERLAY,
        capture_output=True,
        text=True,
        timeout=120,
        check=False,
        env={
            **os.environ,
            "PYTHONPATH": os.pathsep.join([str(OVERLAY), src, str(OVERLAY.parent)]),
            "SMD_CUSTOMER_YAML_PATH": str(config),
            "SMD_CUSTOMER_SLUG": "acme",
            "SMD_D1_AUDIT_BINDING": str(tmp_path / "audit.db"),
            "HERMES_HOME": str(tmp_path),
        },
    )
    assert run.returncode == 0, run.stdout + run.stderr


if __name__ == "__main__":
    sys.exit(main())
