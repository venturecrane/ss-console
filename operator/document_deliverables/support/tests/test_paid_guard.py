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

from document_deliverables.support import paid_guard, rehearse_task
from document_deliverables.worker import worker_cli
from document_deliverables.support.paid_guard import PaidRunRefused, client_key_billing, refuse_on_client_key
from workspace_broker.model_call import KEY_ENV

PACKAGE = Path(paid_guard.__file__).resolve().parent
SYSTEM = PACKAGE.parent
#: What is not scanned: the runs' own engine, which the paid route starts, and tests, whose workers are stubs.
UNSCANNED = {"runs", "tests"}
#: A call that builds a real worker or model client: the agent (CliWorker, walled, WalledWorker), the
#: direct model port (for_workspace) or the wrapper's API client.
BUILDS = re.compile(r"(?<![\w.])(CliWorker|walled|WalledWorker|WrapperClient)\(|\bfor_workspace\(")
DEFINES = re.compile(r"^\s*(def|class)\s+(CliWorker|walled|WalledWorker|WrapperClient|for_workspace)\b")
METERED_WRAPPER = "#!/bin/sh\necho 'usage: walled-agent <in> <out> <budget_usd> <timeout_s>'\nexit 2\n"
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


def test_a_rehearsal_the_fix_was_not_built_from_never_starts_its_agent(machine: Path) -> None:
    """UNSEEN: a chronology's saved case, reached through rehearse_job's own main, on a Machine the marker alone
    names a client workspace. Its agent is a command that leaves a file when it runs: refused, the file is never
    made."""
    from document_deliverables.support.tests.test_case_folder import _case

    (machine / "marker").write_text("")
    case = _case(machine)
    ran = machine / "agent-ran"
    agent = machine / "agent.py"
    agent.write_text(f"from pathlib import Path\nPath({str(ran)!r}).write_text('ran')\n")
    argv = ["--kind", "medical_chronology", "--case", str(case), "--out", str(machine / "out"),
            "--state", str(machine / "state"), "--worker-cmd", f"{sys.executable} {agent}", "--timeout-s", "60"]  # fmt: skip
    with pytest.raises(PaidRunRefused, match="refused"):
        rehearse_task.main(argv)
    assert not ran.exists()


def _modules(system: Path) -> dict[str, Path]:
    """Every module of the system by its path in it, whatever folder it is in, a folder made later too."""
    at = {p.relative_to(system): p for p in sorted(system.rglob("*.py"))}
    return {str(n): p for n, p in at.items() if not UNSCANNED & set(n.parts[:-1])}


def _sources() -> dict[str, str]:
    return {name: p.read_text(encoding="utf-8") for name, p in _modules(SYSTEM).items()}


def _builders(sources: dict[str, str]) -> dict[str, str]:
    return {
        name: text
        for name, text in sources.items()
        if any(BUILDS.search(line) and not DEFINES.match(line) for line in text.splitlines())
    }


def _unguarded(sources: dict[str, str]) -> list[str]:
    return [
        name
        for name, text in _builders(sources).items()
        if "refuse_on_client_key(" not in text and not re.search(r"^PAID_ROUTE = True$", text, re.M)
    ]


def test_every_module_that_builds_a_real_worker_is_guarded_or_is_the_paid_route() -> None:
    """Structural: a tool added later that builds an agent or a model client must call the guard, or say in
    its own module that it is the paid route. No list of modules is kept here: each module declares itself."""
    builders = _builders(_sources())
    assert {"coordinator/seat_task.py", "worker/worker_cli.py"} <= set(builders), (
        "no worker found: the pattern is broken"
    )
    assert _unguarded(builders) == []


@pytest.mark.parametrize(
    "folder", [".", "checker", "coordinator/limit", "delivery", "lead", "seat/calls", "new_folder"]
)
def test_an_unguarded_paid_caller_is_found_in_every_folder(tmp_path: Path, folder: str) -> None:
    """Planted beside a guarded module of the same name elsewhere, which does not hide it. FALSIFIER: name the folders."""
    planted = tmp_path / folder / "planted.py"
    for at, text in ((planted, ""), (tmp_path / "support/planted.py", "refuse_on_client_key('x')\n")):
        at.parent.mkdir(parents=True, exist_ok=True)
        at.write_text(f"{text}worker = CliWorker(())\n")
    laid = {name: p.read_text(encoding="utf-8") for name, p in _modules(tmp_path).items()}
    assert _unguarded(laid) == [str(planted.relative_to(tmp_path))]


AGENT = PACKAGE.parents[1] / "ops-machine" / "bin" / "walled-agent"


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
