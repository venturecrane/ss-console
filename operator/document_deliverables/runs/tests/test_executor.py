"""The step child: Ctx calls round-trip as JSON lines, and a child that never returns is killed at timeout_s."""

from __future__ import annotations

import subprocess
import sys
import time
from pathlib import Path
from typing import Any

from document_deliverables.runs.core.executor import CHILD_ENV, CHILD_ENV_NAMES, Child, ChildGone
from document_deliverables.runs.core.runner import Runner, Session
from document_deliverables.runs.core.runtime import Runtime
from document_deliverables.runs.tests._support import OPERATOR

PLUGIN = """
import time
from document_deliverables.runs.api import CheckVerdict, Done, Retry

def run_step(step_id, ctx):
    if step_id == "echo":
        got = ctx.inputs()
        try:
            ctx.result_of("nowhere")
        except Exception as exc:
            got["refused"] = type(exc).__name__
        return Done(got)
    if step_id == "stop":
        ctx.should_pause()
        return Retry()
    if step_id == "hang":
        while True:
            time.sleep(1)
    if step_id == "surroundings":
        import os, sys
        return Done({"env": sorted(os.environ), "path": sys.path, "cwd": os.getcwd()})
    print("noise on stdout must not break the protocol")
    return Done(None)

def check_step(step_id, ctx, result):
    return CheckVerdict(ok=False, detail="planted")
"""


def _spawn(tmp_path: Path, step: str, *, check: bool = False, timeout_s: float = 10.0) -> Child:
    plugin = tmp_path / "plugin.py"
    plugin.write_text(PLUGIN)
    start = {"plugin": str(plugin), "module": "_workrunner_kind_test", "step": step, "check": check}
    return Child.spawn(start=start, timeout_s=timeout_s, monotonic_now=time.monotonic())


def _next(child: Child) -> dict[str, Any]:
    deadline = time.monotonic() + 10
    while time.monotonic() < deadline:
        messages = child.read_messages()
        if messages:
            assert len(messages) == 1
            return messages[0]
        time.sleep(0.01)
    raise AssertionError("the child said nothing")


def test_the_child_sees_only_its_allow_listed_environment(tmp_path: Path, monkeypatch: Any) -> None:
    """Review finding 10a: nothing of the runner's environment leaks in, and neither the runner's
    working directory nor the kind's directory is on the child's import path."""
    monkeypatch.setenv("WORKRUNNER_PROBE_SECRET", "not-for-the-step")
    monkeypatch.chdir(tmp_path)
    child = _spawn(tmp_path, "surroundings")
    try:
        result = _next(child)["outcome"]["result"]
    finally:
        child.kill()
    assert "WORKRUNNER_PROBE_SECRET" not in result["env"]
    # The same interpreter given only the allow-list: what it shows is what the OS and Python add
    # themselves (a locale name, on macOS a text-encoding name). The step must see nothing more.
    bare = subprocess.run(
        [sys.executable, "-P", "-c", "import os; print(' '.join(sorted(os.environ)))"],
        env=dict(CHILD_ENV),
        capture_output=True,
        text=True,
        check=True,
    )
    assert set(result["env"]) == set(bare.stdout.split()) and set(CHILD_ENV_NAMES) <= set(result["env"])
    assert not {"", str(tmp_path), str(tmp_path.resolve())} & set(result["path"])
    assert str(OPERATOR) in result["path"]
    assert result["cwd"] == str(tmp_path.resolve())


def test_a_ctx_call_round_trips_as_json(tmp_path: Path) -> None:
    child = _spawn(tmp_path, "echo", check=True)
    try:
        assert _next(child) == {"op": "ctx", "name": "inputs", "args": {}}
        child.send({"ok": {"question": "q", "n": [1, 2]}})
        assert _next(child) == {"op": "ctx", "name": "result_of", "args": {"step_id": "nowhere"}}
        child.send({"error": "CtxRefused: not after"})
        outcome = _next(child)
        assert outcome == {
            "op": "outcome",
            "outcome": {
                "type": "done",
                "result": {"question": "q", "n": [1, 2], "refused": "StepCallRefused"},
                "verdict": {"ok": False, "detail": "planted"},
            },
        }
    finally:
        child.kill()


def test_a_raise_reply_reaches_the_runner_as_an_outcome(tmp_path: Path) -> None:
    child = _spawn(tmp_path, "stop")
    try:
        assert _next(child)["name"] == "should_pause"
        child.send({"raise": "stop"})
        assert _next(child)["outcome"] == {"type": "raised", "what": "stop"}
    finally:
        child.kill()


def test_a_print_in_the_plugin_does_not_corrupt_the_protocol(tmp_path: Path) -> None:
    child = _spawn(tmp_path, "noisy")
    try:
        assert _next(child)["outcome"] == {"type": "done", "result": None}
    finally:
        child.kill()


def test_a_child_that_never_returns_is_killed_at_its_timeout(tmp_path: Path, rt: Runtime) -> None:
    child = _spawn(tmp_path, "hang", timeout_s=0.5)
    session = Session(run=None, child=child)  # type: ignore[arg-type]  # _read touches only the child
    runner = Runner(rt)
    runner._read(session)
    # Falsifier: before its deadline the same child is left running.
    assert session.outcome is None and child.proc.poll() is None
    time.sleep(0.6)
    runner._read(session)
    assert session.outcome == {"type": "timeout"}
    assert child.proc.returncode is not None and child.proc.returncode < 0


def test_a_child_that_dies_reports_gone(tmp_path: Path) -> None:
    child = _spawn(tmp_path, "hang")
    child.proc.kill()
    child.proc.wait()
    try:
        child.read_messages()
    except ChildGone:
        pass
    else:
        raise AssertionError("a dead child must read as gone")


_LONG_LINES = """
import json, sys
sys.stdout.write(json.dumps({"n": 1, "data": "A" * (4 * 1024 * 1024)}) + "\\n" + json.dumps({"n": 2}))
sys.stdout.flush()
sys.stdout.write("\\n")
"""


def test_a_long_line_arrives_whole_across_many_reads() -> None:
    """Review F3: lines are taken by scanning only new bytes; a multi-megabyte line, read in pipe-sized
    pieces, and the short line after it written in two parts, still arrive whole and in order."""
    proc = subprocess.Popen([sys.executable, "-c", _LONG_LINES], stdout=subprocess.PIPE)  # noqa: S603 - argv is this interpreter and a fixed script; no shell
    child = Child(proc, time.monotonic() + 30)
    got: list[dict[str, Any]] = []
    try:
        while len(got) < 2:
            try:
                got += child.read_messages()
            except ChildGone:
                break
            time.sleep(0.001)
    finally:
        child.kill()
    assert [m["n"] for m in got] == [1, 2]
    assert len(got[0]["data"]) == 4 * 1024 * 1024
