"""The Worker port over an agent program run once per task in print mode: a whole job, tools on, fenced.

Default command (each flag read from ``claude --help``; no prompt is run on a
machine that holds no client papers):

- ``-p`` with the task on stdin, ``--output-format json`` for the result and
  its reported cost, ``--max-budget-usd`` from the task's limit.
- ``--tools Read,Glob,Grep,Write,Edit,Bash``: the only built-in tools that exist
  for the run; no web tools, no agents.
- ``--allowedTools``: what runs without asking. Read, Glob and Grep; Write and
  Edit only under the out folder; Bash only for ``python3`` and ``pdftotext``.
- ``--permission-mode dontAsk`` and ``--permission-prompts none``: anything not
  allowed above is refused at once, never waits for a person.
- ``--restricted``: no user, project or local settings (so no hooks and no
  wider allow-list from them), file tools confined to the working folders.
- ``--add-dir <inputs> <out>``, the working folder a fresh scratch folder.
- ``--strict-mcp-config`` with no config: no MCP server. ``--no-session-persistence``.

The command is fully injectable. A run past its time limit is killed with its
whole process group. Error codes: ``timeout``, ``budget``, ``no_output``,
``bad_exit``. Files are what the run left in the out folder; the runner keeps
them.
"""

from __future__ import annotations

import hashlib
import json
import os
import shlex
import signal
import subprocess
import tempfile
from collections.abc import Sequence
from pathlib import Path
from typing import Any

from workrunner.ports.worker import WorkerReply, WorkTask

PROGRAM = ("claude", "-p")
TOOLS = "Read,Glob,Grep,Write,Edit,Bash"
BASH_ALLOWED = ("python3", "pdftotext")


def default_command(task: WorkTask) -> list[str]:
    out = task["out_dir"]
    allowed = ["Read", "Glob", "Grep", f"Write(/{out}/**)", f"Edit(/{out}/**)"]
    allowed += [f"Bash({program} *)" for program in BASH_ALLOWED]
    budget = max(task["limits"]["max_cost_micros"], 0) / 1_000_000
    return [
        *PROGRAM,
        "--output-format",
        "json",
        "--max-budget-usd",
        f"{budget:.2f}",
        "--tools",
        TOOLS,
        "--permission-mode",
        "dontAsk",
        "--permission-prompts",
        "none",
        "--restricted",
        "--strict-mcp-config",
        "--no-session-persistence",
        "--allowedTools",
        *allowed,
        "--add-dir",
        task["inputs_dir"],
        out,
    ]


def prompt(task: WorkTask) -> str:
    return (
        f"{task['brief']}\n\nYour inputs folder: {task['inputs_dir']}\n"
        f"Your out folder (write only here): {task['out_dir']}\n"
    )


def _files(out_dir: Path) -> list[dict[str, Any]]:
    out = []
    for path in sorted(p for p in out_dir.rglob("*") if p.is_file()):
        data = path.read_bytes()
        out.append(
            {"name": str(path.relative_to(out_dir)), "sha256": hashlib.sha256(data).hexdigest(), "size": len(data)}
        )
    return out


def _report(stdout: str) -> dict[str, Any]:
    """The program's JSON result: its last JSON object line, or {} when it printed none."""
    for line in reversed(stdout.strip().splitlines()):
        try:
            value = json.loads(line)
        except json.JSONDecodeError:
            continue
        if isinstance(value, dict):
            return value
    return {}


class CliWorker:
    def __init__(self, command: str | None = None) -> None:
        # With a command given, it is run as written; the task's folders reach it in the prompt.
        self.command: list[str] | None = shlex.split(command) if command else None

    def argv(self, task: WorkTask) -> Sequence[str]:
        return self.command if self.command is not None else default_command(task)

    def run(self, idem_key: str, task: WorkTask) -> WorkerReply:
        with tempfile.TemporaryDirectory(prefix="work-scratch-") as scratch:
            code, stdout = _execute(self.argv(task), prompt(task), scratch, task["limits"]["timeout_s"])
        report = _report(stdout)
        usage = int(round(float(report.get("total_cost_usd") or 0) * 1_000_000))
        files = _files(Path(task["out_dir"]))
        error = _error(code, report, files)
        result = {k: report[k] for k in ("subtype", "num_turns", "duration_ms") if k in report}
        return WorkerReply(ok=error is None, files=files, result=result, usage_micros=usage, error_code=error)


def _error(code: int | None, report: dict[str, Any], files: list[dict[str, Any]]) -> str | None:
    if code is None:
        return "timeout"
    if "budget" in str(report.get("subtype", "")):
        return "budget"
    if code != 0 or report.get("is_error"):
        return "bad_exit"
    return None if files else "no_output"


def _execute(argv: Sequence[str], stdin: str, cwd: str, timeout_s: int) -> tuple[int | None, str]:
    """(exit code, stdout); exit code None when the time limit killed the whole process group."""
    proc = subprocess.Popen(  # noqa: S603 - argv is the operator's --worker-cmd or default_command; no shell
        list(argv),
        cwd=cwd,
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.DEVNULL,
        text=True,
        start_new_session=True,  # its own process group, so a kill reaches every child it started
    )
    try:
        stdout, _ = proc.communicate(stdin, timeout=timeout_s)
    except subprocess.TimeoutExpired:
        os.killpg(proc.pid, signal.SIGKILL)
        proc.communicate()
        return None, ""
    return proc.returncode, stdout
