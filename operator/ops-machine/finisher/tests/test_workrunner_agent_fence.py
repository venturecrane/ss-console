"""The walled agent's tool list: python only inside a network-less namespace, never python on its own."""

from __future__ import annotations

import importlib.machinery
import importlib.util
from pathlib import Path

AGENT = Path(__file__).resolve().parents[2] / "bin" / "workrunner-agent"


def _module():
    loader = importlib.machinery.SourceFileLoader("workrunner_agent", str(AGENT))
    spec = importlib.util.spec_from_loader("workrunner_agent", loader)
    assert spec is not None
    module = importlib.util.module_from_spec(spec)
    loader.exec_module(module)
    return module


def test_python_is_allowed_only_offline_and_nothing_else_runs_python() -> None:
    agent = _module()
    argv = agent._argv("/home/finisher/jobs/wr-x", 5.0)
    bash = [a for a in argv if a.startswith("Bash(")]
    assert bash == ["Bash(unshare -rn python3 *)", "Bash(pdftotext *)"]
    assert "--permission-mode" in argv and argv[argv.index("--settings") + 1] == "/opt/ops/finisher/settings.json"
    assert "unshare -rn python3" in agent.OFFLINE_NOTE  # the agent is told the one way python runs
