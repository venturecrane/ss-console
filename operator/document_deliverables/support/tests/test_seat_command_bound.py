"""Every root command the workspace sends the seat runs under the seat's own ``timeout``, shorter than the
workspace's own wait (seat_errors ``seat_command``), so a command the workspace gives up on is stopped on the
seat and never left running there.

The incident (2026-12-13): a negotiation plan read ran past the 900 s seat-call timeout three times; the
local timeout killed only the workspace's fly client, so each try could leave its plan process running on the
seat, up to three at once. Made-up apps and tasks only."""

from __future__ import annotations

import re
import shlex
import subprocess
from pathlib import Path
from typing import Any

import pytest

from document_deliverables.seat.wire import seat_bound
from document_deliverables.seat.wire.seat_bound import timeout_words

from document_deliverables.seat.calls import seat_calls, seat_errors, seat_litigation

REPO = Path(__file__).resolve().parents[4]


def _seat() -> seat_calls.RealSeat:
    return seat_calls.RealSeat("hermes-example", REPO, log=lambda _line: None)


def _remote(argv: list[str]) -> list[str]:
    """The words of the command the seat runs, from a ``fly ssh console ... -C <command>`` line, with a
    workspace call's release guard (``/bin/sh -c <guard> <tag>``, test_seat_release_guard.py) set aside."""
    words = shlex.split(argv[argv.index("-C") + 1])
    if words[3:5] == ["/bin/sh", "-c"] and words[5] == seat_bound.GUARD:
        assert words[6].startswith(seat_bound.CALL_TAG + ":")
        words = words[:3] + words[7:]
    return words


def test_a_root_command_runs_under_the_seats_timeout_shorter_than_the_workspaces(monkeypatch: Any) -> None:
    seen: list[tuple[list[str], float]] = []

    def run(argv: list[str], **kw: Any) -> subprocess.CompletedProcess[bytes]:
        seen.append((argv, kw["timeout"]))
        return subprocess.CompletedProcess(argv, 0, b"", b"")

    monkeypatch.setattr(seat_calls.subprocess, "run", run)
    seat = _seat()
    seat._root(["/py", "-m", "tasks.negotiation.plan_by_workspace", "--held", "--ids-only", "--by", "workrunner"])
    with seat._placed("/tmp/example-record.json", b"{}") as placed:  # two more root commands: the put and the rm
        assert placed
    assert len(seen) == 3
    for argv, local in seen:
        words = _remote(argv)
        assert words[:3] == ["env", "-i", "PATH=/usr/bin:/bin"] and words[3] == "timeout"
        bound = int(words[5])
        assert words[4] == f"--kill-after={seat_bound.KILL_AFTER_S}"
        assert bound + seat_bound.KILL_AFTER_S < local == seat_calls.TIMEOUT_S


def test_a_command_the_seat_stopped_is_a_timeout_and_its_read_is_asked_again(monkeypatch: Any) -> None:
    tries: list[list[str]] = []

    def run(argv: list[str], **_kw: Any) -> subprocess.CompletedProcess[bytes]:
        tries.append(argv)
        return subprocess.CompletedProcess(argv, seat_bound.TIMED_OUT, b"", b"")

    monkeypatch.setattr(seat_calls.subprocess, "run", run)
    monkeypatch.setattr(seat_calls, "READ_PAUSE_S", 0.0)
    monkeypatch.setattr(seat_errors, "RESTART_PAUSES", (0.0,) * 7)
    got = _seat()("negotiation_plan", {"task": "dry-sitting-negotiation", "files": ["x1"]})
    assert got == {"ok": False, "error": "timeout_expired"}  # as a local timeout ended before
    assert len(tries) == seat_errors.READ_TRIES
    assert all(_remote(a)[3] == "timeout" for a in tries)


@pytest.mark.parametrize("rc", [124, 137])
def test_a_command_the_seat_stopped_or_killed_is_a_timeout_never_an_unreachable_seat(monkeypatch: Any, rc: int) -> None:
    """124: the command obeyed the seat's TERM; 137: it ignored it and was killed after the grace. Both are
    the bound firing, read as the local timeout was (asked again), never as no answer from the seat."""
    monkeypatch.setattr(
        seat_calls.subprocess, "run", lambda argv, **_kw: subprocess.CompletedProcess(argv, rc, b"", b"")
    )
    with pytest.raises(subprocess.TimeoutExpired):
        _seat()._root(["true"])


def test_the_litigation_text_store_keeps_its_own_longer_bound(monkeypatch: Any, tmp_path: Path) -> None:
    seen: list[tuple[list[str], float]] = []

    def run(argv: list[str], **kw: Any) -> subprocess.CompletedProcess[bytes]:
        seen.append((argv, kw["timeout"]))
        return subprocess.CompletedProcess(argv, 0, b"", b"")

    monkeypatch.setattr(seat_litigation.subprocess, "run", run)
    _seat().op_litigation_textcache("01HZZZZZZZZZZZZZZZZZZZLITI", str(tmp_path / "store.tgz"))
    ((argv, local),) = seen
    words = _remote(argv)
    assert local == seat_litigation.TEXTCACHE_TIMEOUT_S and words[3] == "timeout"
    assert int(words[5]) + seat_bound.KILL_AFTER_S < local and int(words[5]) > seat_calls.TIMEOUT_S


@pytest.mark.parametrize("wait", [2, 10, 90, 120, 300, 600, 900, 1500, 3600])
def test_every_wait_has_the_command_stopped_and_killed_by_the_time_it_ends(wait: int) -> None:
    """The waits the callers use today, and the test-sized ones: the seat's stop plus its kill grace never
    passes the wait, so the seat always acts first."""
    _timeout, kill, bound = seat_errors.seat_command(["true"], wait).split()[3:6]
    assert 1 <= int(bound) and int(bound) + int(kill.removeprefix("--kill-after=")) <= wait


@pytest.mark.parametrize("wait", [0, 1])
def test_a_wait_too_short_to_run_anything_is_refused(wait: int) -> None:
    with pytest.raises(ValueError):
        seat_errors.seat_command(["true"], wait)


OPERATOR = Path(__file__).resolve().parents[3]
#: A ``fly ssh console`` call that opens a command on a Machine: an argv in Python, a command line in shell
#: (comment lines aside).
PY_SSH = re.compile(r'"ssh",\s*"console"')
SH_SSH = re.compile(r"^(?!\s*#).*\bfly ssh console\b.*(?:-C|--command)\b", re.M)
#: A local wait: Python's ``timeout=``, a shell's ``with_timeout`` or ``timeout <n>``.
PY_WAIT = re.compile(r"\btimeout\s*=")
SH_WAIT = re.compile(r"^(?!\s*#).*(?:\bwith_timeout\b|\btimeout\s+[0-9$])", re.M)
#: The one rule, as each kind of caller reaches it.
BOUND = re.compile(r"\bseat_bound\b|\bseat_command\(|\brun_call\(|\bSMD_SEAT_TIMEOUT\b|\bseat_bound_words\b")
#: A Python call of seat-probe.sh under a local wait, and the rule's variable for it.
PROBE_CALL = re.compile(
    r"(?:subprocess\.run|run_call)\(\s*(?:#[^\n]*\n\s*)?\[\s*(?:str\()?(?:self\.probe|SEAT_PROBE)", re.M
)


def _sources() -> list[Path]:
    skip = {".venv", ".venv-builder", "node_modules", "tests", "__pycache__"}
    return [
        p
        for p in sorted(OPERATOR.rglob("*"))
        if p.suffix in (".py", ".sh") and p.is_file() and not skip & set(p.relative_to(OPERATOR).parts)
    ]


def test_every_fly_ssh_command_under_a_local_wait_is_bounded_on_the_machine() -> None:
    """A class guard over every Python and shell file under operator/ that opens ``fly ssh console -C``: one
    that waits for it locally reaches the one rule (seat/wire/seat_bound.py, or its shell mirror), so no caller,
    today's or a new one, leaves a command running on a Machine after it stops waiting. A call with no local
    wait cannot leave one behind and is not held."""
    unbounded, seen = [], 0
    for path in _sources():
        text = path.read_text(encoding="utf-8", errors="replace")
        opens = PY_SSH.search(text) if path.suffix == ".py" else SH_SSH.search(text)
        if not opens:
            continue
        seen += 1
        waits = (PY_WAIT if path.suffix == ".py" else SH_WAIT).search(text)
        if waits and not BOUND.search(text):
            unbounded.append(str(path.relative_to(OPERATOR)))
    assert seen >= 10  # the scan reaches the tree (today: 14 files, shell and Python)
    assert unbounded == []


def _function_around(text: str, at: int) -> str:
    """The text of the function (or method) the position ``at`` is in."""
    starts = [m.start() for m in re.finditer(r"^\s*def ", text, re.M)]
    begin = max([s for s in starts if s <= at], default=0)
    end = min([s for s in starts if s > at], default=len(text))
    return text[begin:end]


def test_every_python_call_of_seat_probe_under_a_wait_names_the_seats_bound() -> None:
    """seat-probe.sh bounds its command only when its caller names the bound (``probe_env``): every Python
    caller that waits for it does."""
    missing, seen = [], 0
    for path in _sources():
        if path.suffix != ".py":
            continue
        text = path.read_text(encoding="utf-8", errors="replace")
        for m in PROBE_CALL.finditer(text):
            seen += 1
            fn = _function_around(text, m.start())
            if ("timeout=" in fn or "run_call(" in fn) and "probe_env" not in fn:
                missing.append(str(path.relative_to(OPERATOR)))
    assert seen >= 4  # seat_calls, wire/seat.py, wire/workspace_seat.py, control-probes
    assert missing == []


def test_the_shell_mirror_of_the_rule_answers_as_the_rule_does_for_every_wait() -> None:
    """lib/fly-transport.sh ``seat_bound_words`` mirrors seat/wire/seat_bound.py ``timeout_words`` for the shell
    callers; the two give the same words for every wait from 0 to 4000 s, refusals included."""
    lib = OPERATOR / "bin" / "lib" / "fly-transport.sh"
    waits = list(range(0, 4001))
    script = f'source "{lib}"; for w in {" ".join(map(str, waits))}; do seat_bound_words "$w" || echo refused; done'
    got = subprocess.run(  # noqa: S603 - bash with this test's own fixed script over the checkout's library
        ["bash", "-c", script], capture_output=True, text=True, check=True
    ).stdout.splitlines()

    def rule(w: int) -> str:
        try:
            return " ".join(timeout_words(w))
        except ValueError:
            return "refused"

    assert got == [rule(w) for w in waits]


def test_no_module_of_the_adapters_imports_the_tasks_runner_when_it_loads() -> None:
    """The walled worker loads this package with the operator tree alone on its path (no task runner): a
    module that imports ``jobs`` at load breaks every walled and subscription run on the workspace, as
    seat_errors' import of the seat bound did (2026-12-13, test_walled_subscription.py). Imports of ``jobs``
    belong inside the functions that run on a seat call. Every module here, by its syntax tree: an import at
    module level (an ``if`` or ``try`` at module level included), never one inside a function."""
    import ast

    def top_level(body: list[ast.stmt]) -> list[ast.stmt]:
        out: list[ast.stmt] = []
        for node in body:
            out.append(node)
            if isinstance(node, (ast.If, ast.Try)):
                for part in (
                    node.body,
                    node.orelse,
                    getattr(node, "finalbody", []),
                    *[h.body for h in getattr(node, "handlers", [])],
                ):
                    out.extend(top_level(part))
        return out

    def names(node: ast.stmt) -> list[str]:
        if isinstance(node, ast.Import):
            return [a.name for a in node.names]
        if isinstance(node, ast.ImportFrom) and node.level == 0 and node.module:
            return [node.module]
        return []

    system = OPERATOR / "document_deliverables"
    sources = [p for folder in ("support", "seat/calls", "worker") for p in sorted((system / folder).glob("*.py"))]
    sources.append(system / "coordinator" / "seat_task.py")
    needs_the_runner = ("tasks.", "jobs.", "document_deliverables.seat.wire.")
    found = [
        f"{path.name}:{node.lineno}"
        for path in sources
        for node in top_level(ast.parse(path.read_text(encoding="utf-8")).body)
        if any(f"{n}.".startswith(needs_the_runner) for n in names(node))
    ]
    assert len(sources) > 50  # the scan reaches the folders
    assert found == []


def test_every_root_command_names_the_workspace_as_the_writer_the_seats_write_guard_reads(tmp_path: Path) -> None:
    """The incident (2026-12-15): the negotiation watch's seat writer ran as root from the empty environment
    ``seat_command`` gives it, named nobody, and the Smokeball client's write guard refused the offer it was
    entering, so the firm was emailed "not entered". The command line is run here as the seat runs it (its
    words exec'd with no shell, from an empty environment) and the child reads the name the guard reads,
    for an argv that is not the negotiation writer's."""
    import ast
    import sys

    # The guard's own variable, read from its source: importing the connector needs its HTTP client, which this
    # venv may not have, and a test that passes only after another put it on the path proves nothing alone.
    guard = REPO / "operator/connectors/smokeball/smokeball_connector/write_record.py"
    actor_env = next(
        node.value.value
        for node in ast.parse(guard.read_text()).body
        if isinstance(node, ast.Assign)
        and any(isinstance(t, ast.Name) and t.id == "ACTOR_ENV" for t in node.targets)
        and isinstance(node.value, ast.Constant)
    )
    out = tmp_path / "actor.txt"
    script = f"import os; open({str(out)!r}, 'w').write(os.environ.get({actor_env!r}, ''))"
    words = shlex.split(seat_errors.seat_command([sys.executable, "-I", "-c", script], 60))
    assert words[:3] == ["env", "-i", "PATH=/usr/bin:/bin"] and words[3] == "timeout"
    subprocess.run(words, check=True, timeout=60)  # noqa: S603 - our own command line, run as the seat runs it
    named = out.read_text()
    assert named.startswith("workspace:workrunner@") and named == seat_bound.actor()
    assert seat_bound.ACTOR_ENV == actor_env  # one variable, the guard's own
