"""The one guard (paid_guard.py): no replay, rehearsal or score tool starts a model run that bills a client's key.

Every value here is invented: the key, the matter number, the request, the case. The billing sources are the
ones the walled wrapper and the claude shim decide by (the tool secrets file, the workspace marker, the
wrapper's own ``--accounts`` answer), each laid out in a scratch folder.
"""

from __future__ import annotations

import importlib.machinery
import importlib.util
import os
import pwd
import re
import sys
from pathlib import Path

import pytest

from workrunner_adapters import handover_score, paid_guard, rehearse_job, worker_cli
from workrunner_adapters.paid_guard import PaidRunRefused, client_key_billing, refuse_on_client_key
from workspace_broker.model_call import KEY_ENV

PACKAGE = Path(paid_guard.__file__).resolve().parent
#: A call that builds a real worker or model client: the agent (CliWorker, walled, WalledWorker), the
#: direct model port (for_workspace) or the wrapper's API client.
BUILDS = re.compile(r"(?<![\w.])(CliWorker|walled|WalledWorker|WrapperClient)\(|\bfor_workspace\(")
DEFINES = re.compile(r"^\s*(def|class)\s+(CliWorker|walled|WalledWorker|WrapperClient|for_workspace)\b")
METERED_WRAPPER = "#!/bin/sh\necho 'usage: workrunner-agent <in> <out> <budget_usd> <timeout_s>'\nexit 2\n"
SUBSCRIPTION_WRAPPER = "#!/bin/sh\necho 'A B'\nexit 0\n"


@pytest.fixture
def machine(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """A Machine with no client key, no marker and no wrapper; each test adds the one source it is about."""
    home = tmp_path / "home"
    home.mkdir()
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.setenv(paid_guard.MARKER_ENV, str(tmp_path / "marker"))
    monkeypatch.setattr(worker_cli, "WALLED_AGENT", (str(tmp_path / "no-wrapper"),))
    return tmp_path


def _wrapper(folder: Path, body: str) -> Path:
    path = folder / "wrapper"
    path.write_text(body)
    path.chmod(0o755)
    return path


def test_a_machine_with_no_client_key_lets_a_rehearsal_run(machine: Path) -> None:
    assert client_key_billing() == ""
    refuse_on_client_key("an invented tool")  # nothing raised


@pytest.mark.parametrize("line", [f"export {KEY_ENV}=sk-invented-0000", f"export {KEY_ENV}='invented'"])
def test_the_tool_secrets_file_holding_a_key_refuses(machine: Path, line: str) -> None:
    (machine / "home" / ".ops-secrets").write_text(f"export OTHER=1\n{line}\n")
    assert "secrets file" in client_key_billing()
    with pytest.raises(PaidRunRefused, match="an invented tool refused.*At \\$0 instead: the stub worker"):
        refuse_on_client_key("an invented tool")


def test_an_empty_key_line_or_another_variable_is_no_key(machine: Path) -> None:
    (machine / "home" / ".ops-secrets").write_text(f"export {KEY_ENV}=\nexport SOME_OTHER_KEY=invented\n")
    assert client_key_billing() == ""


def test_the_workspace_marker_refuses_with_no_key_written_yet(machine: Path) -> None:
    (machine / "marker").write_text("")
    assert "marked a client workspace" in client_key_billing()


def test_the_wrapper_answering_metered_refuses_and_a_subscription_wrapper_does_not(machine: Path) -> None:
    metered = _wrapper(machine, METERED_WRAPPER)
    assert "metered key" in client_key_billing(agent=(str(metered),))
    subscription = _wrapper(machine, SUBSCRIPTION_WRAPPER)
    assert client_key_billing(agent=(str(subscription),)) == ""


def test_handover_score_read_is_refused_before_any_case_is_read(machine: Path, monkeypatch) -> None:
    """The tool the fix was built from: ``--read`` was documented $0 and ran the walled agent on the key."""
    (machine / "home" / ".ops-secrets").write_text(f"export {KEY_ENV}=sk-invented-1111\n")
    cases = machine / "cases"
    cases.mkdir()
    monkeypatch.setattr(handover_score, "score", lambda *a, **k: pytest.fail("a case was read"))
    with pytest.raises(PaidRunRefused, match="handover_score --read refused.*check-<name>.json"):
        handover_score.main([str(cases), "--read"])


def test_handover_score_without_read_still_scores_on_a_client_key(machine: Path) -> None:
    (machine / "home" / ".ops-secrets").write_text(f"export {KEY_ENV}=sk-invented-2222\n")
    (machine / "cases").mkdir()
    assert handover_score.main([str(machine / "cases")]) == 1  # no cases: a fail, never a refusal


def test_a_rehearsal_the_fix_was_not_built_from_never_starts_its_agent(machine: Path) -> None:
    """UNSEEN: the matter-documents rehearsal (records_rehearsal.py), reached through rehearse_job's own main,
    on a Machine the marker alone names a client workspace. Its agent is a command that leaves a file when it
    runs: refused, the file is never made."""
    (machine / "marker").write_text("")
    src = machine / "src"
    src.mkdir()
    (src / "invented-notes.txt").write_text("Invented notes.")
    (machine / "ask.txt").write_text("Please send me the invented notes.")
    ran = machine / "agent-ran"
    agent = machine / "agent.py"
    agent.write_text(f"from pathlib import Path\nPath({str(ran)!r}).write_text('ran')\n")
    argv = ["--kind", "matter_documents", "--src", str(src), "--ask-file", str(machine / "ask.txt"),
            "--matter", "00-0000", "--out", str(machine / "out"), "--state", str(machine / "state"),
            "--worker-cmd", f"{sys.executable} {agent}", "--timeout-s", "60"]  # fmt: skip
    with pytest.raises(PaidRunRefused, match="rehearse_job --kind matter_documents refused"):
        rehearse_job.main(argv)
    assert not ran.exists()


def _sources() -> dict[str, str]:
    return {p.stem: p.read_text(encoding="utf-8") for p in sorted(PACKAGE.glob("*.py"))}


def test_every_module_that_builds_a_real_worker_is_guarded_or_is_the_paid_route() -> None:
    """Structural: a tool added later that builds an agent or a model client must call the guard, or say in
    its own module that it is the paid route. No list of modules is kept here: each module declares itself."""
    builders = {
        name: text
        for name, text in _sources().items()
        if any(BUILDS.search(line) and not DEFINES.match(line) for line in text.splitlines())
    }
    assert builders, "the scan found no module that builds a worker: the pattern is broken"
    unguarded = [
        name
        for name, text in builders.items()
        if "refuse_on_client_key(" not in text and not re.search(r"^PAID_ROUTE = True$", text, re.M)
    ]
    assert unguarded == []


AGENT = PACKAGE.parent / "ops-machine" / "bin" / "workrunner-agent"


@pytest.mark.parametrize(
    "text",
    [f"export {KEY_ENV}=sk-invented-3333\n", f"export {KEY_ENV}='sk-invented-4444'\n", f"export {KEY_ENV}=\n",
     "export OTHER_NAME=sk-invented-5555\n", f"# export {KEY_ENV}=sk-invented-6666\n", ""],
)  # fmt: skip
def test_the_guard_and_the_wrapper_agree_on_whether_a_secrets_file_holds_the_client_key(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, text: str
) -> None:
    """The guard reads the source the walled wrapper bills by: both run on the same invented secrets files."""
    loader = importlib.machinery.SourceFileLoader("workrunner_agent_guard", str(AGENT))
    spec = importlib.util.spec_from_loader("workrunner_agent_guard", loader)
    assert spec is not None
    agent = importlib.util.module_from_spec(spec)
    loader.exec_module(agent)
    secrets = tmp_path / ".ops-secrets"
    secrets.write_text(text)
    monkeypatch.setattr(agent, "OPS_USER", pwd.getpwuid(os.getuid()).pw_name)
    monkeypatch.setattr(agent, "SECRETS", str(secrets))
    marker = tmp_path / "no-marker"
    wrapper_bills_key = agent.client_key() is not None
    guard_bills_key = bool(client_key_billing(secrets=secrets, marker=marker, agent=(str(tmp_path / "none"),)))
    assert guard_bills_key == wrapper_bills_key
