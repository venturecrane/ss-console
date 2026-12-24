"""Programs the settings declare: started one at a time, paid for, and asked about the finished work. Real processes."""

from __future__ import annotations

import json
import os
import signal
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest

from eight.plumbing import CASE_FILES, Row, cost, ready_made, save, since

ROW = Row("row", "<r@example.test>", "conv", "", "m", "1001", {"id": "row", "envelope": {"lane": "x"}})
#: Reports its pid, then waits for the file "go"; settles what it was told to and ends as told.
PROGRAM = """
import json, os, pathlib, sys, time
row, run = os.environ["OPS_SIDE_RUN"].split()
home = pathlib.Path(sys.argv[1]) / row
(home / "pid").write_text(str(os.getpid()))
with (home / "started").open("a") as f: f.write(json.dumps([run, sys.argv[2:]]) + "\\n")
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


# -- the finished work -------------------------------------------------------------------------------------------------


def judge(home: Path, tmp: Path, code: str, *names: str, **more: Any) -> list[ready_made.Finding]:
    entries = [entry(name=n, accept=["{python}", "-c", code], **more) for n in names or ("sorter",)]
    made = [{"path": "/w/One.docx", "file_id": "f-1"}, {"path": "/w/tmp.docx", "name": "Two.docx"}]
    return ready_made.accept(home, ROW, {"form": "new_document"}, made, firm(tmp, entry(name="silent"), *entries))


def test_accept_is_given_the_work_and_its_answer_goes_in_the_record(home: Path, tmp_path: Path) -> None:
    (home / CASE_FILES).mkdir(parents=True)
    kept = home / CASE_FILES / "f-1 As the client has it.docx"
    kept.write_bytes(b"x")
    assert ready_made.for_the_record(home) is None
    echo = "import sys; print(sys.stdin.read())"
    assert judge(home, tmp_path, echo, record="block") == []
    got = ready_made.for_the_record(home)
    assert got and got["block"]["row"] == ROW.raw and got["block"]["result"] == {"form": "new_document"}
    assert got["block"]["files"] == [
        {"path": "/w/One.docx", "name": "As the client has it.docx", "file_id": "f-1", "base": str(kept)},
        {"path": "/w/tmp.docx", "name": "Two.docx", "file_id": "", "base": ""},
    ]
    assert judge(home, tmp_path, "pass", record="block") == [] and ready_made.for_the_record(home) == {}


def test_any_finding_refuses_the_work_in_the_commands_own_words(home: Path, tmp_path: Path) -> None:
    assert judge(home, tmp_path, "pass") == []
    found = judge(home, tmp_path, "print('One is short.'); print('Two is wrong.'); raise SystemExit(1)", "a", "b")
    assert [(f.name, f.line, f.fixable) for f in found][:2] == [
        ("a", "One is short.", True),
        ("a", "Two is wrong.", True),
    ] and len(found) == 4
    assert ready_made.for_the_record(home) is None  # what was accepted before says nothing of this work
    assert not judge(home, tmp_path, "print('Nobody can.'); raise SystemExit(3)")[0].fixable


@pytest.mark.parametrize("code", ["raise ValueError", "raise SystemExit(2)", "print('x'); raise SystemExit(7)", "print('no json')"])  # fmt: skip
def test_a_command_that_broke_has_not_accepted_anything(home: Path, tmp_path: Path, code: str) -> None:
    with pytest.raises((ready_made.Unanswered, ValueError)):  # its answer was no JSON
        judge(home, tmp_path, code, record="block")
    assert ready_made.for_the_record(home) is None
    assert "ValueError" not in code or "ValueError" in (home / ready_made.BROKE).read_text()


def test_one_that_never_answers_or_is_not_there_has_not_either(
    home: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(ready_made, "ASK_S", 0.2)
    with pytest.raises(ready_made.Unanswered):
        judge(home, tmp_path, "import time; time.sleep(5)")
    with pytest.raises(ready_made.Unanswered):
        ready_made.accept(home, ROW, {}, [], firm(tmp_path, entry(accept=["/not/there"])))


def test_once_a_save_began_the_work_is_not_judged_again_and_its_record_stays(
    tmp_path: Path, home: Path, monkeypatch
) -> None:
    """A second judgement could refuse what the client already has, and would take away what the seat needs."""
    save.keep(home / ready_made.PASSED, {"block": {"a": 1}})
    monkeypatch.setattr(save, "began", lambda _home: True)
    settings = firm(tmp_path, entry(accept=["/bin/sh", "-c", "echo no; exit 3"], record="block"))
    assert ready_made.accept(home, ROW, {}, [], settings) == []
    assert ready_made.for_the_record(home) == {"block": {"a": 1}}


def test_a_run_never_has_the_name_of_the_leads_step(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setenv(since.STEP, "lead")
    assert since.STEP not in ready_made._env(firm(tmp_path))
