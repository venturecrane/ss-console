"""The walled agent's wrapper runs the agent on one of SMD's Claude subscription accounts and never on an API
key: it hands the agent the named account's token alone, with no ANTHROPIC_API_KEY whatever ops's environment
holds; an account with no token is refused before anything is copied; and it lists, by name only, the accounts
it holds a token for, reading the shim's files without following a link.

The wrapper runs as root on a workspace; here its root-only steps (the user switch, the volume check) are
stood in for and the command it would run is captured, never run.
"""

from __future__ import annotations

import importlib.machinery
import importlib.util
import io
import json
import os
import pwd
import subprocess
import sys
from pathlib import Path
from types import ModuleType
from typing import Any

import pytest

AGENT = Path(__file__).resolve().parents[2] / "bin" / "workrunner-agent"
#: Made-up tokens: the test only checks where they go.
TOKENS = {"A": "tok-account-a", "B": "tok-account-b"}


def _module() -> ModuleType:
    loader = importlib.machinery.SourceFileLoader("workrunner_agent_sub", str(AGENT))
    spec = importlib.util.spec_from_loader("workrunner_agent_sub", loader)
    assert spec is not None
    module = importlib.util.module_from_spec(spec)
    loader.exec_module(module)
    return module


@pytest.fixture
def wall(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> dict[str, Any]:
    tmp = tmp_path.resolve()
    agent = _module()
    me = pwd.getpwuid(os.getuid())
    real = pwd.getpwnam
    home = tmp / "home-ops"
    home.mkdir()
    (home / ".claude-oauth").write_text("".join(f"export CLAUDE_OAUTH_TOKEN_{a}={t}\n" for a, t in TOKENS.items()))
    (home / ".claude-account-order").write_text("C B A\n")
    work = tmp / "workrunner"
    (work / "job" / "inputs").mkdir(parents=True)
    (work / "job" / "inputs" / "matter.pdf").write_bytes(b"%PDF")
    (work / "job" / "out").mkdir()
    (tmp / "jobs").mkdir()
    monkeypatch.setattr(agent, "OPS_USER", me.pw_name)
    monkeypatch.setattr(agent, "OAUTH", str(home / ".claude-oauth"))
    monkeypatch.setattr(agent, "ORDER", str(home / ".claude-account-order"))
    monkeypatch.setattr(agent, "OPS_WORK", f"{work}/")
    monkeypatch.setattr(agent, "JOBS", str(tmp / "jobs"))
    monkeypatch.setattr(
        agent.pwd, "getpwnam", lambda name: me if name in ("finisher", "ops", me.pw_name) else real(name)
    )
    monkeypatch.setattr(agent.os, "geteuid", lambda: 0)
    monkeypatch.setattr(agent.os.path, "ismount", lambda path: True)
    ran: list[list[str]] = []

    def run(argv: list[str], **kw: Any) -> subprocess.CompletedProcess[str]:
        ran.append(list(argv))
        return subprocess.CompletedProcess(argv, 0, stdout='{"type": "result", "is_error": false}\n', stderr="")

    monkeypatch.setattr(agent.subprocess, "run", run)
    # ops's own environment on a workspace holds the client's metered key (~/.ops-secrets).
    monkeypatch.setenv("ANTHROPIC_API_KEY", "the-clients-metered-key")
    return {"agent": agent, "ran": ran, "work": work, "home": home, "jobs": tmp / "jobs", "getpwnam": real}


def _main(wall: dict[str, Any], monkeypatch: pytest.MonkeyPatch, capsys: Any, *argv: str) -> tuple[int, str]:
    monkeypatch.setattr(sys, "stdin", io.StringIO("write the draft"))
    rc = wall["agent"].main(list(argv))
    return rc, capsys.readouterr().out


def _agent_env(argv: list[str]) -> list[str]:
    """The agent's whole environment: what ``env -i`` is given, up to the wall clock's ``timeout``."""
    start = argv.index("-i") + 1
    return argv[start : argv.index("timeout", start)]


def test_the_agent_gets_the_named_accounts_token_and_no_api_key(
    wall: dict[str, Any], monkeypatch: Any, capsys: Any
) -> None:
    job = wall["work"] / "job"
    rc, out = _main(wall, monkeypatch, capsys, str(job / "inputs"), str(job / "out"), "B", "600")
    assert rc == 0
    (argv,) = wall["ran"]
    env = _agent_env(argv)
    assert argv[:5] == ["runuser", "-u", "finisher", "--", "env"] and argv[5] == "-i"
    assert not any(e.startswith(("ANTHROPIC_API_KEY=", "ANTHROPIC_AUTH_TOKEN=")) for e in env), env
    assert not any("the-clients-metered-key" in a for a in argv)
    assert f"CLAUDE_CODE_OAUTH_TOKEN={TOKENS['B']}" in env and "CLAUDE_CODE_SUBPROCESS_ENV_SCRUB=1" in env
    assert not any(TOKENS["A"] in e for e in env)  # only the named account's token
    assert "--max-budget-usd" not in argv  # bounded by its wall clock, turns and the account's limit
    assert TOKENS["B"] not in out
    assert not any(p.name.startswith(("wr-", ".config-")) for p in wall["jobs"].iterdir())  # removed after


def test_an_account_with_no_token_is_refused_and_nothing_runs(
    wall: dict[str, Any], monkeypatch: Any, capsys: Any
) -> None:
    job = wall["work"] / "job"
    for account in ("C", "login", "BB", ""):
        rc, out = _main(wall, monkeypatch, capsys, str(job / "inputs"), str(job / "out"), account, "600")
        assert rc == 2 and out.startswith("NO_SUBSCRIPTION "), (account, out)
    assert wall["ran"] == [] and list(wall["jobs"].iterdir()) == []


def test_it_lists_the_accounts_it_holds_a_token_for_in_order_by_name(
    wall: dict[str, Any], monkeypatch: Any, capsys: Any
) -> None:
    assert _main(wall, monkeypatch, capsys, "--accounts") == (0, "B A\n")
    (wall["home"] / ".claude-account-order").write_text("A login C\n")
    assert _main(wall, monkeypatch, capsys, "--accounts") == (0, "A\n")
    (wall["home"] / ".claude-account-order").unlink()
    assert _main(wall, monkeypatch, capsys, "--accounts") == (0, "B A\n")  # the shim's default C B A
    assert wall["ran"] == []


def test_a_link_or_another_users_file_is_never_read(wall: dict[str, Any], monkeypatch: Any, capsys: Any) -> None:
    real = wall["home"] / ".claude-oauth"
    real.rename(wall["home"] / "elsewhere")
    real.symlink_to(wall["home"] / "elsewhere")
    assert _main(wall, monkeypatch, capsys, "--accounts") == (0, "\n")
    real.unlink()
    (wall["home"] / "elsewhere").rename(real)
    monkeypatch.setattr(wall["agent"], "OPS_USER", "root")  # the file is not ops's
    monkeypatch.setattr(wall["agent"].pwd, "getpwnam", wall["getpwnam"])
    assert _main(wall, monkeypatch, capsys, "--accounts") == (0, "\n")


def _said(source: str) -> str:
    init = {"type": "system", "subtype": "init", "apiKeySource": source}
    return f"{json.dumps(init)}\n{json.dumps({'type': 'result', 'is_error': False, 'result': 'READY'})}\n"


def test_the_canary_passes_only_on_the_subscription_with_no_key(wall: dict[str, Any], monkeypatch: Any) -> None:
    agent, answers = wall["agent"], iter([_said("none"), _said("ANTHROPIC_API_KEY")])
    seen: list[list[str]] = []

    def run(argv: list[str], **kw: Any) -> subprocess.CompletedProcess[str]:
        seen.append(list(argv))
        return subprocess.CompletedProcess(argv, 0, stdout=next(answers), stderr="")

    monkeypatch.setattr(agent.subprocess, "run", run)
    ok, why = agent.subscription_canary()
    assert ok and why == "answered on account B", why
    env = seen[0][seen[0].index("-i") + 1 : seen[0].index(agent.CLAUDE)]
    assert f"CLAUDE_CODE_OAUTH_TOKEN={TOKENS['B']}" in env and not any(e.startswith("ANTHROPIC_") for e in env)
    ok, why = agent.subscription_canary()  # the program says it ran on a key: never a pass
    assert not ok and "ANTHROPIC_API_KEY" in why
    (wall["home"] / ".claude-oauth").write_text("")
    assert agent.subscription_canary() == (False, "no lettered account with a token in /home/ops/.claude-oauth")
    assert not any(p.name.startswith(".config-canary") for p in wall["jobs"].iterdir())
