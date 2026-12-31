"""The agent program as the runner's worker: the default command's fence, its time limit, the task's own words, and
an account out of usage. No real agent program runs here. A whole rehearsal is in test_case_folder.py."""

from __future__ import annotations

import os
import sys
import time
from pathlib import Path

from document_deliverables.support.worker_cli import OFFLINE, CliWorker, default_command


def test_the_default_command_allows_only_the_fenced_tools_and_never_asks(tmp_path: Path) -> None:
    task = {
        "brief": "b",
        "inputs_dir": "/in",
        "out_dir": "/out",
        "limits": {"max_cost_micros": 2_500_000, "timeout_s": 5},
    }
    argv = default_command(task)  # type: ignore[arg-type]
    assert argv[argv.index("--tools") + 1] == "Read,Glob,Grep,Write,Edit,Bash"
    assert (
        argv[argv.index("--permission-mode") + 1] == "dontAsk"
        and argv[argv.index("--permission-prompts") + 1] == "none"
    )
    assert "Write(//out/**)" in argv and argv[argv.index("--max-budget-usd") + 1] == "2.50"
    # The readers the real runs needed, and python only through the no-network runner, never `unshare`
    # (the agent program refuses every command that starts with it).
    assert "Bash(pdftotext *)" in argv and f"Bash({OFFLINE} python3 *)" in argv and "Bash(python3 *)" not in argv
    assert not any(a.startswith("Bash(unshare") for a in argv)
    assert "--restricted" in argv and "--strict-mcp-config" in argv and "--no-session-persistence" in argv


def test_a_run_past_its_time_limit_is_killed_with_its_children(tmp_path: Path) -> None:
    pid_file = tmp_path / "child.pid"
    script = f"import subprocess, time; p = subprocess.Popen(['sleep', '30']); open({str(pid_file)!r}, 'w').write(str(p.pid)); time.sleep(30)"
    (tmp_path / "out").mkdir()
    task = {
        "brief": "b",
        "inputs_dir": str(tmp_path),
        "out_dir": str(tmp_path / "out"),
        "limits": {"max_cost_micros": 1, "timeout_s": 1},
    }
    reply = CliWorker(f'{sys.executable} -c "{script}"').run("k", task)  # type: ignore[arg-type]
    assert reply.error_code == "timeout"
    time.sleep(0.2)
    child = int(pid_file.read_text())
    try:
        os.kill(child, 0)  # signal 0: is it still there
        alive = True
    except ProcessLookupError:
        alive = False
    assert not alive


def test_the_task_says_how_to_read_word_and_pdf_and_where_to_write() -> None:
    from document_deliverables.support.worker_cli import prompt

    said = prompt(
        {"brief": "b", "inputs_dir": "/in", "out_dir": "/out", "limits": {"max_cost_micros": 1, "timeout_s": 1}}
    )  # type: ignore[arg-type]
    assert "pdftotext -layout" in said and "python-docx" in said and "Write only into your out folder" in said
    assert f"`{OFFLINE} python3`" in said and "unshare" not in said and "no for or while loop" in said


def test_an_account_out_of_usage_is_told_apart_from_a_failed_run() -> None:
    from document_deliverables.support.worker_cli import _error

    said = {"is_error": True, "result": "You've hit your weekly limit, resets Dec 10, 10am"}
    assert _error(1, said, []) == "usage_limit"
    assert _error(1, {"is_error": True, "result": "something else broke"}, []) == "bad_exit"
