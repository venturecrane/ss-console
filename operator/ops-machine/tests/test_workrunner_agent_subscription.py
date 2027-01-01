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

AGENT = Path(__file__).resolve().parents[1] / "bin" / "walled-agent"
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
    (work / "task" / "inputs").mkdir(parents=True)
    (work / "task" / "inputs" / "matter.pdf").write_bytes(b"%PDF")
    (work / "task" / "out").mkdir()
    (tmp / "jobs").mkdir()
    monkeypatch.setattr(agent, "OPS_USER", me.pw_name)
    monkeypatch.setattr(agent, "OAUTH", str(home / ".claude-oauth"))
    monkeypatch.setattr(agent, "ORDER", str(home / ".claude-account-order"))
    monkeypatch.setattr(agent, "OPS_WORK", f"{work}/")
    monkeypatch.setattr(agent, "JOBS", str(tmp / "jobs"))
    monkeypatch.setattr(agent.pwd, "getpwnam", lambda name: me if name in ("walled", "ops", me.pw_name) else real(name))
    monkeypatch.setattr(agent.os, "geteuid", lambda: 0)
    monkeypatch.setattr(agent.os.path, "ismount", lambda path: True)
    ran: list[tuple[list[str], dict[str, Any]]] = []
    #: What the agent stand-in does in its task dir (``cwd``) and prints; a test may replace it.
    act: dict[str, Any] = {"files": {}, "said": '{"type": "result", "is_error": false, "result": "done"}\n'}

    def run(argv: list[str], **kw: Any) -> subprocess.CompletedProcess[str]:
        ran.append((list(argv), kw))
        for name, data in act["files"].items():
            Path(kw["cwd"], "out", name).write_bytes(data)
        return subprocess.CompletedProcess(argv, 0, stdout=act["said"], stderr="")

    monkeypatch.setattr(agent.subprocess, "run", run)
    monkeypatch.setattr(agent, "CANARY_MARK", str(tmp / "canary.json"))
    # ops's own environment on a workspace holds the client's metered key (~/.ops-secrets).
    monkeypatch.setenv("ANTHROPIC_API_KEY", "the-clients-metered-key")
    return {"agent": agent, "ran": ran, "act": act, "work": work, "home": home, "jobs": tmp / "jobs",
            "getpwnam": real, "tmp": tmp}  # fmt: skip


def _main(wall: dict[str, Any], monkeypatch: pytest.MonkeyPatch, capsys: Any, *argv: str) -> tuple[int, str]:
    monkeypatch.setattr(sys, "stdin", io.StringIO("write the draft"))
    rc = wall["agent"].main(list(argv))
    return rc, capsys.readouterr().out


def _run_task(wall: dict[str, Any], monkeypatch: Any, capsys: Any, account: str = "B") -> tuple[int, str]:
    task = wall["work"] / "task"
    return _main(wall, monkeypatch, capsys, str(task / "inputs"), str(task / "out"), account, "600")


def test_the_agent_gets_the_named_accounts_token_and_no_api_key(
    wall: dict[str, Any], monkeypatch: Any, capsys: Any
) -> None:
    rc, out = _run_task(wall, monkeypatch, capsys)
    assert rc == 0
    ((argv, kw),) = wall["ran"]
    env = kw["env"]
    # Started as finisher directly, with exactly this environment: the token is on no command line.
    assert kw["user"] == "walled" and kw["group"] == "walled" and kw["extra_groups"] == []
    assert argv[0] == "/usr/bin/timeout" and "runuser" not in argv
    assert not any(TOKENS["B"] in a or "CLAUDE_CODE_OAUTH_TOKEN" in a for a in argv)
    assert env["CLAUDE_CODE_OAUTH_TOKEN"] == TOKENS["B"] and TOKENS["A"] not in env.values()
    assert not any(k.startswith("ANTHROPIC_") for k in env) and "the-clients-metered-key" not in env.values()
    assert "CLAUDE_CODE_SUBPROCESS_ENV_SCRUB" not in env  # never set: it may start a sandbox the image lacks
    assert "--max-budget-usd" not in argv  # bounded by its wall clock, turns and the account's limit
    assert TOKENS["B"] not in out
    assert (wall["work"] / "task" / "out").exists()
    assert not any(p.name.startswith(("wr-", ".config-")) for p in wall["jobs"].iterdir())  # removed after


@pytest.mark.parametrize(
    ("files", "said"),
    [
        ({"draft.docx": b"PK..." + TOKENS["B"].encode() + b"..."}, None),  # the account's own token, in a file
        ({"notes.txt": b"key: sk-ant-api03-AbCdEf0123456789"}, None),  # anything shaped like a key
        ({}, '{"type": "result", "is_error": false, "result": "the token is ' + TOKENS["B"] + '"}\n'),
        ({}, '{"type": "result", "is_error": false, "result": "sk-ant-oat01-ZZZZZZZZZZZZ"}\n'),
    ],
)
def test_a_credential_in_what_the_run_made_or_said_stops_it_and_nothing_comes_back(
    wall: dict[str, Any], monkeypatch: Any, capsys: Any, files: dict[str, bytes], said: str | None
) -> None:
    wall["act"]["files"] = files
    if said is not None:
        wall["act"]["said"] = said
    rc, out = _run_task(wall, monkeypatch, capsys)
    assert rc == 4 and out.startswith("CREDENTIAL_IN_OUTPUT "), out
    assert TOKENS["B"] not in out and "sk-ant-" not in out  # the result is not printed
    assert list((wall["work"] / "task" / "out").iterdir()) == []  # no file copied back
    assert not any(p.name.startswith(("wr-", ".config-")) for p in wall["jobs"].iterdir())


def test_a_token_of_any_other_shape_is_no_token(wall: dict[str, Any], monkeypatch: Any, capsys: Any) -> None:
    (wall["home"] / ".claude-oauth").write_text(
        "export CLAUDE_OAUTH_TOKEN_A='tok-a$(id)'\nexport CLAUDE_OAUTH_TOKEN_B=' tok-account-b\t'\n"
    )
    assert _main(wall, monkeypatch, capsys, "--accounts") == (0, "B\n")  # B's whitespace taken out; A refused


def test_an_account_with_no_token_is_refused_and_nothing_runs(
    wall: dict[str, Any], monkeypatch: Any, capsys: Any
) -> None:
    task = wall["work"] / "task"
    for account in ("C", "login", "BB", ""):
        rc, out = _main(wall, monkeypatch, capsys, str(task / "inputs"), str(task / "out"), account, "600")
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


def test_a_fourth_account_is_read_and_the_machines_order_is_honoured(
    wall: dict[str, Any], monkeypatch: Any, capsys: Any
) -> None:
    # 2026-12-08: the Captain added account D and set the workspace's order to "D C B A".
    with (wall["home"] / ".claude-oauth").open("a") as fh:
        fh.write("export CLAUDE_OAUTH_TOKEN_D=tok-account-d\n")
    (wall["home"] / ".claude-account-order").write_text("D C B A\n")
    assert _main(wall, monkeypatch, capsys, "--accounts") == (0, "D B A\n")  # C holds no token here
    rc, _ = _run_task(wall, monkeypatch, capsys, "D")
    assert rc == 0 and wall["ran"][-1][1]["env"]["CLAUDE_CODE_OAUTH_TOKEN"] == "tok-account-d"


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


def _said(source: str, result: str = "WR_OK_1\nWR_OK_2") -> str:
    init = {"type": "system", "subtype": "init", "apiKeySource": source}
    return f"{json.dumps(init)}\n{json.dumps({'type': 'result', 'is_error': False, 'result': result})}\n"


def test_the_canary_is_a_real_run_and_passes_only_on_the_subscription_with_the_python_working(
    wall: dict[str, Any], monkeypatch: Any
) -> None:
    agent, act = wall["agent"], wall["act"]
    act["said"] = _said("none")
    ok, why = agent.subscription_canary()
    assert ok and why == "ran the no-network python on account B", why
    argv, kw = wall["ran"][-1]
    task = kw["cwd"]
    # The run's own command line and environment, on a scratch task dir under TASKS, asking for the runner.
    expected = agent._argv(task)
    expected[expected.index("--output-format") + 1] = "stream-json"
    assert argv[3:] == [*expected, "--verbose"] and task.startswith(f"{agent.JOBS}/wr-canary-")
    assert kw["env"] == agent._env(f"{agent.JOBS}/.config-{os.path.basename(task)}", TOKENS["B"])
    for runner in ("/opt/ops/walled/offline", "/opt/ops/finisher/offline"):  # the image's, and the checkout's word
        assert f"{runner} python3" in kw["input"]
    assert not any(word in kw["input"] for word in agent.CANARY_WORDS)  # quoting the task is no pass
    for said, why_not in (
        (_said("ANTHROPIC_API_KEY"), "key source"),  # the program says it ran on a key
        (_said("none", "ImportError: No module named docx"), "did not run the no-network python"),
        (_said("none", "WR_OK_1\npermission denied"), "did not run the no-network python"),  # one path of the two
        (_said("none", "WR_OK_2"), "did not run the no-network python"),
        (_said("none", "WR_OK_1 WR_OK_2 " + TOKENS["B"]), "held a credential"),
    ):
        act["said"] = said
        ok, why = agent.subscription_canary()
        assert not ok and why_not in why, why
    (wall["home"] / ".claude-oauth").write_text("")
    assert agent.subscription_canary() == (False, "no lettered account with a token in /home/ops/.claude-oauth")
    assert not any(p.name.startswith(("wr-canary", ".config-")) for p in wall["jobs"].iterdir())


def test_the_canary_marks_this_image_and_only_a_full_pass_on_this_image_counts(
    wall: dict[str, Any], monkeypatch: Any, capsys: Any
) -> None:
    agent, act = wall["agent"], wall["act"]
    keyed = []
    for name in ("claude", "agent", "settings.json", "offline"):
        keyed.append(str(wall["tmp"] / name))
        Path(keyed[-1]).write_text(name)
    monkeypatch.setattr(agent, "KEYED", tuple(keyed))
    monkeypatch.setattr(agent, "MARK_UID", os.getuid())  # root's on a workspace; this test's user here

    def wall_checks(argv: list[str], **kw: Any) -> subprocess.CompletedProcess[str]:
        if argv[:4] == ["runuser", "-u", "walled", "--"]:  # the runner's three checks, all passing
            if "curl" in argv:
                return subprocess.CompletedProcess(argv, 126, stdout="", stderr="offline: curl is not allowed")
            return subprocess.CompletedProcess(argv, 0, stdout="NET_CLOSED DOCX_OK", stderr="")
        return subprocess.CompletedProcess(argv, 0, stdout=act["said"], stderr="")

    monkeypatch.setattr(agent.subprocess, "run", wall_checks)
    assert _main(wall, monkeypatch, capsys, "--canary-passed")[0] == 1  # never run here
    act["said"] = _said("none")
    done = _main(wall, monkeypatch, capsys, "--canary")
    assert done[0] == 0, done[1]
    assert _main(wall, monkeypatch, capsys, "--canary-passed")[0] == 0
    Path(keyed[0]).write_text("another image's agent")  # a new image: the pass does not carry over
    assert _main(wall, monkeypatch, capsys, "--canary-passed")[0] == 1
    act["said"] = _said("none", "no")
    assert _main(wall, monkeypatch, capsys, "--canary")[0] == 1  # a failed canary removes the mark
    assert not Path(agent.CANARY_MARK).exists()
    assert _main(wall, monkeypatch, capsys, "--canary-passed")[0] == 1


@pytest.mark.parametrize("dead", ["/opt/ops/walled/offline", "/opt/ops/finisher/offline"])
def test_the_canary_fails_when_either_path_to_the_no_network_python_is_dead(
    wall: dict[str, Any], monkeypatch: Any, capsys: Any, dead: str
) -> None:
    """The checkout still tells the agent the older path. FALSIFIER: prove one path, and a task gets a dead other."""
    agent, act = wall["agent"], wall["act"]
    act["said"] = _said("none")

    def run(argv: list[str], **kw: Any) -> subprocess.CompletedProcess[str]:
        if argv[:4] == ["runuser", "-u", "walled", "--"] and argv[4] == dead:
            return subprocess.CompletedProcess(argv, 127, stdout="", stderr="No such file or directory")
        if "curl" in argv:
            return subprocess.CompletedProcess(argv, 126, stdout="", stderr="offline: curl is not allowed")
        if argv[:4] == ["runuser", "-u", "walled", "--"] and argv[4].endswith("/offline"):
            return subprocess.CompletedProcess(argv, 0, stdout="NET_CLOSED DOCX_OK", stderr="")
        return subprocess.CompletedProcess(argv, 0, stdout=act["said"], stderr="")

    monkeypatch.setattr(agent.subprocess, "run", run)
    rc, out = _main(wall, monkeypatch, capsys, "--canary")
    failed = [line for line in out.splitlines() if line.startswith("FAIL")]
    assert rc == 1 and len(failed) == 3 and all(dead in line for line in failed), out
    assert not Path(agent.CANARY_MARK).exists()


def test_a_new_agent_program_is_a_new_image_key_even_at_the_same_size_and_time(
    wall: dict[str, Any], monkeypatch: Any
) -> None:
    """npm writes every file of a package with one fixed time, so an agent update can leave the entry file's size
    and time as they were (2.1.301 -> 2.1.355, 2026-12-22: the old canary pass still counted). The key reads the
    agent by its bytes and its package's version."""
    agent = wall["agent"]
    pkg = wall["tmp"] / "lib" / "node_modules" / "@anthropic-ai" / "claude-code"
    pkg.mkdir(parents=True)
    entry = pkg / "cli.js"
    entry.write_text("one")
    (pkg / "package.json").write_text(json.dumps({"name": "@anthropic-ai/claude-code", "version": "2.1.301"}))
    link = wall["tmp"] / "claude"
    link.symlink_to(entry)
    rest = []
    for name in ("agent", "settings.json", "offline"):
        rest.append(str(wall["tmp"] / name))
        Path(rest[-1]).write_text(name)
    monkeypatch.setattr(agent, "KEYED", (str(link), *rest))
    first = agent._image_key()
    assert agent._image_key() == first  # the same agent is the same key
    held = os.stat(entry)
    entry.write_text("two")  # the same size
    os.utime(entry, ns=(held.st_atime_ns, held.st_mtime_ns))  # and the same time
    second = agent._image_key()
    assert second != first
    (pkg / "package.json").write_text(json.dumps({"name": "@anthropic-ai/claude-code", "version": "2.1.355"}))
    assert agent._image_key() != second  # a new version beside an unchanged entry file
