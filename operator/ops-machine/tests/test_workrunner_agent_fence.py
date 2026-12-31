"""The walled agent's tool list: the readers the real runs needed, every program that can start another only
behind the no-network prefix, and the same list the runner's own command uses."""

from __future__ import annotations

import importlib.machinery
import importlib.util
import subprocess
import sys
from pathlib import Path

AGENT = Path(__file__).resolve().parents[1] / "bin" / "walled-agent"
OPERATOR = Path(__file__).resolve().parents[2]


def _module():
    loader = importlib.machinery.SourceFileLoader("workrunner_agent", str(AGENT))
    spec = importlib.util.spec_from_loader("workrunner_agent", loader)
    assert spec is not None
    module = importlib.util.module_from_spec(spec)
    loader.exec_module(module)
    return module


RUNNER = Path(__file__).resolve().parents[1] / "finisher" / "offline"


def test_the_walled_list_is_the_runners_list_and_python_is_never_allowed_bare() -> None:
    sys.path.insert(0, str(OPERATOR))
    from document_deliverables.support import worker_cli

    agent = _module()
    argv = agent._argv("/home/walled/jobs/wr-x")
    bash = [a for a in argv if a.startswith("Bash(")]
    # The wrapper and the adapters allow the same programs; the wall's runner is the image's root-owned copy,
    # and it is the path the walled agent's task names.
    # The image has the runner under two names (/opt/ops/finisher is a link), and a rule holds for the path as typed:
    # exactly the runner's list under each, and nothing else.
    assert worker_cli.WALLED_OFFLINE in agent.OFFLINE_NAMES
    assert set(agent.OFFLINE_NAMES) == {"/opt/ops/walled/offline", "/opt/ops/finisher/offline"}
    assert set(bash) == {rule for name in agent.OFFLINE_NAMES for rule in worker_cli.bash_rules(name)}
    assert len(bash) == len(set(bash))
    task = {"brief": "b", "inputs_dir": "/i", "out_dir": "/o", "limits": {"max_cost_micros": 1, "timeout_s": 1}}
    assert f"`{worker_cli.WALLED_OFFLINE} python3`" in worker_cli.prompt(task, worker_cli.walled().offline)  # type: ignore[arg-type]
    # What the real runs needed to read Word and PDF files, and to walk a matter's folders.
    runner = worker_cli.WALLED_OFFLINE
    for needed in (
        "Bash(pdftotext *)",
        "Bash(pdfinfo *)",
        "Bash(cat *)",
        f"Bash({runner} python3 *)",
        f"Bash({runner} unzip *)",
    ):
        assert needed in bash
    for loose in ("Bash(python3 *)", "Bash(find *)", "Bash(sed *)", "Bash(sort *)", "Bash(*)"):
        assert loose not in bash
    assert not any(a.startswith("Bash(unshare") for a in bash)  # the agent program refuses every one
    assert argv[argv.index("--settings") + 1] == "/opt/ops/walled/settings.json"


#: What each allowed program is run with here: harmless, and never waiting on input.
HARMLESS = {
    "python3": ["-c", "pass"],
    "find": ["/nonexistent-offline-probe"],
    "sed": ["-n", "p", "/dev/null"],
    "sort": ["/dev/null"],
    "unzip": ["-v"],
}
#: Programs the runner must refuse: shells, fetchers and interpreters that are not on its list.
OTHERS = ("curl", "wget", "sh", "bash", "env", "perl", "node", "ssh", "nc", "python")


def _runner(program: str, args: list[str]) -> subprocess.CompletedProcess[str]:
    return subprocess.run(  # noqa: S603 - the checkout's own runner script and fixed, literal arguments
        [str(RUNNER), program, *args], capture_output=True, text=True, stdin=subprocess.DEVNULL, timeout=30, check=False
    )


def test_the_runner_takes_exactly_the_allow_lists_programs() -> None:
    sys.path.insert(0, str(OPERATOR))
    from document_deliverables.support import worker_cli

    assert worker_cli.BASH_OFFLINE == _module().BASH_OFFLINE == tuple(HARMLESS)
    # The adapters' path is the same file, so a change to one is a change to both.
    assert Path(worker_cli.OFFLINE).resolve() == RUNNER.resolve()
    for program, args in HARMLESS.items():
        # Passed on to the namespace tool (which may itself be absent here); never refused by the runner.
        assert "is not allowed" not in _runner(program, args).stderr, program
    for program in OTHERS:
        done = _runner(program, ["--version"])
        assert done.returncode == 126 and f"offline: {program} is not allowed" in done.stderr, program
