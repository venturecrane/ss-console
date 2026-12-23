"""How the library reader's model call is launched: one model call with NO tools, no settings, in an empty folder
(stock_reader.py, stock_reader_answer.py; 2026-12-22).

The reader returns a value and code acts on it (Law 18), so the call is given nothing to act with. The flags, each
from the installed Claude Code's own ``claude --help`` (read on 2.1.357; the image pins 2.1.355, and every launch
first checks the installed CLI's help names each one, else ``cli_flags_missing`` and no launch):

- ``--tools ""``: "Built-in tools to make available: "" for none";
- ``--bare``: no hooks, plugins, auto-memory or CLAUDE.md discovery, auth strictly by API key (the
  client key the ops claude shim sets on a client workspace);
- ``--setting-sources ""``: no user, project or local settings file is loaded;
- ``--strict-mcp-config`` with no ``--mcp-config``: no MCP server;
- ``--disable-slash-commands``: no skill or command;
- ``--no-session-persistence``: nothing saved to resume;
- ``--permission-mode dontAsk``: anything not allowed is refused, never asked;
- ``--max-budget-usd``, ``--output-format json``, ``--model``.

The installed CLI offers no ``--max-turns``; with no tools the call has nothing to turn on. The prompt goes in on
standard input from a file code wrote. The working folder is a fresh empty folder outside the checkout, so no
project file is near it. The run gets no seat token (``OPS_LEAD=1``: ops-tool-env takes it) and no hand-work mark.

It is NOT run under ops-job, whose log copy in ``~/logs`` is never deleted and would keep the model's answer, and
with it words of the firm's papers. :func:`launch` holds the same busy mark itself (``~/locks/<pid>.lock``, which
ops-idle-stop reads as a job running), sends the run's standard output to the pass's ``run.json`` only and its
standard error to ``run.err`` beside it; both go with the pass's folder. The run's result is the last line of its
output that is a JSON object of ``"type": "result"`` (:func:`result_of`).
"""

from __future__ import annotations

import contextlib
import json
import os
import signal
import subprocess
import tempfile
import time
from collections.abc import Iterator
from pathlib import Path
from typing import Any

#: Every flag the launch needs, as ``claude --help`` names it (module doc).
FLAGS = ("--tools", "--bare", "--setting-sources", "--strict-mcp-config", "--disable-slash-commands",
         "--no-session-persistence", "--permission-mode", "--max-budget-usd", "--output-format", "--model")  # fmt: skip


def shim() -> str:
    return os.environ.get("OPS_CLAUDE_SHIM", "/opt/ops/bin/claude")


def command(budget: float, model: str) -> list[str]:
    """The reader's launch line (module doc); the prompt is its standard input. No ops-job: :func:`launch` holds
    its busy mark."""
    return [shim(), "-p", "--bare", "--tools", "",
            "--setting-sources", "", "--strict-mcp-config", "--disable-slash-commands", "--no-session-persistence",
            "--permission-mode", "dontAsk", "--model", model, "--max-budget-usd", f"{budget:.2f}",
            "--output-format", "json"]  # fmt: skip


def help_text() -> str:
    try:
        return subprocess.run([shim(), "--help"], capture_output=True, text=True, timeout=60, check=False,  # noqa: S603 - the ops shim with --help only; no shell
                              env=env(), cwd=tempfile.gettempdir()).stdout  # fmt: skip
    except (OSError, subprocess.SubprocessError):
        return ""


def missing_flags(text: str) -> list[str]:
    """The flags the installed CLI's help does not name (each as a whole option)."""
    return [f for f in FLAGS if not any(w.rstrip(",") == f for w in text.split())]


def env() -> dict[str, str]:
    """What the run receives: no seat token, no hand-work mark (module doc)."""
    out = {k: v for k, v in os.environ.items() if k not in ("OPS_HAND_WORK", "FLY_API_TOKEN")}
    return {**out, "OPS_LEAD": "1"}


def _stop(proc: subprocess.Popen[bytes]) -> None:
    from workrunner_adapters import stock_reader as R

    with contextlib.suppress(OSError):
        os.killpg(proc.pid, signal.SIGTERM)
    try:
        proc.wait(timeout=R.GRACE_S)
    except subprocess.TimeoutExpired:
        with contextlib.suppress(OSError):
            os.killpg(proc.pid, signal.SIGKILL)
        proc.wait()


def empty_dir() -> tempfile.TemporaryDirectory[str]:
    """A fresh empty folder in the system's temp space, never inside a checkout."""
    return tempfile.TemporaryDirectory(prefix="library-reader-", dir=tempfile.gettempdir())


def result_of(text: str) -> dict[str, Any] | None:
    """The run's result: the last line of its output that is a JSON object with ``"type": "result"``."""
    for line in reversed(text.splitlines()):
        try:
            got = json.loads(line)
        except ValueError:
            continue
        if isinstance(got, dict) and got.get("type") == "result":
            return got
    return None


@contextlib.contextmanager
def busy(home: Path) -> Iterator[Path]:
    """``~/locks/<pid>.lock`` held for the run, as ops-job holds it: ops-idle-stop reads a live one as a job."""
    lock = home / "locks" / f"{os.getpid()}.lock"
    lock.parent.mkdir(parents=True, exist_ok=True)
    lock.write_text(f"{os.getpid()}\n", encoding="utf-8")
    try:
        yield lock
    finally:
        lock.unlink(missing_ok=True)


def launch(argv: list[str], prompt: Path, out: Path, home: Path = Path.home()) -> tuple[float | None, str]:
    """(what the run spent, or None unread; '' or the limit that stopped it, ``not_started`` when the process
    could not be executed). Its result goes to ``out``, its standard error to ``run.err`` beside it (module doc).
    A stopped run is charged all it was given (stock_reader.owed): what it says it spent may not count a call
    still under way when it was stopped."""
    from workrunner_adapters import stock_reader as R

    with busy(home), empty_dir() as cwd, open(prompt, "rb") as given, open(out, "wb") as fh, \
            open(out.with_name("run.err"), "wb") as err:  # fmt: skip
        try:
            proc = subprocess.Popen(  # noqa: S603 - the reader's own fixed argv, no shell
                argv, cwd=cwd, env=env(), stdin=given, stdout=fh, stderr=err, start_new_session=True
            )
        except OSError:
            return None, R.NOT_STARTED  # nothing was executed: no call began
        begun, stop = time.monotonic(), ""
        while proc.poll() is None:
            if time.monotonic() - begun > R.WALL_S:
                stop = "wall"
            elif R.others_running(home, mine=proc.pid):
                stop = "yielded"
            if stop:
                _stop(proc)
                break
            time.sleep(R.WATCH_EVERY_S)
    try:
        cost = (result_of(out.read_text(encoding="utf-8", errors="replace")) or {}).get("total_cost_usd")
    except OSError:
        return None, stop
    return (float(cost) if cost is not None and R._spent(cost) else None), stop


__all__ = ["FLAGS", "busy", "command", "empty_dir", "env", "help_text", "launch", "missing_flags", "result_of"]
