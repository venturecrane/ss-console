"""A request made into a record, once and on one route."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

from eight.plumbing import cost, reply, take
from eight.tests.plumbing.fake_seat import ROW, FakeSeat, killed_everywhere

OTHER = "01HZZZZZZZZZZZZZZZZZZZZZZ2"


@pytest.fixture
def home(tmp_path: Path) -> Path:
    return tmp_path / "workrunner" / ROW


def monitor(home: Path) -> Path:
    return home.parent.parent / "state" / "monitor"


def test_a_request_is_taken_with_its_limit_its_conversation_and_its_route(home: Path) -> None:
    seat = FakeSeat()
    assert take.route(home) == ""
    assert take.take(seat, home, {"limit_usd": 90}) == "to_monitor"
    assert take.route(home) == take.STANDALONE and cost.left(home) == 90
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


def test_the_conversation_is_the_old_codes_own_word(home: Path) -> None:
    """While both routes run, a request on one waits for a request of its conversation on the other."""
    from workrunner_adapters.handover_job import conversation_key

    seat = FakeSeat()
    take.take(seat, home, {})
    assert take.conversation(home) == conversation_key(seat.rows[ROW])
    seat.rows[ROW]["conversation_id"] = ""
    take.take(seat, home, {})
    assert take.conversation(home) == conversation_key(seat.rows[ROW])


def test_taken_again_it_learns_its_conversation_and_keeps_its_limit(home: Path) -> None:
    seat = FakeSeat()
    seat.rows[ROW]["conversation_id"] = ""
    take.take(seat, home, {"limit_usd": 90})
    alone = take.conversation(home)
    seat.rows[ROW]["conversation_id"] = "conv-1"
    (home / cost.RUNS).mkdir()  # its own agents have run by now
    assert take.take(seat, home, {"limit_usd": 500}) == "to_monitor"
    assert take.conversation(home) != alone and cost.left(home) == 90


@pytest.mark.parametrize("left", ["finish", "staged", cost.RUNS])
def test_a_request_begun_on_the_other_route_is_never_taken(home: Path, left: str) -> None:
    (home / left).mkdir(parents=True)
    seat = FakeSeat()
    assert take.take(seat, home, {}) == take.OTHER_ROUTE
    assert not seat.calls and take.route(home) == ""


def test_nor_is_one_a_lead_or_an_older_coordinator_holds(home: Path) -> None:
    lead = monitor(home) / "lead-abc"
    lead.mkdir(parents=True)
    (lead / "homes").write_text(f"/elsewhere/row\n{home}\n")
    assert take.take(FakeSeat(), home, {}) == take.OTHER_ROUTE
    (lead / "homes").write_text(f"{home}-another\n")
    at = monitor(home) / "eight" / ROW
    at.mkdir(parents=True)
    (at / "state.json").write_text("{}")
    assert take.take(FakeSeat(), home, {}) == take.OTHER_ROUTE
    (at / "state.json").unlink()
    assert take.take(FakeSeat(), home, {}) == "to_monitor"


@pytest.mark.parametrize("name", [reply.DONE, "delivered.json"])
def test_an_answered_request_is_not_taken(home: Path, name: str) -> None:
    (home / name).parent.mkdir(parents=True)
    (home / name).write_text("{}")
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
        assert take.route(got[1]) == take.STANDALONE and cost.left(got[1]) == 200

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
    monkeypatch.setattr("eight.plumbing.seat.open_seat", lambda *_: seat)
    argv = [ROW, "--seat-app", "hermes-one", "--repo", str(tmp_path), "--home", str(homes)]
    assert take.main(argv) == 0 and capsys.readouterr().out == f"WORKRUNNER_END {ROW} to_monitor\n"
    (homes / OTHER / "finish").mkdir(parents=True)
    assert take.main([OTHER, *argv[1:]]) == 0 and capsys.readouterr().out == f"WORKRUNNER_END {OTHER} to_monitor\n"
    assert take.route(homes / OTHER) == ""
    seat.rows[ROW]["taker"] = "smd"
    assert take.main(argv) == 1 and "handover_not_ours" in capsys.readouterr().out
    with pytest.raises(SystemExit):
        take.main(["../up", *argv[1:]])
