"""The pinned Hermes answers the same whether it asks the checks itself or asks the one Enforcer.

Three checks, each answering in every way a check can, are registered with Hermes's own manager twice: one by
one, as they were before there was an Enforcer, and as one callback. Its own dispatch is asked both times
(``get_pre_tool_call_directive`` in ``hermes_cli/plugins.py`` over ``_run_hook_callbacks`` in
``hermes_cli/plugins_dispatch.py``). The checks that raise are the point: at the pin a check that raises has
refused, in its place in the order and in Hermes's words, and the checks after it still run. A pin bump that
changes that fails here.
"""

from __future__ import annotations

import itertools
import os
import subprocess
import sys
from pathlib import Path
from typing import Any

import pytest
from core.enforcer.ask import Enforcer

OVERLAY = Path(__file__).resolve().parents[1]
ANSWERS: dict[str, Any] = {
    "nothing": None,
    "no": {"action": "block", "message": "no"},
    "empty": {"action": "block", "message": ""},
    "raises": RuntimeError("broke"),
    "exits": SystemExit("stop"),
}


def _checks(names: tuple[str, ...], ran: list[int]) -> Enforcer:
    enforcer = Enforcer("the-overlay")
    for n, name in enumerate(names):

        def check(n: int = n, answer: Any = ANSWERS[name], **_facts: Any) -> Any:
            ran.append(n)
            if isinstance(answer, BaseException):
                raise answer
            return answer and {
                **answer,
                "message": answer["message"] and f"{answer['message']} {n}",
            }

        check.__name__ = f"check_{n}"
        enforcer.add(f"plugin-{n}", check)
    return enforcer


def _hermes(callbacks: list[Any]) -> Any:
    from hermes_cli import plugins

    manager = plugins.PluginManager()
    manager._discovered = True
    context = plugins.PluginContext(plugins.PluginManifest(name="the-overlay"), manager)
    for callback in callbacks:
        context.register_hook("pre_tool_call", callback)
    plugins.get_plugin_manager = lambda: manager
    return plugins.get_pre_tool_call_directive("send_email", {"to": ["a"]}, tool_call_id="c-1")


def main() -> int:
    differ, seen = [], set()
    for names in itertools.product(ANSWERS, repeat=3):
        ran_alone: list[int] = []
        ran_together: list[int] = []
        alone = _hermes([row.check for row in _checks(names, ran_alone).rows])
        together = _hermes([_checks(names, ran_together).on_pre_tool_call])
        seen.add(alone)
        if alone != together or not ran_alone == ran_together == [0, 1, 2]:
            differ.append((names, alone, ran_alone, together, ran_together))
    print(f"{len(seen)} answers, {len(differ)} of {len(ANSWERS) ** 3} differ", *differ, sep="\n")
    raised = (
        "block",
        "pre_tool_call plugin callback check_1 (plugin 'the-overlay') raised RuntimeError: broke",
    )
    return 1 if differ or raised not in seen or len(seen) != 10 else 0


def test_hermes_answers_the_same_through_the_enforcer() -> None:
    src = os.environ.get("HERMES_AGENT_SRC", "")
    if not src:
        if os.environ.get("CI"):
            pytest.fail("CI must check out the pinned Hermes and set HERMES_AGENT_SRC")
        pytest.skip("HERMES_AGENT_SRC not set")
    run = subprocess.run(
        [sys.executable, __file__],
        capture_output=True,
        text=True,
        timeout=120,
        check=False,
        env={**os.environ, "PYTHONPATH": os.pathsep.join([src, str(OVERLAY.parent)])},
    )
    assert run.returncode == 0, run.stdout + run.stderr


if __name__ == "__main__":
    sys.exit(main())
