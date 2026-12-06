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

``walled_command``: on a client workspace the agent runs the way the finisher
does, through ``sudo -n /opt/ops/bin/workrunner-agent`` (ops-machine/bin): as
the unix user ``finisher``, on the client's metered tool key, with the
finisher's proven flags (print mode, ``--permission-mode default`` with
path-scoped allow-lists, the finisher's settings), under the wrapper's own wall
clock, turn cap and the budget given. That wrapper runs as root, which this
process cannot kill, so its own wall clock is the one that ends a run; this
side waits ``WALLED_GRACE_S`` longer.

The command comes from one injectable builder (``default_command``,
``walled_command``, or a fixed command line). A run past its time limit is
killed with its whole process group. Error codes: ``timeout``, ``budget``, ``no_output``,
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
from collections.abc import Callable, Sequence
from pathlib import Path
from typing import Any

from workrunner.ports.worker import WorkerReply, WorkTask

Builder = Callable[[WorkTask], list[str]]
PROGRAM = ("claude", "-p")
WALLED_AGENT = ("sudo", "-n", "/opt/ops/bin/workrunner-agent")
WALLED_MAX_USD = 50.0
WALLED_GRACE_S = 180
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


def walled_command(task: WorkTask) -> list[str]:
    """The agent as the finisher user, through the root wrapper that copies its folders in and out."""
    budget = min(max(task["limits"]["max_cost_micros"], 0) / 1_000_000, WALLED_MAX_USD)
    return [*WALLED_AGENT, task["inputs_dir"], task["out_dir"], f"{budget:.2f}", str(task["limits"]["timeout_s"])]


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
    def __init__(self, command: str | None = None, *, builder: Builder = default_command, grace_s: int = 0) -> None:
        # With a command given, it is run as written; the task's folders reach it in the prompt.
        self.command: list[str] | None = shlex.split(command) if command else None
        self.builder = builder
        self.grace_s = grace_s

    def argv(self, task: WorkTask) -> Sequence[str]:
        return self.command if self.command is not None else self.builder(task)

    def run(self, idem_key: str, task: WorkTask) -> WorkerReply:
        wait = task["limits"]["timeout_s"] + self.grace_s
        with tempfile.TemporaryDirectory(prefix="work-scratch-") as scratch:
            code, stdout = _execute(self.argv(task), prompt(task), scratch, wait)
        report = _report(stdout)
        usage = int(round(float(report.get("total_cost_usd") or 0) * 1_000_000))
        files = _files(Path(task["out_dir"]))
        error = _error(code, report, files)
        result = {k: report[k] for k in ("subtype", "num_turns", "duration_ms") if k in report}
        return WorkerReply(ok=error is None, files=files, result=result, usage_micros=usage, error_code=error)


def walled() -> CliWorker:
    """The worker a client workspace runs: the walled agent, waited on past its own wall clock."""
    return CliWorker(builder=walled_command, grace_s=WALLED_GRACE_S)


def _error(code: int | None, report: dict[str, Any], files: list[dict[str, Any]]) -> str | None:
    if code is None or code in (124, 137):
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
        try:
            os.killpg(proc.pid, signal.SIGKILL)
        except PermissionError:
            pass  # a root wrapper is not ours to kill: its own wall clock ends it, and we wait for that
        proc.communicate()
        return None, ""
    return proc.returncode, stdout
