"""A run that meets its account's usage limit goes on the next account, inside one worker run."""

from __future__ import annotations

import os
import sys
from pathlib import Path

from document_deliverables.coordinator import limit
from document_deliverables.runs.ports.worker import WorkerReply
from document_deliverables.support.worker_cli import CliWorker

#: Fails as Claude does on a used-up account when run on any account in USED; otherwise makes a file.
PROGRAM = """\
import json, os, re, sys
from pathlib import Path
task = sys.stdin.read()
out = Path(re.search(r"Your out folder \\(write only here\\): (.+)", task).group(1).strip())
account = os.environ.get("OPS_CLAUDE_ACCOUNT_ORDER", "")
if account in os.environ.get("USED", "").split():
    (out / "half.docx").write_bytes(b"cut short")
    print(json.dumps({"is_error": True, "result": "You've hit your weekly limit, resets Dec 10, 10am", "total_cost_usd": 0.25}))
    sys.exit(1)
went_on = "Do not start again from nothing" in task and (out / "half.docx").exists()
(out / f"made on {account}.docx").write_bytes(b"PK went on" if went_on else b"PK")
print(json.dumps({"type": "result", "subtype": "success", "is_error": False, "total_cost_usd": 0.5}))
"""


class FakeAccounts:
    def __init__(self, order: list[str]) -> None:
        self.order = order
        self.marked: list[tuple[str, str]] = []

    def next(self, tried: list[str]) -> str | None:
        used = {a for a, _ in self.marked}
        return next((a for a in self.order if a not in tried and a not in used), None)

    def mark(self, account: str, text: str) -> None:
        self.marked.append((account, text))

    def env(self, account: str) -> dict[str, str]:
        return {**os.environ, "OPS_CLAUDE_ACCOUNT_ORDER": account}


def _run(tmp: Path, used: str) -> tuple[WorkerReply, FakeAccounts]:
    (tmp / "program.py").write_text(PROGRAM)
    (tmp / "out").mkdir()
    accounts = FakeAccounts(["C", "B", "A"])
    os.environ["USED"] = used
    try:
        task = {
            "brief": "b",
            "inputs_dir": str(tmp),
            "out_dir": str(tmp / "out"),
            "limits": {"max_cost_micros": 1, "timeout_s": 30},
        }
        reply = CliWorker(f"{sys.executable} {tmp / 'program.py'}", accounts=accounts).run("k", task)  # type: ignore[arg-type]
    finally:
        del os.environ["USED"]
    return reply, accounts


def test_a_used_up_account_is_marked_and_the_run_goes_on_the_next(tmp_path: Path) -> None:
    reply, accounts = _run(tmp_path, "C")
    # The next account goes on from what the cut-short run wrote, and is told so (2026-12-11).
    assert reply.ok and [f["name"] for f in reply.files] == ["half.docx", "made on B.docx"]
    assert (tmp_path / "out" / "made on B.docx").read_bytes() == b"PK went on"
    assert [a for a, _ in accounts.marked] == ["C"] and "resets Dec 10" in accounts.marked[0][1]
    assert reply.usage_micros == 750_000  # both tries' usage


def test_every_account_used_up_is_usage_limit_with_nothing_made(tmp_path: Path) -> None:
    reply, accounts = _run(tmp_path, "C B A")
    assert reply.error_code == "usage_limit" and reply.files == []
    assert [a for a, _ in accounts.marked] == ["C", "B", "A"]


def test_the_default_agent_is_unmetered_and_never_sees_a_metered_key(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    # 2026-12-10: subscription runs recorded notional dollars in the ledger: CliWorker never said metered = False.
    from document_deliverables.runs.ports.worker import metered
    from document_deliverables.support import worker_cli

    seen: list[dict[str, str] | None] = []

    def execute(argv, stdin, cwd, timeout_s, env=None):  # type: ignore[no-untyped-def]
        seen.append(env)
        return 0, "{}"

    monkeypatch.setattr(worker_cli, "_execute", execute)
    key = worker_cli.METERED_KEYS[0]  # the metered key's name, kept in one place
    monkeypatch.setenv(key, "sk-test-not-a-real-key")
    task = {"out_dir": str(tmp_path / "out"), "inputs_dir": str(tmp_path), "brief": "b", "reads": [],
            "limits": {"timeout_s": 60, "max_cost_micros": 1_000_000}}  # fmt: skip
    (tmp_path / "out").mkdir()
    worker = worker_cli.CliWorker(None)
    assert metered(worker) is False
    worker._once(task, None)  # type: ignore[arg-type]
    assert seen[0] is not None and key not in seen[0]
    assert metered(worker_cli.CliWorker("some-wrapper --flag")) is True  # a command as written may bill anything


def _task(tmp_path: Path, **limits: int) -> dict[str, object]:
    return {"out_dir": str(tmp_path / "out"), "inputs_dir": str(tmp_path), "brief": "b", "reads": [],
            "limits": {"timeout_s": 60, **limits}}  # fmt: skip


def test_an_unmetered_runs_command_carries_the_steps_ceiling_never_its_zero_reservation(tmp_path: Path) -> None:
    # 2026-12-10: --max-budget-usd 0.00 ended every subscription run bad_exit.
    from document_deliverables.support import worker_cli

    argv = worker_cli.default_command(_task(tmp_path, max_cost_micros=0, budget_micros=3_000_000))  # type: ignore[arg-type]
    assert argv[argv.index("--max-budget-usd") + 1] == "3.00"


def test_a_metered_runs_command_is_unchanged(tmp_path: Path) -> None:
    from document_deliverables.support import worker_cli

    for limits in ({"max_cost_micros": 2_500_000}, {"max_cost_micros": 2_500_000, "budget_micros": 2_500_000}):
        argv = worker_cli.default_command(_task(tmp_path, **limits))  # type: ignore[arg-type]
        assert argv[argv.index("--max-budget-usd") + 1] == "2.50"
    walled = worker_cli.metered_walled_command(_task(tmp_path, max_cost_micros=0, budget_micros=900_000_000))  # type: ignore[arg-type]
    assert walled[-2] == f"{limit.WALLED_AGENT_LIMIT_USD:.2f}"  # the wrapper's own ceiling still caps it


def test_a_task_that_names_its_model_runs_on_it_in_every_command(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """The drafting cost build (2026-12-11): every drafting run names its model (documents/models.py)."""
    from document_deliverables.support import worker_cli

    named = {**_task(tmp_path, max_cost_micros=1_000_000), "model": "claude-opus-5-5"}
    argv = worker_cli.default_command(named)  # type: ignore[arg-type]
    assert argv[argv.index("--model") + 1] == "claude-opus-5-5" and argv.index("--model") < argv.index("--add-dir")
    assert worker_cli.metered_walled_command(named)[-1] == "claude-opus-5-5"  # type: ignore[arg-type]
    assert worker_cli.walled_command(named, "B")[-1] == "claude-opus-5-5"  # type: ignore[arg-type]
    plain = _task(tmp_path, max_cost_micros=1_000_000)
    assert "--model" not in worker_cli.default_command(plain)  # type: ignore[arg-type]
    assert worker_cli.metered_walled_command(plain)[-1] == "60"  # type: ignore[arg-type]
    # A wrapper older than the setting (the image behind main's checkout) is given no model, never refused.
    worker = worker_cli.WalledWorker()
    worker._wall = worker_cli.METERED
    monkeypatch.setattr(worker, "takes_model", lambda: False)
    assert worker.argv(named)[-1] == "60"  # type: ignore[arg-type]
    monkeypatch.setattr(worker, "takes_model", lambda: True)
    assert worker.argv(named)[-1] == "claude-opus-5-5"  # type: ignore[arg-type]
