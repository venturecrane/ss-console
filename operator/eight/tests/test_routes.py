"""Which route a request is on, and what starts, stops and gives up one on the standalone route. Real processes where
a process is the point. Every value is invented."""

from __future__ import annotations

import fcntl
import json
import os
import subprocess
import sys
import time
from pathlib import Path

import pytest

from eight import agents, coordinator, supervisor, tool
from eight.plumbing import cost, take
from eight.plumbing import seat as seat_module
from eight.record import Record
from eight.tests.stand import ROW, SEAT_APP, Stand

OPERATOR = Path(__file__).resolve().parents[2]
REAL_LAUNCH = agents.launch


@pytest.fixture
def s(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Stand:
    return Stand(tmp_path, monkeypatch)


@pytest.mark.parametrize("said", [True, "standalone", None, False, "Standalone", 1])
def test_only_the_two_words_switch_it_on_and_a_request_keeps_the_route_it_was_taken_on(s: Stand, said: object) -> None:
    s.switch(said)
    assert s.place.switch() == (said if said is True or said == "standalone" else False)
    assert s.place.switch() is not True or said is True
    assert s.place.open_rows() == [ROW]  # taken standalone: still ours, whatever the switch says now
    assert Record(s.place, ROW).route == "standalone" and s.go() == "filed"


def test_a_request_of_the_route_before_is_not_ours_once_it_is_switched_off(s: Stand) -> None:
    (Record(s.place, ROW).dir / take.ROUTE).unlink()
    assert s.place.open_rows() == [ROW] and coordinator.route_of("").__module__ == "eight.old_route"
    s.switch(None)
    assert s.place.open_rows() == []


def test_the_standalone_route_never_loads_the_code_before_it() -> None:
    """So that deleting old_route.py, and all it uses, is all that is left to do."""
    code = """import sys
class No:
    def find_spec(self, name, *_a):
        if name.split(".")[0] in ("workrunner_adapters", "workrunner", "packs"):
            raise RuntimeError(name)
sys.meta_path.insert(0, No())
import eight.supervisor, eight.coordinator, eight.tool, eight.plumbing.take
eight.coordinator.route_of("standalone")
try:
    eight.coordinator.route_of("")
except RuntimeError:
    print("only the old one")
"""
    path = os.pathsep.join((str(OPERATOR), str(OPERATOR / "runners" / "jobs"), os.environ.get("PYTHONPATH", "")))
    env = {**os.environ, "PYTHONPATH": path}  # as bin/ops-monitor gives it: a new Python has no conftest.py
    got = subprocess.run(  # noqa: S603 - no shell: this test's own few lines
        [sys.executable, "-c", code], cwd=OPERATOR, env=env, capture_output=True, text=True, check=True
    )
    assert got.stdout == "only the old one\n"


def test_an_agent_is_started_with_this_routes_settings_and_seat(s: Stand, tmp_path: Path, monkeypatch) -> None:
    shim = tmp_path / "claude"
    shim.write_text(f"""#!{sys.executable}
import json, os, sys
print(json.dumps({{"total_cost_usd": 1, "result": json.dumps([sys.argv, os.environ.get("OPS_SEAT_APP"), os.environ.get("EIGHT_LEAD_STEP")])}}))
""")
    (tmp_path / "ops-job").write_text('#!/bin/sh\nexec "$@"\n')
    for name in ("claude", "ops-job"):
        (tmp_path / name).chmod(0o755)
    monkeypatch.setattr(agents, "OPS_JOB", str(tmp_path / "ops-job"))
    monkeypatch.setattr(agents, "CLAUDE", str(shim))
    monkeypatch.setattr(agents, "launch", REAL_LAUNCH)
    rec = Record(s.place, ROW)
    assert rec.take()
    route = coordinator.Coordinator(rec, s.seat).route
    monkeypatch.setenv("EIGHT_LEAD_STEP", "left over")  # in nobody's run but the Lead's own
    argv, seat_app, step = json.loads(agents.run(rec, route, "lead", "words", lead=True))
    assert step == "lead" and json.loads(agents.run(rec, route, "worker", "words"))[2] is None
    rec.drop()
    assert argv[argv.index("--settings") + 1] == str(s.repo / "operator" / "eight" / "settings.json")
    assert seat_app == SEAT_APP and float(argv[argv.index("--max-budget-usd") + 1]) == 25.0
    assert cost.left(s.row_home) == 48.0
    allowed = json.loads((OPERATOR / "eight" / "settings.json").read_text())["permissions"]["allow"]
    assert "Bash(runners/jobs/.venv/bin/python -m eight.tool *)" in allowed
    assert "runners/jobs/.venv/bin/python -m eight.tool <verb>" in route.TOOLS


def test_the_agents_are_told_of_every_verb_and_that_nobody_resumes_them(s: Stand) -> None:
    assert s.go() == "filed"
    for step, told, settings in s.ran:
        words = " ".join(told.split())
        assert "Nobody resumes you." in words and "row_tools" not in words and "{" not in words.split("---")[0][:900], (
            step
        )
        assert all(f" {verb}" in words for verb in tool.VERBS) and settings.name == "settings.json"


# -- the Supervisor ----------------------------------------------------------------------------------------------------


def look(s: Stand, monkeypatch: pytest.MonkeyPatch, **orders: tuple[str, str]) -> list[str]:
    started: list[str] = []
    monkeypatch.setattr(supervisor, "start", lambda _place, row: started.append(row))
    monkeypatch.setattr(supervisor, "orders", lambda _place, _lines: orders)
    assert supervisor.look(s.place)
    return started


def test_one_given_up_goes_back_on_the_seat_and_smd_is_told_once(s: Stand, monkeypatch: pytest.MonkeyPatch) -> None:
    s.seat.unreachable(100_000)
    assert look(s, monkeypatch) == [ROW] and s.go().startswith("stopped:")
    assert look(s, monkeypatch) == [ROW] and s.go().startswith("stopped:")  # started again once
    assert look(s, monkeypatch) == [ROW] and len(s.smd()) == 1  # told, and its Coordinator gives the row back
    s.seat.faults.clear()
    assert s.go() == "person:supervisor" and s.place.open_rows() == [] and len(s.smd()) == 1 and not s.replies()
    assert [c.op for c in s.seat.calls if c.landed].count("handover_end") == 1


def test_one_whose_giving_back_dies_too_is_closed_and_smd_told_no_second_time(s: Stand, monkeypatch) -> None:
    look(s, monkeypatch)
    rec = Record(s.place, ROW)
    rec.save(told="supervisor", restarts=1, stopped="killed")
    assert look(s, monkeypatch) == [] and s.place.open_rows() == [] and s.smd() == []


def test_a_second_request_waits_for_the_first_but_not_for_one_a_person_took(s: Stand, monkeypatch) -> None:
    other = ROW[:-1] + "0"  # an earlier one of the same conversation
    s.seat.add_row(other, "matter-1")
    (s.home / "inbox" / f"task-monitor-20260101T100000-{other}.md").write_text("A request.\n")
    (s.home / "workrunner" / other).mkdir()
    assert take.take(s.seat, s.home / "workrunner" / other, s.settings) == take.TAKEN
    assert look(s, monkeypatch) == [other]
    monkeypatch.setattr(supervisor.thread, "held_by_person", lambda home: home.name == other)
    assert look(s, monkeypatch) == [ROW]


# -- the workspace's timer ---------------------------------------------------------------------------------------------


@pytest.fixture
def tick(s: Stand, tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    """bin/ops-monitor itself, once; what it ran, one word each."""
    bin_, ran = tmp_path / "bin", tmp_path / "ran"
    bin_.mkdir()
    lock = "import fcntl, sys\ntry:\n    fcntl.flock(int(sys.argv[2]), 6)\nexcept OSError:\n    sys.exit(1)\n"
    for name, text in (("flock", f"#!{sys.executable}\n{lock}"), ("ops-job", '#!/bin/sh\nexec "$@"\n'),
                       ("python", f'#!/bin/sh\necho "$2" >> {ran}\n[ "$3" != held ] || exit 3\n'),
                       ("claude", f"#!/bin/sh\necho lead >> {ran}\n"), ("curl", "#!/bin/sh\n")):  # fmt: skip
        (bin_ / name).write_text(text)
        (bin_ / name).chmod(0o755)
    (bin_ / "lib.sh").write_text(f"checkout_to_main() {{ echo refreshed >> {ran}; }}\n")
    for name, value in (("PATH", f"{bin_}:{os.environ['PATH']}"), ("OPS_REPO", s.repo), ("OPS_SEAT_APP", SEAT_APP),
                        ("OPS_PY", bin_ / "python"), ("OPS_CHECKOUT_LIB", bin_ / "lib.sh"), ("OPS_MONITOR_WAIT", 1),
                        ("OPS_JOB", bin_ / "ops-job"), ("OPS_CLAUDE_SHIM", bin_ / "claude")):  # fmt: skip
        monkeypatch.setenv(name, str(value))

    def once() -> list[str]:
        ran.unlink(missing_ok=True)
        subprocess.run([str(OPERATOR / "ops-machine/bin/ops-monitor")], check=True, timeout=30)  # noqa: S603 - no shell: this checkout's own bin/ops-monitor
        return ran.read_text().split() if ran.exists() else []

    return once


def test_standalone_runs_the_supervisor_and_no_lead_even_when_switched_off_with_one_open(s: Stand, tick) -> None:
    assert tick() == ["refreshed", "eight.supervisor"]
    route = Record(s.place, ROW).dir / take.ROUTE
    route.unlink()
    assert tick() == ["refreshed", "eight.supervisor"]  # one begun on the route before it is the Supervisor's too
    route.write_text("standalone\n")
    s.switch(None)
    assert "eight.supervisor" in tick() and "lead" not in tick()
    s.go()
    assert "eight.supervisor" not in tick()


def test_the_code_is_not_changed_under_a_ready_made_run(s: Stand, tick) -> None:
    (s.row_home / "ready").mkdir()
    with (s.row_home / "ready" / "lock").open("w") as held:
        fcntl.flock(held, fcntl.LOCK_EX)
        assert tick() == ["eight.supervisor"]
    assert "refreshed" in tick()


# -- a ready-made run, started as an agent starts it -------------------------------------------------------------------

PROGRAM = """import os, pathlib, sys, time
row, run = os.environ["OPS_SIDE_RUN"].split()
home = pathlib.Path(sys.argv[1]) / row
while not (home / "go").exists(): time.sleep(0.01)
(home / "worker-runs" / (run + ".json")).write_text('{"total_cost_usd": 2}')
print("made it in", home / "one.txt")
(home / "one.txt").write_text("made by the run: " + " ".join(sys.argv[2:]))
"""


def test_a_ready_made_run_is_started_through_the_tool_and_waited_for(s: Stand, capsys, monkeypatch) -> None:
    start = ["{python}", "-c", PROGRAM, "{home_root}", "{words}"]
    s.settings["ready_made"] = [{"name": "sorter", "describe": "Sorts things.", "start": start, "share_of_limit": 0.5,
                                 "work_waits": True}]  # fmt: skip
    monkeypatch.setattr(seat_module, "open_seat", lambda *_a: s.seat)
    waited: list[float] = []
    made: list[str] = []

    def ask(*words: str) -> str:
        assert tool.main(["ready", ROW, *words]) == 0
        return capsys.readouterr().out

    def works() -> None:
        assert "sorter" in ask() and "has started" in ask("sorter", "start", "one", "two")
        assert "A run is going" in ask("sorter", "status")
        s.new()  # it hands back while its run goes on, as it is told not to: the Checker waits for the run

    def sleeps(_s: float) -> None:
        waited.append(time.monotonic())
        (s.row_home / "go").touch()
        end = time.monotonic() + 20
        while not list((s.row_home / "ready").glob("*.end")) and time.monotonic() < end:
            time.sleep(0.01)

    def checks() -> None:
        assert "made it in" in ask("sorter", "status")
        made.append((s.row_home / "one.txt").read_text())

    s.does |= {"worker": works, "checker": checks}
    rec = Record(s.place, ROW)
    assert rec.take()
    try:
        assert coordinator.Coordinator(rec, s.seat, sleep=sleeps).run() == "filed" and waited
    finally:
        rec.drop()
    assert made == ["made by the run: one two"] and s.saved() == [b"the work"]
