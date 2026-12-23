"""One hourly invocation runs reader passes back to back (stock_reader.tick): each pass keeps every check of its
own, and any ending but ``ran`` stops the invocation. The firm, its seat and its papers are invented."""

from __future__ import annotations

import functools
import time
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

pytest.importorskip("docx", reason="python-docx is the jobs venv's")
pytest.importorskip("jobs.firmbase.own_papers", reason="the jobs runner is the jobs venv's")

from workrunner_adapters import stock_keeper_state as S
from workrunner_adapters import stock_reader as R
from workrunner_adapters.tests import stock_world as W
from workrunner_adapters.tests.test_library_find import BLAIR, Seat, _signed, _stock
from workrunner_adapters.tests.test_library_find import world as world
from workrunner_adapters.tests.test_stock_reader import _caps, _reader
from workrunner_adapters.tests.test_stock_reader import _spend_file as _spend_file

RAN = "STOCKREADER ran count 3 0 0.40"


def _papers(world: W.World) -> None:
    """Every listed file the seat can give (the invented firm lists 200 and holds a few)."""
    for rows in world.files.values():
        for r in rows:
            world.blobs.setdefault(r["id"], _signed("LETTER", BLAIR, r["id"].lower()))


def _script(lines: list[str]) -> tuple[Any, list[str]]:
    """A pass that answers the given endings in order (the loop's own behaviour, no seat)."""
    said: list[str] = []

    def one(_wr: Path, _app: str, _repo: Path) -> str:
        said.append(lines[len(said)])
        return said[-1]

    return one, said


def _tick(root: Path, one: Any, clock: Any = lambda: 0.0) -> tuple[str, list[str]]:
    printed: list[str] = []
    return R.tick(root / "wr", "hermes-x", root / "repo", one, clock, printed.append), printed


def test_passes_that_all_run_go_back_to_back_until_nothing_is_left(tmp_path: Path) -> None:
    done = "STOCKREADER first_fill_done nothing_left 2.00"
    one, said = _script([RAN] * 5 + [done, RAN])
    last, printed = _tick(tmp_path, one)
    assert last == done and len(said) == 6 and printed == said
    st = R.state(S.home(tmp_path / "wr"), time.time())
    assert st is not None and st["last"] == done  # the triage reads the last pass's ending, in its own format


@pytest.mark.parametrize(
    "end",
    ["STOCKREADER bad_answer 0.40", "STOCKREADER run_error 0.00", "STOCKREADER limit wall 3.00",
     "STOCKREADER limit yielded 0.20", "STOCKREADER stalled run_error_free", "STOCKREADER none roster_unreadable",
     "STOCKREADER skipped others_running", "STOCKREADER skipped reader_running", "STOCKREADER state_unreadable",
     "STOCKREADER spend_record_missing", "STOCKREADER spend_record_unwritable",
     "STOCKREADER charged_unfinished 3.00", "STOCKREADER off", "STOCKREADER some_ending_not_yet_written 1.00"],
)  # fmt: skip
def test_any_ending_but_ran_stops_the_invocation(tmp_path: Path, end: str) -> None:
    one, said = _script([RAN, end, RAN])
    assert _tick(tmp_path, one)[0] == end and said == [RAN, end]


def test_a_pass_that_finds_nothing_left_is_the_one_pass_it_always_was(tmp_path: Path) -> None:
    one, said = _script(["STOCKREADER first_fill_done capped 25.00", RAN])
    assert _tick(tmp_path, one) == ("STOCKREADER first_fill_done capped 25.00", said) and len(said) == 1


@pytest.mark.parametrize(("ends_at", "passes"), [(0.0, 9), (R.TICK_S - R.WALL_S - R.GRACE_S, 9),
                                                 (R.TICK_S - R.WALL_S - R.GRACE_S + 1, 1), (R.TICK_S * 2, 1)])  # fmt: skip
def test_a_pass_begins_only_while_one_more_ends_inside_the_hour(tmp_path: Path, ends_at: float, passes: int) -> None:
    """The clock is read before each further pass: one that could run to its own wall limit past the hour's bound
    is never begun."""
    one, said = _script([RAN] * 8 + ["STOCKREADER first_fill_done nothing_left 3.20", RAN])
    times = iter([0.0] + [ends_at] * 20)
    _tick(tmp_path, one, lambda: next(times))
    assert len(said) == passes


def test_the_cap_stops_the_invocation_and_no_pass_launches_past_it(
    world: W.World, monkeypatch: pytest.MonkeyPatch
) -> None:
    _caps(world, monkeypatch, {"first_fill_max_usd": 2.0})
    wr = world.root / "wr"
    _papers(world)
    stock, seat = _stock(world, monkeypatch), Seat(world)
    launcher, seen = _reader(world, stock, {}, cost=0.6)
    one = functools.partial(R.run, seat=seat, seat_stock=stock, launcher=launcher, running=lambda: False)
    last, printed = _tick(world.root, one)
    assert last == "STOCKREADER first_fill_done capped 1.20", printed
    assert len(seen) == 2 and all(p.startswith("STOCKREADER ran ") for p in printed[:-1])
    st = R.state(S.home(wr), time.time())
    assert st is not None and st["lifetime_usd"] == pytest.approx(1.2)


def test_a_lead_that_starts_between_passes_stops_the_next_launch(
    world: W.World, monkeypatch: pytest.MonkeyPatch
) -> None:
    _caps(world, monkeypatch, {"first_fill_max_usd": 20})
    _papers(world)
    stock, seat = _stock(world, monkeypatch), Seat(world)
    launcher, seen = _reader(world, stock, {}, cost=0.4)
    lead = SimpleNamespace(on=False)

    def launch_then_a_lead(argv: list[str], prompt: Path, out: Path) -> tuple[float | None, str]:
        lead.on = True
        return launcher(argv, prompt, out)

    one = functools.partial(R.run, seat=seat, seat_stock=stock, launcher=launch_then_a_lead, running=lambda: lead.on)
    last, printed = _tick(world.root, one)
    assert last == "STOCKREADER skipped others_running" and len(seen) == 1 and len(printed) == 2


def test_the_reader_command_prints_every_pass_and_ends_on_the_last(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """ops-library-keeper logs the command's last line; the command's last line is the last pass's ending."""
    one, said = _script([RAN, RAN, "STOCKREADER skipped others_running"])
    monkeypatch.setattr(R, "run", one)
    monkeypatch.setattr(R.signal, "signal", lambda *_a: None)  # the test process keeps its own SIGTERM
    args = SimpleNamespace(cmd="reader", workrunner=tmp_path / "wr", seat_app="hermes-x")
    assert R.cli(args, tmp_path) == 0
    assert capsys.readouterr().out.splitlines() == said and said[-1] == "STOCKREADER skipped others_running"
