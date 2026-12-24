"""On a client workspace the walled agent's wrapper runs the agent on that client's own metered key and on
nothing else (the Captain, 2026-12-11: "yes, move the workspace to API billing"): the key goes to the agent in
its environment alone, under a dollar cap, with no subscription token, even when the Machine still holds
account tokens and ops's own environment carries one; it answers ``--accounts`` with the metered usage line
the runner reads as "pass a budget, count the cost"; and its canary passes only on the key.

A Machine is a client workspace when ops's tool secrets file holds the key, never because of a name. The
Machine here is made up; every value is a test string.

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
sys.path.insert(0, str(Path(__file__).resolve().parents[3]))
from workrunner_adapters.accounts import METERED, WallAccounts  # noqa: E402 - imported after the sys.path line above, which makes the runner importable

#: Made-up credentials: the test only checks where they go.
KEY = "sk-ant-api03-test-client-key-0123456789"
#: The real subprocess.run: the fixture stands in for it (one module object, the wrapper's and this test's).
REAL_RUN = subprocess.run
TOKENS = {"A": "tok-account-a", "B": "tok-account-b"}


def _module() -> ModuleType:
    loader = importlib.machinery.SourceFileLoader("workrunner_agent_key", str(AGENT))
    spec = importlib.util.spec_from_loader("workrunner_agent_key", loader)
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
    # The client's key, as the entrypoint writes it (printf %q), beside the other tool secrets.
    (home / ".ops-secrets").write_text(f"export OPS_SEAT_APP=seat-x\nexport ANTHROPIC_API_KEY={KEY}\n")
    # A variation the change was not built from: the Machine still holds the subscription tokens.
    (home / ".claude-oauth").write_text("".join(f"export CLAUDE_OAUTH_TOKEN_{a}={t}\n" for a, t in TOKENS.items()))
    work = tmp / "workrunner"
    (work / "job" / "inputs").mkdir(parents=True)
    (work / "job" / "inputs" / "matter.pdf").write_bytes(b"%PDF")
    (work / "job" / "out").mkdir()
    (tmp / "jobs").mkdir()
    monkeypatch.setattr(agent, "OPS_USER", me.pw_name)
    monkeypatch.setattr(agent, "SECRETS", str(home / ".ops-secrets"))
    monkeypatch.setattr(agent, "OAUTH", str(home / ".claude-oauth"))
    monkeypatch.setattr(agent, "ORDER", str(home / ".claude-account-order"))
    monkeypatch.setattr(agent, "OPS_WORK", f"{work}/")
    monkeypatch.setattr(agent, "JOBS", str(tmp / "jobs"))
    monkeypatch.setattr(
        agent.pwd, "getpwnam", lambda name: me if name in ("finisher", "ops", me.pw_name) else real(name)
    )
    monkeypatch.setattr(agent.os, "geteuid", lambda: 0)
    monkeypatch.setattr(agent.os.path, "ismount", lambda path: True)
    ran: list[tuple[list[str], dict[str, Any]]] = []
    act: dict[str, Any] = {"files": {}, "said": '{"type": "result", "is_error": false, "result": "done"}\n'}

    def run(argv: list[str], **kw: Any) -> subprocess.CompletedProcess[str]:
        ran.append((list(argv), kw))
        for name, data in act["files"].items():
            Path(kw["cwd"], "out", name).write_bytes(data)
        return subprocess.CompletedProcess(argv, 0, stdout=act["said"], stderr="")

    monkeypatch.setattr(agent.subprocess, "run", run)
    monkeypatch.setattr(agent, "CANARY_MARK", str(tmp / "canary.json"))
    # ops's own environment holding a subscription token never reaches the agent.
    monkeypatch.setenv("CLAUDE_CODE_OAUTH_TOKEN", "tok-in-ops-env")
    return {"agent": agent, "ran": ran, "act": act, "work": work, "home": home, "jobs": tmp / "jobs", "tmp": tmp}


def _main(wall: dict[str, Any], monkeypatch: Any, capsys: Any, *argv: str) -> tuple[int, str]:
    monkeypatch.setattr(sys, "stdin", io.StringIO("write the draft"))
    rc = wall["agent"].main(list(argv))
    return rc, capsys.readouterr().out


def _run_job(wall: dict[str, Any], monkeypatch: Any, capsys: Any, budget: str = "12.50") -> tuple[int, str]:
    job = wall["work"] / "job"
    return _main(wall, monkeypatch, capsys, str(job / "inputs"), str(job / "out"), budget, "600")


def test_the_agent_runs_on_the_client_key_under_the_budget_and_never_a_token(
    wall: dict[str, Any], monkeypatch: Any, capsys: Any
) -> None:
    rc, out = _run_job(wall, monkeypatch, capsys)
    assert rc == 0, out
    ((argv, kw),) = wall["ran"]
    env = kw["env"]
    assert kw["user"] == "finisher" and argv[0] == "/usr/bin/timeout"
    assert env["ANTHROPIC_API_KEY"] == KEY
    assert not any("OAUTH" in k or k == "ANTHROPIC_AUTH_TOKEN" for k in env)
    assert not any(t in env.values() for t in [*TOKENS.values(), "tok-in-ops-env"])
    assert env["CLAUDE_CONFIG_DIR"].startswith(f"{wall['jobs']}/.config-wr-")  # its own, holding no login
    # The key is on no command line; the dollar cap is.
    assert not any(KEY in a for a in argv)
    assert argv[argv.index("--max-budget-usd") + 1] == "12.50"
    assert KEY not in out
    assert not any(p.name.startswith(("wr-", ".config-")) for p in wall["jobs"].iterdir())


def test_it_answers_accounts_with_the_metered_usage_line_the_runner_reads_as_metered(
    wall: dict[str, Any], monkeypatch: Any, capsys: Any
) -> None:
    rc, out = _main(wall, monkeypatch, capsys, "--accounts")
    assert rc == 2 and out.startswith("CLIENT_KEY ") and not any(a in out.split() for a in TOKENS)
    # The runner's own reader of that answer, given exactly this wrapper's line and exit.
    monkeypatch.setattr(subprocess, "run", REAL_RUN)
    fake = [sys.executable, "-c", f"print({wall['agent'].CLIENT_KEY_USAGE!r}); raise SystemExit(2)"]
    assert WallAccounts.probe_wall(fake) == (METERED, None)


def test_an_account_or_a_budget_out_of_bounds_is_refused_and_nothing_runs(
    wall: dict[str, Any], monkeypatch: Any, capsys: Any
) -> None:
    rc, out = _run_job(wall, monkeypatch, capsys, "B")
    assert rc == 2 and out.startswith("CLIENT_KEY_ONLY "), out
    for budget in ("0", "-1", "50.01", "dollars"):
        rc, out = _run_job(wall, monkeypatch, capsys, budget)
        assert rc == 2 and out.startswith("REFUSED_HERE "), (budget, out)
    assert wall["ran"] == [] and list(wall["jobs"].iterdir()) == []


def test_the_key_in_what_the_run_made_stops_it_and_nothing_comes_back(
    wall: dict[str, Any], monkeypatch: Any, capsys: Any
) -> None:
    wall["act"]["files"] = {"draft.docx": b"PK..." + KEY.encode()}
    rc, out = _run_job(wall, monkeypatch, capsys)
    assert rc == 4 and out.startswith("CREDENTIAL_IN_OUTPUT ") and KEY not in out
    assert list((wall["work"] / "job" / "out").iterdir()) == []


def test_a_linked_secrets_file_is_never_read_so_no_key_is_taken_from_it(
    wall: dict[str, Any], monkeypatch: Any, capsys: Any
) -> None:
    secrets_file = wall["home"] / ".ops-secrets"
    secrets_file.rename(wall["home"] / "elsewhere")
    secrets_file.symlink_to(wall["home"] / "elsewhere")
    assert wall["agent"].client_key() is None
    assert _main(wall, monkeypatch, capsys, "--accounts") == (0, "B A\n")  # SMD's own Machine's answer


def _said(source: str, result: str = "WR_OK") -> str:
    init = {"type": "system", "subtype": "init", "apiKeySource": source}
    return f"{json.dumps(init)}\n{json.dumps({'type': 'result', 'is_error': False, 'result': result})}\n"


def test_the_key_canary_passes_only_when_the_agent_says_it_ran_on_the_key(
    wall: dict[str, Any], monkeypatch: Any
) -> None:
    agent, act = wall["agent"], wall["act"]
    act["said"] = _said("ANTHROPIC_API_KEY")
    assert agent.key_canary(KEY) == (True, "ran the no-network python on the client's key")
    argv, kw = wall["ran"][-1]
    assert argv[argv.index("--max-budget-usd") + 1] == f"{agent.CANARY_BUDGET_USD:.2f}"
    assert kw["env"]["ANTHROPIC_API_KEY"] == KEY and "CLAUDE_CODE_OAUTH_TOKEN" not in kw["env"]
    for said, why_not in (
        (_said("none"), "not the client's key"),  # it ran on a login or a token
        (_said("/login managed key"), "not the client's key"),
        (_said("ANTHROPIC_API_KEY", "ImportError: docx"), "did not run the no-network python"),
        (_said("ANTHROPIC_API_KEY", "WR_OK " + KEY), "held a credential"),
    ):
        act["said"] = said
        ok, why = agent.key_canary(KEY)
        assert not ok and why_not in why, why


def test_a_pass_on_the_subscription_never_counts_for_the_client_key(
    wall: dict[str, Any], monkeypatch: Any, capsys: Any
) -> None:
    agent, act = wall["agent"], wall["act"]
    keyed = []
    for name in ("claude", "agent", "settings.json", "offline"):
        keyed.append(str(wall["tmp"] / name))
        Path(keyed[-1]).write_text(name)
    monkeypatch.setattr(agent, "KEYED", tuple(keyed))
    monkeypatch.setattr(agent, "MARK_UID", os.getuid())
    monkeypatch.setattr(agent, "READ_SETTINGS", str(Path(__file__).resolve().parents[1] / "reader-settings.json"))

    def wall_checks(argv: list[str], **kw: Any) -> subprocess.CompletedProcess[str]:
        if argv[:4] == ["runuser", "-u", "finisher", "--"]:
            if "curl" in argv:
                return subprocess.CompletedProcess(argv, 126, stdout="", stderr="offline: curl is not allowed")
            return subprocess.CompletedProcess(argv, 0, stdout="NET_CLOSED DOCX_OK", stderr="")
        return subprocess.CompletedProcess(argv, 0, stdout=act["said"], stderr="")

    monkeypatch.setattr(agent.subprocess, "run", wall_checks)
    secrets_file = wall["home"] / ".ops-secrets"
    held = secrets_file.read_text()
    secrets_file.write_text("export OPS_SEAT_APP=seat-x\n")  # no key: SMD's own Machine
    act["said"] = _said("none")
    assert _main(wall, monkeypatch, capsys, "--canary")[0] == 0
    assert _main(wall, monkeypatch, capsys, "--canary-passed")[0] == 0
    secrets_file.write_text(held)  # the same image, now a client workspace
    assert _main(wall, monkeypatch, capsys, "--canary-passed")[0] == 1
    rc, out = _main(wall, monkeypatch, capsys, "--canary")
    assert rc == 1 and "FAIL workrunner-agent: the agent runs on the client's key" in out  # said "none"
    act["said"] = _said("ANTHROPIC_API_KEY")
    rc, out = _main(wall, monkeypatch, capsys, "--canary")
    assert rc == 0 and "PASS workrunner-agent: the agent runs on the client's key, no subscription token" in out
    assert _main(wall, monkeypatch, capsys, "--canary-passed")[0] == 0


def test_a_client_workspace_that_lost_its_key_refuses_everything_and_never_runs_on_a_token(
    wall: dict[str, Any], monkeypatch: Any, capsys: Any
) -> None:
    agent = wall["agent"]
    marker = wall["tmp"] / "smd-ops-workspace"
    marker.write_text("some-client\n")
    monkeypatch.setattr(agent, "WORKSPACE_MARKER", str(marker))
    (wall["home"] / ".ops-secrets").write_text("export OPS_SEAT_APP=seat-x\n")  # the key is gone; tokens stay
    # A pass on the subscription from before is on record: it must not count now.
    monkeypatch.setattr(agent, "canary_passed", lambda: True)
    rc, out = _main(wall, monkeypatch, capsys, "--accounts")
    assert rc == agent.NO_CLIENT_KEY_EXIT == 5 and out.startswith("NO_CLIENT_KEY ")
    assert not any(t in out for t in TOKENS.values())
    for account in ("A", "B", "12.50"):
        rc, out = _run_job(wall, monkeypatch, capsys, account)
        assert rc == 5 and out.startswith("NO_CLIENT_KEY "), (account, out)
    assert _main(wall, monkeypatch, capsys, "--canary-passed")[0] == 1
    rc, out = _main(wall, monkeypatch, capsys, "--canary")
    assert rc == 1 and out.startswith("FAIL ")
    assert wall["ran"] == []  # nothing ran, on no token and no key
    # The runner reads that answer as no answer: nothing starts, never the subscription path.
    monkeypatch.setattr(subprocess, "run", REAL_RUN)
    fake = [sys.executable, "-c", "print('NO_CLIENT_KEY x'); raise SystemExit(5)"]
    assert WallAccounts.probe_wall(fake) == ("unknown", None)


def test_the_model_the_runner_names_reaches_the_agent_and_a_bad_name_is_refused(
    wall: dict[str, Any], monkeypatch: Any, capsys: Any
) -> None:
    """The drafting cost build (2026-12-11): each run names its model, as the wrapper's optional fifth argument.
    A wrapper that takes it says so (``--takes-model``), so a runner ahead of the image never breaks a run."""
    rc, out = _main(wall, monkeypatch, capsys, "--takes-model")
    assert rc == 0 and wall["agent"].TAKES_MODEL in out
    job = wall["work"] / "job"
    folders = (str(job / "inputs"), str(job / "out"), "12.50", "600")
    rc, out = _main(wall, monkeypatch, capsys, *folders, "claude-opus-5-5")
    assert rc == 0, out
    ((argv, _kw),) = wall["ran"]
    assert argv[argv.index("--model") + 1] == "claude-opus-5-5"
    for bad in ("--settings", "opus;rm", "a" * 70):
        rc, out = _main(wall, monkeypatch, capsys, *folders, bad)
        assert rc == 2 and out.startswith("REFUSED_HERE "), bad
    assert len(wall["ran"]) == 1


def test_with_no_model_named_the_agent_runs_on_its_own_choice_as_before(
    wall: dict[str, Any], monkeypatch: Any, capsys: Any
) -> None:
    rc, out = _run_job(wall, monkeypatch, capsys)
    assert rc == 0, out
    ((argv, _kw),) = wall["ran"]
    assert "--model" not in argv


def _reads(wall: dict[str, Any], monkeypatch: Any, text: str | None = None) -> Path:
    settings = wall["tmp"] / "reader-settings.json"
    shipped = Path(__file__).resolve().parents[1] / "reader-settings.json"
    settings.write_text(text if text is not None else shipped.read_text())
    settings.chmod(0o644)
    monkeypatch.setattr(wall["agent"], "READ_SETTINGS", str(settings))
    monkeypatch.setattr(wall["agent"], "MARK_UID", os.getuid())
    return settings


def test_a_reader_has_the_reading_tools_alone_and_nothing_it_leaves_comes_back(
    wall: dict[str, Any], monkeypatch: Any, capsys: Any
) -> None:
    settings = _reads(wall, monkeypatch)
    wall["act"]["files"] = {"left.txt": b"x"}
    job = wall["work"] / "job"
    said = _main(wall, monkeypatch, capsys, "--read-only", str(job / "inputs"), str(job / "out"), "3.00", "60", "m-1")
    assert said[0] == 0 and '"done"' in said[1]
    ((argv, kw),) = wall["ran"]
    assert argv[argv.index("--tools") + 1] == "Read,Glob,Grep"
    assert argv[argv.index("--settings") + 1] == str(settings)
    allowed = argv[argv.index("--allowedTools") + 1 : argv.index("--disallowedTools")]
    assert allowed == [f"{t}(/{kw['cwd']}/**)" for t in ("Read", "Glob", "Grep")]
    refused = argv[argv.index("--disallowedTools") + 1 : argv.index("--output-format")]
    assert {"Write", "Edit", "Bash"} <= set(refused)
    assert argv[argv.index("--max-budget-usd") + 1] == "3.00" and argv[argv.index("--model") + 1] == "m-1"
    assert argv[:3] == ["/usr/bin/timeout", "--kill-after=30", "60"]
    assert kw["user"] == "finisher" and kw["env"]["ANTHROPIC_API_KEY"] == KEY
    assert list((job / "out").iterdir()) == [] and list(wall["jobs"].iterdir()) == []


def _letting_in(tool: str) -> str:
    shipped = json.loads((Path(__file__).resolve().parents[1] / "reader-settings.json").read_text())
    shipped["permissions"]["deny"].remove(tool)
    return json.dumps(shipped)


@pytest.mark.parametrize(
    "fault", ["absent", "another's", "anyone may write it", "a link", "not json", "Write", "Edit", "Bash"]
)
def test_a_reader_whose_settings_let_a_writer_in_or_are_not_roots_never_runs_and_fails_the_canary(
    wall: dict[str, Any], monkeypatch: Any, capsys: Any, fault: str
) -> None:
    agent = wall["agent"]
    text = "{" if fault == "not json" else _letting_in(fault) if fault in ("Write", "Edit", "Bash") else None
    settings = _reads(wall, monkeypatch, text)
    if fault == "absent":
        settings.unlink()
    elif fault == "another's":
        monkeypatch.setattr(agent, "MARK_UID", os.getuid() + 1)
    elif fault == "anyone may write it":
        settings.chmod(0o666)
    elif fault == "a link":
        settings.rename(wall["tmp"] / "elsewhere")
        settings.symlink_to(wall["tmp"] / "elsewhere")
    job = wall["work"] / "job"
    rc, out = _main(wall, monkeypatch, capsys, "--read-only", str(job / "inputs"), str(job / "out"), "3.00", "60")
    assert rc == 2 and out.startswith("REFUSED_HERE a reader does not run") and wall["ran"] == []
    # A run that writes is not a reader: it goes on as it always has.
    assert _run_job(wall, monkeypatch, capsys)[0] == 0
    rc, out = _main(wall, monkeypatch, capsys, "--canary")
    assert rc == 1 and "FAIL workrunner-agent: a reader has no tool that writes" in out
