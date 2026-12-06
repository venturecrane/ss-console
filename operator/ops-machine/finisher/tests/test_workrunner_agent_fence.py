"""The walled agent's tool list: the readers the real runs needed, every program that can start another only
behind the no-network prefix, and the same list the runner's own command uses."""

from __future__ import annotations

import importlib.machinery
import importlib.util
import sys
from pathlib import Path

AGENT = Path(__file__).resolve().parents[2] / "bin" / "workrunner-agent"
OPERATOR = Path(__file__).resolve().parents[3]


def _module():
    loader = importlib.machinery.SourceFileLoader("workrunner_agent", str(AGENT))
    spec = importlib.util.spec_from_loader("workrunner_agent", loader)
    assert spec is not None
    module = importlib.util.module_from_spec(spec)
    loader.exec_module(module)
    return module


def test_the_walled_list_is_the_runners_list_and_python_is_never_allowed_bare() -> None:
    sys.path.insert(0, str(OPERATOR))
    from workrunner_adapters import worker_cli

    argv = _module()._argv("/home/finisher/jobs/wr-x", 5.0)
    bash = [a for a in argv if a.startswith("Bash(")]
    assert bash == worker_cli.bash_rules()
    # What the first real runs needed to read Word and PDF files, and to walk a matter's folders.
    for needed in ("Bash(pdftotext *)", "Bash(cat *)", "Bash(unshare -rn python3 *)", "Bash(unshare -rn unzip *)"):
        assert needed in bash
    for loose in ("Bash(python3 *)", "Bash(find *)", "Bash(sed *)", "Bash(sort *)", "Bash(*)"):
        assert loose not in bash
    assert argv[argv.index("--settings") + 1] == "/opt/ops/finisher/settings.json"
