"""A request made into a record, once."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

from document_deliverables.coordinator import limit
from document_deliverables.plumbing import take
from document_deliverables.tests.plumbing.fake_seat import ROW, FakeSeat, killed_everywhere

OTHER = "01HZZZZZZZZZZZZZZZZZZZZZZ2"


@pytest.fixture
def home(tmp_path: Path) -> Path:
    return tmp_path / "workrunner" / ROW


def test_a_request_is_taken_with_its_limit_its_conversation_and_its_route(home: Path) -> None:
    seat = FakeSeat()
    assert take.route(home) == ""
    assert take.take(seat, home, {"limit_usd": 90}) == "to_monitor"
    assert take.route(home) == take.STANDALONE and limit.left(home) == 90
    assert (home / take.MATTER).read_text() == "1001"
    assert [c.op for c in seat.calls] == ["handover_row"]


def test_two_requests_of_one_conversation_are_one_and_another_is_not(home: Path) -> None:
    seat = FakeSeat()
    second, third = home.with_name(OTHER), home.with_name(OTHER[:-1] + "3")
    seat.add_row(second.name)
    seat.add_row(third.name, conversation="conv-9")
    for at in (home, second, third):
        assert take.take(seat, at, {}) == "to_monitor"
    assert take.conversation(home) == take.conversation(second) != take.conversation(third)
    assert take.conversation(home.with_name("never-taken")) == "never-taken"


def test_one_the_seat_names_no_conversation_for_waits_for_no_other(home: Path) -> None:
    seat = FakeSeat()
    second = home.with_name(OTHER)
    seat.add_row(second.name)
    for row in (ROW, OTHER):
        seat.rows[row]["conversation_id"] = ""
        take.take(seat, home.with_name(row), {})
    assert take.conversation(home) != take.conversation(second)


def test_taken_again_it_learns_its_conversation_and_keeps_its_limit(home: Path) -> None:
    seat = FakeSeat()
    seat.rows[ROW]["conversation_id"] = ""
    take.take(seat, home, {"limit_usd": 90})
    alone = take.conversation(home)
    seat.rows[ROW]["conversation_id"] = "conv-1"
    (home / limit.RUNS).mkdir()  # its own agents have run by now
    assert take.take(seat, home, {"limit_usd": 500}) == "to_monitor"
    assert take.conversation(home) != alone and limit.left(home) == 90


@pytest.mark.parametrize("left", ["finish", "staged", limit.RUNS])
def test_one_with_no_route_is_taken_whatever_lies_in_its_home(home: Path, left: str) -> None:
    (home / left).mkdir(parents=True)
    assert take.take(FakeSeat(), home, {}) == "to_monitor" and take.route(home) == take.STANDALONE


def test_a_scheduled_run_is_taken_with_nothing_asked_of_the_seat(
    home: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setattr("document_deliverables.seat.door.open_seat", lambda *_: pytest.fail("the seat was opened"))
    argv = [ROW, "--seat-app", "hermes-one", "--repo", "/none", "--home", str(home.parent), "--routine", "watcher"]
    for _ in range(2):  # a claim offered again changes nothing
        assert take.main(argv) == 0 and capsys.readouterr().out == f"WORKRUNNER_END {ROW} to_monitor\n"
        assert take.route(home) == "routine watcher" and take.routine(home) == "watcher"
    assert not home.exists() and take.conversation(home) == ROW


def test_a_request_is_no_routine(home: Path) -> None:
    assert take.routine(home) == ""
    take.take(FakeSeat(), home, {})
    assert take.routine(home) == ""


def test_an_answered_request_is_not_taken(home: Path) -> None:
    home.mkdir(parents=True)
    (home / "delivered.json").write_text("{}")
    seat = FakeSeat()
    assert take.take(seat, home, {}) == "already_delivered" and not seat.calls


def test_what_the_seat_will_not_give_is_said_and_nothing_is_written(home: Path) -> None:
    for change, said in (({"closed": True}, "already_delivered"), ({"taker": "smd"}, "handover_not_ours")):
        seat = FakeSeat()
        seat.rows[ROW].update(change)
        assert take.take(seat, home, {}) == said
    del seat.rows[ROW]
    assert take.take(seat, home, {}).startswith("handover_row_")
    assert take.route(home) == "" and not home.exists()


def test_cut_short_anywhere_it_is_taken_whole_the_next_time(tmp_path: Path) -> None:
    made: list[int] = []

    def fresh() -> tuple[FakeSeat, Path]:
        made.append(1)
        return FakeSeat(), tmp_path / str(len(made)) / "workrunner" / ROW

    def whole(got: tuple[FakeSeat, Path]) -> None:
        assert take.route(got[1]) == take.STANDALONE and limit.left(got[1]) == 200

    assert killed_everywhere(fresh, lambda g: take.take(g[0], g[1], {}), lambda g: g[0], whole) >= 3


def test_a_death_between_two_files_leaves_a_request_that_is_taken_again(
    home: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    real, seat = take.whole, FakeSeat()
    for upto in range(3):  # the limit, once written, is not written again
        wrote: list[Any] = []

        def dies(path: Path, text: str, upto: int = upto, wrote: list[Any] = wrote) -> None:
            if len(wrote) == upto:
                raise KeyboardInterrupt
            wrote.append(path)
            real(path, text)

        monkeypatch.setattr(take, "whole", dies)
        with pytest.raises(KeyboardInterrupt):
            take.take(seat, home, {})
        assert take.route(home) == ""
    monkeypatch.setattr(take, "whole", real)
    assert take.take(seat, home, {}) == "to_monitor" and take.route(home) == take.STANDALONE


def test_the_command_says_what_the_claim_waits_for(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    at = tmp_path / "operator" / "ops-machine"
    at.mkdir(parents=True)
    (at / "workspaces.json").write_text(json.dumps({"workspaces": {"one": {"seat_app": "hermes-one"}}}))
    seat, homes = FakeSeat(), tmp_path / "workrunner"
    monkeypatch.setattr("document_deliverables.seat.door.open_seat", lambda *_: seat)
    argv = [ROW, "--seat-app", "hermes-one", "--repo", str(tmp_path), "--home", str(homes)]
    assert take.main(argv) == 0 and capsys.readouterr().out == f"WORKRUNNER_END {ROW} to_monitor\n"
    seat.rows[ROW]["taker"] = "smd"
    assert take.main(argv) == 1 and "handover_not_ours" in capsys.readouterr().out
    with pytest.raises(SystemExit):
        take.main(["../up", *argv[1:]])
