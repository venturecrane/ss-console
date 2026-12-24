"""The agents' one command: one gate before every verb, plain words out, and the settings the agents run under."""

from __future__ import annotations

import fnmatch
import json
import sys
from collections.abc import Callable
from pathlib import Path
from types import ModuleType

import pytest

from eight import tool
from eight.plumbing import cost, library, ready_made, save, since, thread
from eight.tests.plumbing.fake_seat import CLAIMED, MATTER, ROW, FakeSeat

SETTINGS = json.loads((Path(tool.__file__).parent / "settings.json").read_text())
CALL = "cd /home/ops/ss-console/operator && PYTHONPATH=$PWD:$PWD/runners/jobs runners/jobs/.venv/bin/python"
#: Each verb with words that fit it.
FITTING = {
    "cases": ["invented"],
    "matter": ["1001", MATTER],
    "fetch": ["file-1"],
    "read": ["file-1", "1"],
    "save": ["file-1", "1", "/nowhere"],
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
    module = ModuleType("eight.plumbing.seat")
    module.__dict__["open_seat"] = lambda app, repo, home: made
    monkeypatch.setitem(sys.modules, "eight.plumbing.seat", module)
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
    assert len(seat.calls) == 1 and not list(home.iterdir())


def test_the_operator_out_of_reach_is_said_and_never_taken_as_an_ending(
    seat: FakeSeat, home: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    seat.fail(error="seat_unreachable", op="handover_row")
    assert command(home, "new") == 1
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


def test_new_says_whether_to_read_again(seat: FakeSeat, home: Path, capsys: pytest.CaptureFixture[str]) -> None:
    assert command(home, "new") == 1 and "run `thread` and read it" in capsys.readouterr().out
    assert command(home, "thread") == 0
    capsys.readouterr()
    assert command(home, "new") == 0 and "Nothing new" in capsys.readouterr().out
    seat.mail["conv-1"].append(seat.message("m-2", SECRET, "2026-01-05T10:30:00.000Z"))
    seat.rows[ROW]["envelope"] = {"seat_notes": [{"request_ref": "r", "text": SECRET}]}
    assert command(home, "new") == 0
    out = capsys.readouterr().out
    assert "1 new email(s) and a note from the Operator" in out and SECRET not in out


def test_only_a_leads_own_reading_is_what_the_work_is_made_from(
    seat: FakeSeat, home: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def read_to() -> str:
        return str(since.mark(home)["read_to"])

    assert command(home, "thread") == 0  # a Worker's or a Checker's
    with pytest.raises(save.Stop, match="thread_unread"):
        read_to()
    monkeypatch.setenv(since.STEP, "lead 1")
    seat.fail(error="mailbox_unread", op="answer_thread")
    assert command(home, "thread") == 1
    with pytest.raises(save.Stop, match="thread_unread"):
        read_to()  # not whole: nothing was read
    assert command(home, "thread") == 0 and read_to() == CLAIMED
    monkeypatch.delenv(since.STEP)
    seat.mail["conv-1"].append(seat.message("m-2", SECRET, "2026-01-05T10:30:00.000Z"))
    assert command(home, "thread") == 0 and thread.read_to(home) == "2026-01-05T10:30:00.000Z"
    assert read_to() == CLAIMED  # no Lead has read it
    assert since.ours(seat, home).claimed_at == CLAIMED
    with pytest.raises(save.Stop, match="new_email"):
        since.unchanged(seat, home)


def test_mail_a_lead_reads_later_in_the_same_step_is_read(
    seat: FakeSeat, home: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv(since.STEP, "lead 1")
    assert command(home, "thread") == 0
    seat.mail["conv-1"].append(seat.message("m-2", SECRET, "2026-01-05T10:30:00.000Z"))
    assert command(home, "thread") == 0
    since.unchanged(seat, home)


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
    assert got.err.startswith(f"eight.tool thread {ROW} ValueError test_tool.py:")
    assert "Run it once more" in got.out


def test_no_line_tells_an_agent_to_end_and_be_started_again() -> None:
    folder = Path(tool.__file__).parent
    for path in (folder / "tool.py", folder / "plumbing" / "thread.py", folder / "plumbing" / "files.py"):
        words = path.read_text().lower()
        for wrong in ("resume", "end your turn", "you will be started", "end now"):
            assert wrong not in words, f"{path.name}: {wrong}"


# -- the settings --------------------------------------------------------------------------------------------------------


def denied(command: str) -> bool:
    rules = [d[5:-1] for d in SETTINGS["permissions"]["deny"] if d.startswith("Bash(")]
    return any(fnmatch.fnmatchcase(command, rule) for rule in rules)


@pytest.mark.parametrize(
    "command",
    [
        f"{CALL} -m workrunner_adapters.row_tools thread {ROW}",
        f"{CALL} -m eight.plumbing.saves {ROW}",
        f"{CALL} -c 'from eight.plumbing import ops'",
        f"{CALL} -c 'from eight import finish'",
        f"{CALL} -c 'import eight.finish'",
        f"{CALL} -m eight.coordinator {ROW}",
        f"{CALL} -c 'from jobs.seat import x'",
        f"{CALL} eight/plumbing/reply.py",
        "fly ssh console -a app",
        "/usr/local/bin/fly ssh sftp",
        "cat ~/.ops-secrets",
        "echo $FLY_API_TOKEN",
        f"{since.STEP}=x {CALL} -m eight.tool thread {ROW}",
        "echo x > ~/state/monitor/eight/x.json",
        f"rm ~/workrunner/{ROW}/saves/one.json",
        f"echo 99 > ~/workrunner/{ROW}/cap_usd",
    ],
)
def test_what_saves_sends_or_spends_is_refused(command: str) -> None:
    assert denied(command)


def test_the_tool_and_ordinary_work_are_not_refused() -> None:
    for verb in tool.VERBS:
        assert not denied(f"{CALL} -m eight.tool {verb} {ROW} {' '.join(FITTING.get(verb, []))}")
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
