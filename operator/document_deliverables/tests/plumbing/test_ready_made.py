"""Programs the settings declare: started one at a time and paid for. Real processes."""

from __future__ import annotations

import json
import os
import signal
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest

from document_deliverables.plumbing import cost, ready_made

#: Reports its pid, then waits for the file "go"; settles what it was told to and ends as told.
PROGRAM = """
import json, os, pathlib, sys, time
row, run = os.environ["OPS_SIDE_RUN"].split()
home = pathlib.Path(sys.argv[1]) / row
with (home / "started").open("a") as f: f.write(json.dumps([run, sys.argv[2:]]) + "\\n")
(home / "pid").write_text(str(os.getpid()))
while not (home / "go").exists(): time.sleep(0.01)
(home / "worker-runs" / (run + ".json")).write_text('{"total_cost_usd": 2}')
print("You will be resumed when it finishes.")
print("made it in out/one.txt")
sys.exit(int((home / "go").read_text() or 0))
"""


def entry(**more: Any) -> dict[str, Any]:
    start = ["{python}", "-c", PROGRAM, "{home_root}", "{words}"]
    return {
        "name": "sorter",
        "describe": "Sorts the invented things.",
        "start": start,
        "share_of_limit": 0.5,
        "work_waits": True,
        **more,
    }


def firm(tmp: Path, *entries: dict[str, Any]) -> dict[str, Any]:
    (tmp / "operator").mkdir(exist_ok=True)
    return {"repo": str(tmp), "seat_app": "hermes-one", "ready_made": list(entries)}


@pytest.fixture
def home(tmp_path: Path) -> Path:
    at = tmp_path / "homes" / "row"
    at.mkdir(parents=True)
    (at / cost.LIMIT).write_text("100")
    return at


def until(done: Callable[[], bool]) -> None:
    end = time.monotonic() + 20
    while not done():
        assert time.monotonic() < end, "it never happened"
        time.sleep(0.01)


def ask(home: Path, settings: dict[str, Any], *words: str) -> tuple[bool, str]:
    said: list[str] = []
    return ready_made.ready(home, list(words), settings, said.append), "\n".join(said)


def started(home: Path) -> list[Any]:
    at = home / "started"
    return [json.loads(line) for line in at.read_text().splitlines()] if at.exists() else []


def finish(home: Path, code: str = "0") -> None:
    (home / "go").write_text(code)
    until(lambda: not ready_made.running(home))


def test_the_runs_are_the_settings_own(home: Path, tmp_path: Path) -> None:
    ok, said = ask(home, firm(tmp_path))
    assert ok and "no ready-made run" in said
    ok, said = ask(home, firm(tmp_path, entry()))
    assert ok and "sorter: Sorts the invented things." in said and "ready row <name> start" in said
    for words in (["other", "start"], ["sorter"], ["sorter", "stop"], ["sorter", "status", "x"]):
        ok, said = ask(home, firm(tmp_path, entry()), *words)
        assert not ok and "sorter" in said
    assert not ready_made.running(home) and not (home / cost.RUNS).exists()


def test_one_is_started_goes_on_alone_and_is_paid_for(home: Path, tmp_path: Path) -> None:
    settings = firm(tmp_path, entry(), entry(name="other"))
    assert ask(home, settings, "sorter", "status") == (True, "sorter has not been started on this request.")
    ok, said = ask(home, settings, "sorter", "start", "Dana", "{row}; touch x")
    assert ok and "has started" in said and cost.left(home) == 50
    until(lambda: bool(started(home)))
    assert started(home) == [["sorter-1", ["Dana", "{row}; touch x"]]]  # the agent's words, as they are, to no shell
    ok, said = ask(home, settings, "sorter", "start", "Dana", "{row}; touch x")
    assert not ok and "going" in said
    for words in (["other", "start"], ["sorter", "start", "Robin"]):
        ok, said = ask(home, settings, *words)
        assert not ok and "Only one goes at a time" in said
    assert "going" in ask(home, settings, "sorter", "status")[1]
    assert ready_made.awaited(home, settings)
    assert not ready_made.awaited(home, firm(tmp_path, entry(work_waits=False)))  # going, and nobody waits for it
    finish(home)
    assert not ready_made.awaited(home, settings)
    ok, said = ask(home, settings, "sorter", "status")
    assert ok and said == "sorter has finished. It says: made it in out/one.txt"
    assert cost.left(home) == 98 and len(started(home)) == 1


def test_a_run_going_whose_name_has_left_the_settings_is_waited_for(home: Path, tmp_path: Path) -> None:
    ask(home, firm(tmp_path, entry()), "sorter", "start")
    assert ready_made.awaited(home, firm(tmp_path)) is True
    finish(home)
    assert ready_made.awaited(home, firm(tmp_path)) is False


def test_one_that_did_its_work_is_never_paid_for_twice(home: Path, tmp_path: Path) -> None:
    settings = firm(tmp_path, entry())
    (home / "go").write_text("0")
    ask(home, settings, "sorter", "start")
    until(lambda: not ready_made.running(home))
    ok, said = ask(home, settings, "sorter", "start")
    assert ok and "has done this already" in said and len(started(home)) == 1


def test_one_that_failed_may_be_started_again_a_few_times(home: Path, tmp_path: Path) -> None:
    settings = firm(tmp_path, entry())
    (home / "go").write_text("1")
    for n in (1, 2, 3):
        assert ask(home, settings, "sorter", "start")[0]
        until(lambda: not ready_made.running(home))
        ok, said = ask(home, settings, "sorter", "status")
        assert not ok and "without finishing" in said and len(started(home)) == n
    ok, said = ask(home, settings, "sorter", "start")
    assert not ok and "do without it" in said and len(started(home)) == 3


def test_a_killed_run_frees_its_place_and_counts_at_all_it_was_given(home: Path, tmp_path: Path) -> None:
    settings = firm(tmp_path, entry())
    ask(home, settings, "sorter", "start")
    until(lambda: (home / "pid").exists() and bool((home / "pid").read_text()))
    os.killpg(os.getpgid(int((home / "pid").read_text())), signal.SIGKILL)
    until(lambda: not ready_made.running(home))
    assert cost.left(home) == 50
    ok, said = ask(home, settings, "sorter", "status")
    assert not ok and "without finishing" in said
    (home / "go").write_text("0")
    assert ask(home, settings, "sorter", "start")[0]
    until(lambda: not ready_made.running(home))
    assert [run for run, _ in started(home)] == ["sorter-1", "sorter-2"] and cost.left(home) == 48


def test_a_starter_killed_before_the_run_leaves_the_place_free_and_the_money_counted(
    home: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def dies(*_: Any, **__: Any) -> None:
        raise KeyboardInterrupt

    settings = firm(tmp_path, entry())
    with monkeypatch.context() as m, pytest.raises(KeyboardInterrupt):
        m.setattr(ready_made.subprocess, "Popen", dies)
        ask(home, settings, "sorter", "start")
    assert not ready_made.running(home) and cost.left(home) == 50
    (home / "go").write_text("0")
    assert ask(home, settings, "sorter", "start")[0]
    until(lambda: not ready_made.running(home))
    assert len(started(home)) == 1


def test_nothing_starts_with_no_money_left(home: Path, tmp_path: Path) -> None:
    settings = firm(tmp_path, entry())
    (home / cost.LIMIT).write_text("0")
    ok, said = ask(home, settings, "sorter", "start")
    assert not ok and "cost limit" in said and not started(home)


def test_a_run_is_given_no_more_than_half_of_what_the_conversations_lead_last_had(home: Path, tmp_path: Path) -> None:
    """The bound of today's side runs (prepare_reads.py ``side_ceiling``), figured beside it here. FALSIFIER: give the
    run its share alone, and with 1,000 left it has 500."""
    from document_deliverables.support import prepare_reads

    (home / cost.LIMIT).write_text("1000")
    (home / "conversation").write_text("conv:invented\n")
    runs = tmp_path / "state" / "monitor" / "lead-conv:invented" / "runs"
    runs.mkdir(parents=True)
    (runs.parent / "homes").write_text(f"{home}\n")
    for n, usd in (("9", "900.00"), ("10", "40.00")):  # the newest by its number, not by its name
        (runs / f"{n}.given").write_text(usd + "\n")
        (runs / f"{n}.since").write_text("2026-01-05T00:00:00Z\n")
    settings, kinds = firm(tmp_path, entry()), ["sorter", "verify"]
    assert cost.beside(home, kinds) == prepare_reads.side_ceiling(home) == 20
    assert ask(home, settings, "sorter", "start")[0]
    assert (home / cost.RUNS / "sorter-1.given").read_text() == "20.000000\n" and cost.left(home) == 980
    assert cost.beside(home, kinds) == 0  # going: counted at all it was given
    until(lambda: bool(started(home)))
    finish(home)
    (home / cost.RUNS / "verify-1.given").write_text("5")
    assert cost.beside(home, kinds) == 13  # the 2 it cost, and the 5 of another
    (runs / "10.since").write_text("2099-01-05T00:00:00Z\n")
    assert cost.beside(home, kinds) == 20  # both before that lead's run began
    (runs / "10.given").write_text("not an amount")
    assert cost.beside(home, kinds) == 0 and not ask(home, settings, "sorter", "start", "Robin")[0]


def test_its_own_status_command_is_asked_only_when_nothing_runs(home: Path, tmp_path: Path) -> None:
    status = ["{python}", "-c", "import sys; open(sys.argv[1], 'a').write('x'); print('it stands well')",
              "{home_root}/{row}/asked"]  # fmt: skip
    settings = firm(tmp_path, entry(status=status))
    ask(home, settings, "sorter", "start")
    ask(home, settings, "sorter", "status")
    assert not (home / "asked").exists()
    finish(home)
    assert "It says: it stands well" in ask(home, settings, "sorter", "status")[1]
    assert (home / "asked").read_text() == "x"


def test_every_accept_declared_is_asked_and_only_a_judgment_is_taken(home: Path, tmp_path: Path) -> None:
    def judge(*judges: str) -> Any:
        runs = [entry(name=f"run_{n}", accept=["{python}", "-c", code]) for n, code in enumerate(judges)]
        try:
            return ready_made.accept(home, {"id": "row"}, {}, [], firm(tmp_path, entry(), *runs))
        except ready_made.Refused as no:
            return no.name, no.lines, no.fix

    says = "import sys; print({!r}); sys.exit({})".format
    assert judge() == {} and judge("pass") == {} and judge(says('{"a": 1}', 0), says('{"b": 2}', 0)) == {"a": 1, "b": 2}
    assert judge("pass", says("WRONG: this", 1)) == ("run_1", ["WRONG: this"], True)
    assert judge(says("not measured", 3)) == ("run_0", ["not measured"], False)
    for broken in (says("", 1), says("", 3), says("why", 2), says("passed", 0), says("[1]", 0), "raise SystemError"):
        assert judge(broken)[1] == [], broken
    gone = firm(tmp_path, entry(accept=[str(tmp_path / "no-such-program")]))
    with pytest.raises(ready_made.Refused) as no:
        ready_made.accept(home, {}, {}, [], gone)
    assert no.value.lines == []


def test_a_command_finds_the_task_package_where_the_launcher_does() -> None:
    """FALSIFIER: name a folder the launcher does not. It was runners/jobs, which only stands in for the old name."""
    operator = Path(__file__).resolve().parents[3]
    said = ready_made._there({"repo": str(operator.parent)})
    dirs = said["env"]["PYTHONPATH"].split(":")
    assert dirs == [str(operator), str(operator / "runners" / "tasks")]
    assert (Path(dirs[1]) / "tasks" / "__init__.py").is_file()
