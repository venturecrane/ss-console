"""The agents' one command: one gate before every verb, plain words out, and the settings the agents run under."""

from __future__ import annotations

import ast
import fnmatch
import importlib
import json
import os
import pkgutil
import re
import runpy
import subprocess
import sys
from collections.abc import Callable
from pathlib import Path
from types import ModuleType, SimpleNamespace

import pytest
import tasks
from records_contract import first_copy

from document_deliverables import coordinator, finish, tool
from document_deliverables.plumbing import cost, library, ready_made, thread
from document_deliverables.tests.plumbing.fake_seat import MATTER, ROW, FakeSeat

SETTINGS = json.loads((Path(tool.__file__).parent / "settings.json").read_text())
CALL = "cd /home/ops/ss-console/operator && PYTHONPATH=$PWD:$PWD/runners/tasks runners/tasks/.venv/bin/python"
SYSTEM, PROGRAMS = "document_deliverables", ("coordinator", "supervisor", "finish", "save", "reply", "record")
#: Each verb with words that fit it.
FITTING = {
    "cases": ["invented"],
    "matter": ["1001", MATTER],
    "fetch": ["file-1"],
    "read": ["file-1", "1"],
    "save": ["file-1", "1", "/nowhere"],
    "redact": ["/nowhere.pdf", "/nowhere.json"],
    "look": ["/nowhere.pdf", "/nowhere.json"],
    "left": ["/nowhere"],
}
SECRET = "Zebra-umbrella"


@pytest.fixture
def home(tmp_path: Path) -> Path:
    (tmp_path / "inbox").mkdir()
    (tmp_path / "inbox" / f"task-monitor-20260105-{ROW}.md").write_text("open")
    made = tmp_path / "workrunner" / ROW
    made.mkdir(parents=True)
    return made


@pytest.fixture
def seat(monkeypatch: pytest.MonkeyPatch) -> FakeSeat:
    made = FakeSeat()
    module = ModuleType("document_deliverables.plumbing.seat")
    module.__dict__["open_seat"] = lambda app, repo, home: made
    monkeypatch.setitem(sys.modules, "document_deliverables.plumbing.seat", module)
    return made


def command(home: Path, verb: str, *rest: str, row: str = ROW) -> int:
    return tool.main([verb, row, *rest, "--home", str(home.parent), "--seat-app", "seat-one"])


def test_every_verb_is_in_the_manual_and_needs_the_words_it_shows() -> None:
    manual = tool.__doc__ or ""
    assert all(f"\n  {verb} <request>" in manual for verb in tool.VERBS)


@pytest.mark.parametrize("verb", tool.VERBS)
def test_no_verb_does_anything_on_a_request_that_is_no_longer_ours(
    verb: str, seat: FakeSeat, home: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    rest = FITTING.get(verb, [])
    seat.rows[ROW]["taker"] = "smd"
    assert command(home, verb, *rest) == 1
    assert "gone back to SMD. Do nothing more on it" in capsys.readouterr().out
    assert [c.op for c in seat.calls] == ["handover_row"]
    (home.parent.parent / "inbox" / "task-by-hand.md").write_text(ROW)
    assert command(home, verb, *rest) == 1
    assert "A person at SMD has taken this request over" in capsys.readouterr().out
    left = [str(p.relative_to(home)) for p in home.rglob("*") if p.is_file()]
    assert len(seat.calls) == 1 and left == ([first_copy.ASKED] if verb == "fetch" else [])  # what was asked for, alone


def test_the_operator_out_of_reach_is_said_and_never_taken_as_an_ending(
    seat: FakeSeat, home: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    seat.fail(error="seat_unreachable", op="handover_row")
    assert command(home, "related") == 1
    out = capsys.readouterr().out
    assert "could not be reached" in out and "Wait a few minutes and run it again" in out
    assert "finish by saying so" not in out
    for code in tool.STOP:
        assert tool.stopped(code) == tool.STOP[code]
    assert "say so" in tool.stopped("something_else")


def test_wrong_words_and_a_wrong_name_are_said_before_the_seat_is_asked(
    seat: FakeSeat, home: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    assert command(home, "read", "file-1") == 1 and "wrong number of words" in capsys.readouterr().out
    assert command(home, "thread", row="../x") == 1 and "no open request by that name" in capsys.readouterr().out
    assert not seat.calls


def test_the_files_verbs_work_end_to_end(
    seat: FakeSeat, home: Path, capsys: pytest.CaptureFixture[str], tmp_path: Path
) -> None:
    fid = seat.add_file("Picture.png", b"png")
    assert command(home, "cases", "invented", "one") == 0
    assert command(home, "matter", "1001", MATTER) == 0
    assert command(home, "list") == 0
    assert command(home, "fetch", fid) == 0
    assert command(home, "read", fid, "1") == 1
    assert "UNREAD: pages 1" in capsys.readouterr().out
    mine = tmp_path / "mine.txt"
    mine.write_text(SECRET)
    assert command(home, "save", fid, "1", str(mine)) == 0
    assert command(home, "read", fid, "1") == 0
    assert SECRET not in capsys.readouterr().out


def test_ready_made_runs_are_given_this_firms_own_settings_and_the_words(
    seat: FakeSeat, home: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    given: list[object] = []

    def ready(home: Path, rest: list[str], settings: dict[str, object], say: Callable[[str], None]) -> bool:
        given.extend([home, rest, settings])
        say("started")
        return False

    monkeypatch.setattr(cost, "settings", lambda repo, app: {"app": app})
    assert command(home, "ready") == 0 and "There is no ready-made run" in capsys.readouterr().out
    monkeypatch.setattr(ready_made, "ready", ready)
    assert command(home, "ready", "one", "start", "3-5") == 1 and capsys.readouterr().out == "started\n"
    assert given == [home, ["one", "start", "3-5"], {"app": "seat-one"}]


def test_the_library_is_asked_only_once_the_request_is_laid_out(
    seat: FakeSeat, home: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    given: list[object] = []

    def lay(*args: object, settings: dict[str, object]) -> tuple[bool, list[str]]:
        given.extend([*args[3:], settings])
        return bool(args[3]), ["line one", "line two"]

    monkeypatch.setattr(library, "lay", lay)
    monkeypatch.setattr(tool, "firm", lambda repo, app: {"app": app})
    assert command(home, "library") == 1 and "Run `thread` first" in capsys.readouterr().out
    command(home, "thread")
    capsys.readouterr()
    assert command(home, "library", "some", "kind", "--for", "Robin Doe") == 0
    assert given == ["some kind", "Robin Doe", {"app": "seat-one"}]
    assert capsys.readouterr().out == "line one\nline two\n"
    assert command(home, "library") == 1  # what the library says of itself is the answer


def test_a_firms_own_settings_are_found_by_its_seat(tmp_path: Path) -> None:
    held = {"workspaces": {"one": {"seat_app": "seat-one", "workrunner": {"x": 1}}, "two": {"seat_app": "seat-two"}}}
    thread.whole(tmp_path / "operator" / "ops-machine" / "workspaces.json", json.dumps(held))
    assert tool.firm(tmp_path, "seat-one") == {"x": 1}
    assert tool.firm(tmp_path, "seat-two") == {} == tool.firm(tmp_path, "")


def test_a_command_that_breaks_says_what_to_do_and_logs_no_words_of_the_client(
    seat: FakeSeat, home: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    def broken(*_: object) -> bool:
        raise ValueError(SECRET)

    monkeypatch.setattr(thread, "lay", broken)
    assert command(home, "thread") == 1
    got = capsys.readouterr()
    assert SECRET not in got.out + got.err
    assert got.err.startswith(f"document_deliverables.tool thread {ROW} ValueError test_tool.py:")
    assert "Run it once more" in got.out


def test_no_line_tells_an_agent_to_end_and_be_started_again() -> None:
    """Every string the command can print, its comments apart."""
    folder = Path(tool.__file__).parent
    for path in (folder / "tool.py", folder / "plumbing" / "thread.py", folder / "plumbing" / "files.py"):
        strings = [n.value for n in ast.walk(ast.parse(path.read_text())) if isinstance(n, ast.Constant)]
        words = [s.lower() for s in strings if isinstance(s, str)]
        wrong = ("resume", "end your turn", "you will be started", "end now")
        assert words and [w for w in words if any(bad in w for bad in wrong)] == [], path.name


# -- the settings --------------------------------------------------------------------------------------------------------


def denied(command: str) -> bool:
    rules = [d[5:-1] for d in SETTINGS["permissions"]["deny"] if d.startswith("Bash(")]
    return any(fnmatch.fnmatchcase(command, rule) for rule in rules)


@pytest.mark.parametrize(
    "command",
    [
        *(f"{CALL} -m {adapters}.row_tools thread {ROW}" for adapters in ("workrunner_adapters", f"{SYSTEM}.support")),
        *(f"{CALL} -m {runner}.core.cli" for runner in ("workrunner", f"{SYSTEM}.runs")),
        *(
            f"{CALL} {said}"
            for p in ("eight", SYSTEM)
            for said in (
                f"-m {p}.plumbing.take {ROW}",
                f"-c 'from {p}.plumbing import ops'",
                f"-c 'from {p} import finish'",
                f"-c 'import {p}.finish'",
                f"{p}/plumbing/take.py",
                *(f"-m {p}.{m} {ROW}" for m in PROGRAMS),
                *(f"operator/{p}/{m}.py" for m in PROGRAMS),
            )
        ),
        *(
            f"{CALL} -m {p}.{m} x"
            for p in ("jobs", "tasks")
            for m in ("handover_seat", "handed_seat", "seat", "workspace_seat", "filing")
        ),
        *(f"{CALL} -c 'from {p}.seat import x'" for p in ("jobs", "tasks")),
        "fly ssh console -a app",
        "/usr/local/bin/fly ssh sftp",
        "cat ~/.ops-secrets",
        "echo $FLY_API_TOKEN",
        "echo x > ~/state/monitor/eight/x.json",
        f"rm ~/workrunner/{ROW}/finish/one.json",
        f"echo 99 > ~/workrunner/{ROW}/cap_usd",
    ],
)
def test_what_saves_sends_or_spends_is_refused(command: str) -> None:
    assert denied(command)


def test_a_program_that_runs_under_two_names_is_refused_under_both() -> None:
    """``jobs.x`` is the program ``tasks.x``: one the list refuses by either name is refused by the other too."""
    pairs = [(f"jobs.{m.name}", f"tasks.{m.name}") for m in pkgutil.iter_modules(tasks.__path__)]
    refused = [pair for pair in pairs if any(denied(f"{CALL} -m {name} x") for name in pair)]
    assert ("jobs.handover_seat", "tasks.handover_seat") in refused
    assert [name for pair in refused for name in pair if not denied(f"{CALL} -m {name} x")] == []
    same = [importlib.import_module(old).__name__ == importlib.import_module(new).__name__ for old, new in refused]
    assert all(same)


def test_a_program_of_this_system_is_refused_by_its_old_name_and_its_new_one() -> None:
    """Every module of the three old packages, run or imported either way: a rename must not open one."""
    system = Path(tool.__file__).parent
    olds = {"eight": "", "workrunner": "runs", "workrunner_adapters": "support"}
    pairs = []
    for old, folder in olds.items():
        for path in sorted((system / folder).rglob("*.py")):
            inside = path.relative_to(system / folder)
            if "tests" in inside.parts or path.stem == "__init__" or (not folder and inside.parts[0] in olds.values()):
                continue
            module = ".".join(inside.with_suffix("").parts)
            pairs.append((f"{old}.{module}", ".".join(filter(None, (SYSTEM, folder, module)))))
    assert len(pairs) > 100 and ("workrunner_adapters.seat_calls", f"{SYSTEM}.support.seat_calls") in pairs
    for shape in (f"{CALL} -m {{}} x", f"{CALL} -c 'import {{}}'"):
        opened = [p for p in pairs if len({denied(shape.format(name)) for name in p}) > 1]
        assert opened == []
    assert [n for p in pairs if p[0].startswith("workrunner") for n in p if not denied(f"{CALL} -m {n}")] == []


#: Beside the tool and its pages, the folders of the system and the modules in each, as the tree has them.
ROOT = Path(tool.__file__).resolve().parent
FOLDERS = sorted({p.relative_to(ROOT).parts[0] for p in ROOT.rglob("*.py") if p.parent != ROOT} - {"tests"})
MODULES = [
    p.relative_to(ROOT)
    for p in sorted(ROOT.rglob("*.py"))
    if "tests" not in p.relative_to(ROOT).parts and p.name != "__init__.py"
]


def parts(command: str) -> list[str]:
    """The commands of a line, each judged alone as Claude Code does: a session may also give them one at a time."""
    return [part.strip() for part in command.replace("&&", ";").split(";")]


@pytest.mark.parametrize("folder", FOLDERS)
def test_no_folder_of_the_system_is_reached_from_inside_it_or_by_its_short_name(folder: str) -> None:
    """A new folder is held the day it is added: the names come from the tree. FALSIFIER: drop a ``-m`` rule, or the one
    that ends in the system's own name."""
    for path in (m for m in MODULES if m.parts[0] == folder):
        name, last = ".".join(path.with_suffix("").parts), path.stem
        for python in ("python", "python3", "../runners/tasks/.venv/bin/python"):
            for line in (f"-m {name} save {ROW}", f"{path} save {ROW}", f"./{path} {ROW}", f"-c 'import {name} as x'"):
                assert denied(f"{python} {line}"), line
        for asked in (f"-c 'from {folder} import {path.parts[1]}'", f"{SYSTEM}/{path}", f"-m {SYSTEM}.{name}"):
            assert denied(f"python {asked}"), asked
        for to in (f"cd {SYSTEM}/{path.parent}", f"cd '/x/operator/{SYSTEM}/{path.parent}/'"):
            assert denied(parts(f"{to} && python {last}.py {ROW}")[0])


@pytest.mark.parametrize("way", ["cd {}", "cd ./{}/", 'cd "/x/operator/{}"', "cd '{}/'", "ln -s $PWD/{} /tmp/x",
                                 "cp -r {} /tmp/x", "PYTHONPATH=$PWD/{} python -m x", "PYTHONPATH={}:$PWD python -m x",
                                 "pushd {}"])  # fmt: skip
def test_no_session_stands_in_the_systems_folder_or_takes_it_elsewhere(way: str) -> None:
    assert denied(way.format(SYSTEM))
    assert any(denied(part) for part in parts(f"{way.format(SYSTEM)} && python save.py {ROW}"))


def test_the_old_folder_and_the_launcher_are_no_way_round() -> None:
    assert denied("cd eight") and denied("cd /home/ops/ss-console/operator/eight")
    for name in ("task", "take", "hand-over", "coordinator"):
        assert denied(f"ops-machine/run {name} {ROW}") and denied(f"bash /x/operator/ops-machine/run {name} {ROW}")


#: What the launcher answers to: the labels of its own ``case``, so a name is held the day it is added.
LAUNCHER = ROOT.parent / "ops-machine" / "run"
ASKED = re.findall(r"^  ([a-z-]+)\)", LAUNCHER.read_text(encoding="utf-8"), re.M)


@pytest.mark.parametrize("name", ASKED)
def test_no_name_of_the_launcher_is_asked_from_beside_it(name: str) -> None:
    """Whatever the folder was called to get there. FALSIFIER: drop the ``*/run`` rule of the name, or ``./run *``."""
    for start in ("./run", "bash run", "sh run", "bash ./run", "/x/operator/ops-m*/run", "../o*/run", "OPS_REPO=/x ./run",
                  "env sh run", "timeout 60 ./run", "zsh run"):  # fmt: skip
        assert denied(f"{start} {name} {ROW}"), start
    assert denied(f"./run '{name}' {ROW}") and denied(f'bash run "{name}" {ROW}')


def test_the_launchers_folder_is_not_entered_and_what_an_agent_does_say_is_no_name_of_it() -> None:
    assert len(ASKED) > 15 and {"task", "take", "supervisor", "hand-over"} <= {*ASKED}
    assert denied("cd ops-m*") and denied("cd /home/ops/dev/ss-console/operator/ops-m*")
    for said in ("The run took an hour; the finish run is done", "a walk/run program, then rest", "the run is ready"):
        assert not denied(f"python - <<'E'\nprint('{said}')\nE") and not denied(f"cat > note.md <<'E'\n{said}\nE")
    for verb in ("ready", "thread", "library"):
        assert not denied(f"runners/tasks/.venv/bin/python -m {SYSTEM}.tool {verb} {ROW}")


# Every file of the system started or imported as something else, in one python that starts the package afresh each time.
REFUSED = """
import json, runpy, sys
from pathlib import Path
root, said = Path(sys.argv[1]), {}
own = {root.name, *(p.name for p in root.iterdir() if p.is_dir()), *json.loads(sys.argv[3])}
def fresh():
    for name in [m for m in sys.modules if m.partition(".")[0] in own]:
        del sys.modules[name]
for path in json.loads(sys.argv[2]):
    name = ".".join(Path(path).with_suffix("").parts)
    for way, at in (("path", root), ("module", root), ("import", root), ("near", (root / path).parent)):
        fresh()
        sys.path.insert(0, str(at))
        sys.argv[4:] = []
        try:
            if way == "path":
                runpy.run_path(str(root / path), run_name="__main__")
            elif way == "import":
                __import__(name)
            else:
                runpy.run_module(name if way == "module" else Path(path).stem, run_name="__main__", alter_sys=True)
            got = "ran"
        except BaseException as exc:
            got = "refused" if "goes by its full name alone" in str(exc) else type(exc).__name__ + " " + str(exc)[:200]
        said[path + " " + way] = got
        sys.path.remove(str(at))
print("@@" + json.dumps(said))
"""


def test_a_file_of_the_system_goes_by_its_full_name_alone_whoever_starts_it(tmp_path: Path) -> None:
    """The rule under the rules, for a command no list foresaw. FALSIFIER: take the call out of
    document_deliverables/__init__.py."""
    top = [m for m in MODULES if _asks_for_the_system(ROOT / m)]
    assert len(top) > 100 and {"plumbing/take.py", "support/hand_finish.py", "save.py"} <= {str(m) for m in top}
    names = json.dumps([str(m) for m in top])
    ran = _python(tmp_path, "-c", REFUSED, str(ROOT), names, json.dumps([m.stem for m in top]))
    said = json.loads(ran.stdout.rpartition("@@")[2])
    assert len(said) == 4 * len(top)
    assert {k: v for k, v in said.items() if v != "refused"} == {}


# Every module, as the first thing one python starts: by its full name, and by the old one a run begun before the move says.
STARTED = """
import json, runpy, sys
said = {}
for name in json.loads(sys.argv[1]):
    for module in [m for m in sys.modules if m.partition(".")[0] in ("document_deliverables", "eight", "workrunner", "workrunner_adapters")]:
        del sys.modules[module]
    sys.meta_path[:] = [f for f in sys.meta_path if type(f).__name__ != "_SameModule"]
    try:
        runpy.run_module(name, run_name="started", alter_sys=True)
    except SystemExit:
        pass  # a ``__main__`` that read its words
    except ImportError as exc:
        said[name] = str(exc)[:300]
print("@@" + json.dumps(said))
"""


def test_every_file_still_starts_by_its_full_name_and_its_old_one(tmp_path: Path) -> None:
    """What the launcher, the settings' commands, a step's child and the Coordinator say. FALSIFIER: refuse by path alone."""
    names = []
    for path in MODULES:
        whole = ".".join(path.with_suffix("").parts)
        names.append(f"{SYSTEM}.{whole}")
        old = {"support": "workrunner_adapters", "runs": "workrunner"}.get(path.parts[0])
        names.append(f"{old}.{whole.partition('.')[2]}" if old else f"eight.{whole}")
    ran = _python(tmp_path, "-c", STARTED, json.dumps(names))
    assert ran.returncode == 0, ran.stderr[-2000:]
    assert json.loads(ran.stdout.rpartition("@@")[2]) == {}
    # The two started by their path alone: the pickup, with the machine's own python, and the venv's check, with none of ours.
    for by_path in (["pickup/candidates.py", "--help"], ["support/tasks_python.py", "--help"]):
        ran = _python(tmp_path, *(["-I"] if "support/" in by_path[0] else []), str(ROOT / by_path[0]), *by_path[1:])
        assert ran.returncode in (0, 2) and "usage" in ran.stdout.lower() and not ran.stderr, ran.stderr


def _python(home: Path, *args: str) -> subprocess.CompletedProcess[str]:
    env = {"HOME": str(home), "PATH": os.environ["PATH"], "PYTHONPATH": os.pathsep.join(sys.path)}
    line = [sys.executable, *args]
    return subprocess.run(line, capture_output=True, text=True, env=env, cwd=home, check=False)  # noqa: S603 - this test's own python and arguments


def _asks_for_the_system(path: Path) -> bool:
    body = ast.parse(path.read_text(encoding="utf-8")).body
    return any(isinstance(n, ast.ImportFrom) and str(n.module).partition(".")[0] == SYSTEM for n in body)


@pytest.mark.parametrize("folder", ["jobs", "tasks"])
def test_an_agent_is_told_the_python_its_own_run_has(folder: str, monkeypatch: pytest.MonkeyPatch) -> None:
    """While the new venv is not made the programs run on the one before it, and a line with the new path starts nothing.
    FALSIFIER: write one of the two in finish.py ``Route.TOOLS``."""
    monkeypatch.setattr(sys, "executable", f"/home/ops/dev/ss-console/operator/runners/{folder}/.venv/bin/python")
    monkeypatch.setattr(coordinator, "PYTHON", runpy.run_path(str(ROOT.parent / "bin/lib/full_name.py"))["PYTHON"])
    rec = SimpleNamespace(row=ROW, home="/h", work="/w", place=SimpleNamespace(repo="/r"))
    (line,) = [x for x in coordinator.brief(rec, finish.Route.TOOLS, "lead.md", "").splitlines() if " && " in x]  # type: ignore[arg-type]
    command = line.partition(" && ")[2].replace("<verb>", "thread")
    assert command == f"runners/{folder}/.venv/bin/python -m document_deliverables.tool thread {ROW}"
    allow = [rule[5:-1] for rule in SETTINGS["permissions"]["allow"] if rule.startswith("Bash(")]
    assert any(fnmatch.fnmatchcase(command, rule) for rule in allow) and not denied(line)


def test_the_one_tool_is_allowed_by_every_name_a_session_was_told() -> None:
    """A session begun before the pull still says the old command, from the old venv."""
    allow = SETTINGS["permissions"]["allow"]
    for python in ("python", "runners/jobs/.venv/bin/python", "runners/tasks/.venv/bin/python"):
        for package in ("eight", SYSTEM):
            assert f"Bash({python} -m {package}.tool *)" in allow
            assert not denied(f"{python} -m {package}.tool thread {ROW}")


@pytest.mark.parametrize(
    "pair",
    [("handover_deliver", "handed_deliver"), ("handover_end", "handed_end"), ("job_note_send", "task_note_send")],
)
def test_a_broker_act_the_seat_renames_is_refused_under_both_names(pair: tuple[str, str]) -> None:
    for verb in pair:
        assert denied(f"{CALL} -c 'x.call(\"{verb}\")'"), verb


def test_the_tool_and_ordinary_work_are_not_refused() -> None:
    for verb in tool.VERBS:
        assert not denied(f"{CALL} -m document_deliverables.tool {verb} {ROW} {' '.join(FITTING.get(verb, []))}")
    row = f"/home/ops/workrunner/{ROW}"
    for ordinary in (f"cat {row}/inputs/request/thread.txt", f"ls '{row}/case-files/files'", "python3 build.py"):
        assert not denied(ordinary)
    assert not denied(f"grep -n finish {row}/case-files/files/plumbing.txt")


def test_the_agents_read_the_rows_folders_and_write_only_their_work() -> None:
    allow, deny = SETTINGS["permissions"]["allow"], SETTINGS["permissions"]["deny"]
    for root in ("~", "//home/ops"):
        assert {f"{act}({root}/workrunner/**)" for act in ("Edit", "Write")} <= set(deny)
        assert {f"{act}({root}/work/**)" for act in ("Read", "Edit", "Write")} <= set(allow)
        assert f"Read({root}/workrunner/**)" in allow and f"Read({root}/.ops-secrets)" in deny
    assert SETTINGS["disableAllHooks"] is True
