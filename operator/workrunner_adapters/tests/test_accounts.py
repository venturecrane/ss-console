"""A run that meets its account's usage limit goes on the next account, inside one worker run."""

from __future__ import annotations

import os
import sys
from pathlib import Path

from workrunner.ports.worker import WorkerReply
from workrunner_adapters.worker_cli import CliWorker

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
(out / f"made on {account}.docx").write_bytes(b"PK")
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
    assert reply.ok and [f["name"] for f in reply.files] == ["made on B.docx"]  # the cut-short file is gone
    assert [a for a, _ in accounts.marked] == ["C"] and "resets Dec 10" in accounts.marked[0][1]
    assert reply.usage_micros == 750_000  # both tries' usage


def test_every_account_used_up_is_usage_limit_with_nothing_made(tmp_path: Path) -> None:
    reply, accounts = _run(tmp_path, "C B A")
    assert reply.error_code == "usage_limit" and reply.files == []
    assert [a for a, _ in accounts.marked] == ["C", "B", "A"]
