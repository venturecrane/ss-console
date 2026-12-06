"""One whole discovery-responses job on the real runner, the agent program played by a fake command.

The fake reads the task on stdin, finds its out folder in it, and writes what a
drafting run or a checking run would: Word files and result.json, or
check.json. No real agent program runs here.
"""

from __future__ import annotations

import os
import sys
import time
from pathlib import Path

from workrunner_adapters import rehearse_job
from workrunner_adapters.worker_cli import CliWorker, default_command

FAKE = """\
import json, os, re, sys
from pathlib import Path
task = sys.stdin.read()
out = Path(re.search(r"Your out folder \\(write only here\\): (.+)", task).group(1).strip())
mode = os.environ.get("FAKE_MODE", "ok")
if "You are checking" in task:
    state = Path(sys.argv[1]) / "checks"
    n = int(state.read_text()) if state.exists() else 0
    state.write_text(str(n + 1))
    bad = mode == "findings" or (mode == "fix" and n == 0)
    found = [{"request": 3, "code": "text_not_as_served"}] if bad else []
    doc = {"file": "Responses SI 1.docx", **({"findings": found} if found else {"verdict": "ok"})}
    (out / "check.json").write_text(json.dumps({"documents": [doc]}))
else:
    need = "served_missing" if mode == "missing" else None
    docs = [] if need else [{"file": "Responses SI 1.docx", "set_type": "special_interrogatories",
                             "set_number": 1, "request_count": 22, "highlighted": 4}]
    if not need:
        (out / "Responses SI 1.docx").write_bytes(b"PK fake word file")
    (out / "result.json").write_text(json.dumps({"documents": docs, "need": need}))
print(json.dumps({"type": "result", "subtype": "success", "is_error": False, "total_cost_usd": 0.5}))
"""


def _job(tmp: Path, mode: str, *, examples: bool = True) -> dict:
    (tmp / "src").mkdir()
    (tmp / "src" / "Special Interrogatories.pdf").write_bytes(b"%PDF fake")
    (tmp / "base.docx").write_bytes(b"PK base")
    (tmp / "rules.txt").write_text("Use the firm's caption format.")
    (tmp / "examples").mkdir()
    if examples:
        (tmp / "examples" / "Responses on another matter.docx").write_bytes(b"PK example")
    (tmp / "fake.py").write_text(FAKE)
    os.environ["FAKE_MODE"] = mode
    args = rehearse_job.build_parser().parse_args(
        [
            "--src", str(tmp / "src"), "--base", str(tmp / "base.docx"), "--rules", str(tmp / "rules.txt"),
            "--examples", str(tmp / "examples"),
            "--ask", "responses to the discovery", "--matter", "M-1", "--out", str(tmp / "out"),
            "--state", str(tmp / "state"), "--worker-cmd", f"{sys.executable} {tmp / 'fake.py'} {tmp}",
            "--timeout-s", "60",
        ]
    )  # fmt: skip
    try:
        return rehearse_job.run_job(args)
    finally:
        del os.environ["FAKE_MODE"]


def test_a_clean_draft_and_check_files_each_document_once(tmp_path: Path) -> None:
    line = _job(tmp_path, "ok")
    assert line["ending"] == {"state": "finished", "question": None, "help": None}
    assert line["documents"] == [
        {"set_type": "special_interrogatories", "set_number": 1, "request_count": 22, "highlighted": 4}
    ]
    assert (
        line["filed"] == 1 and (tmp_path / "out" / "filed" / "Responses SI 1.docx").read_bytes() == b"PK fake word file"
    )
    assert line["usage_micros"] == 1_000_000 and not line["revised"]  # a draft run and a check run, 0.5 each


def test_findings_get_one_revision_then_help(tmp_path: Path) -> None:
    line = _job(tmp_path, "findings")
    assert line["ending"]["help"] == "draft_check_failed"
    assert line["filed"] == 0 and not (tmp_path / "out" / "filed").exists()


def test_findings_fixed_by_the_one_revision_are_filed(tmp_path: Path) -> None:
    line = _job(tmp_path, "fix")
    assert line["ending"]["state"] == "finished" and line["revised"] is True and line["filed"] == 1
    assert line["findings_first_check"] == {"text_not_as_served": 1}


def test_no_finished_example_asks_the_firm_before_any_paid_run(tmp_path: Path) -> None:
    line = _job(tmp_path, "ok", examples=False)
    assert line["ending"]["question"] == "example_needed"
    assert line["usage_micros"] == 0 and not (tmp_path / "checks").exists()  # no draft or check run at all


def test_a_need_becomes_the_declared_question(tmp_path: Path) -> None:
    line = _job(tmp_path, "missing")
    assert line["ending"]["question"] == "served_missing" and line["filed"] == 0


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
    assert (
        "Write(//out/**)" in argv and "Bash(python3 *)" in argv and argv[argv.index("--max-budget-usd") + 1] == "2.50"
    )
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
