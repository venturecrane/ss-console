"""One hourly invocation runs reader passes back to back (stock_reader.tick): each pass keeps every check of its
own, and any ending but ``ran`` stops the invocation. The firm, its seat and its papers are invented."""

from __future__ import annotations

import functools
import hashlib
import os
import sys
import threading
import time
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

pytest.importorskip("docx", reason="python-docx is the tasks venv's")
pytest.importorskip("tasks.firmbase.own_papers", reason="the task runner is the tasks venv's")

from document_deliverables.library.keeper import library_find as F
from document_deliverables.library.keeper import stock_keeper_state as S
from document_deliverables.library.keeper import stock_reader as R
from document_deliverables.support.tests import stock_world as W
from document_deliverables.support.tests.test_library_find import BLAIR, Seat, _signed, _stock
from document_deliverables.support.tests.test_library_find import world as world
from document_deliverables.support.tests.test_stock_reader import _caps, _reader
from document_deliverables.support.tests.test_stock_reader import _spend_file as _spend_file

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


@pytest.mark.parametrize(
    ("ends_at", "steps", "passes"),
    [(0.0, None, 9), (R.TICK_S - R.WALL_S - R.GRACE_S - R.NO_RECORD_S, None, 9),
     (R.TICK_S - R.WALL_S - R.GRACE_S - R.NO_RECORD_S + 1, None, 1),
     (R.TICK_S - R.WALL_S - R.GRACE_S - 700, {"pull": 400.0, "model": 999.0, "apply": 300.0}, 9),
     (R.TICK_S - R.WALL_S - R.GRACE_S - 699, {"pull": 400.0, "model": 999.0, "apply": 300.0}, 1),
     (R.TICK_S - R.WALL_S - R.GRACE_S - 5, {"pull": 2.0, "apply": 3.0}, 9),
     (R.TICK_S - R.WALL_S - R.GRACE_S - 5, {"pull": 2.0, "apply": "3"}, 1), (R.TICK_S * 2, None, 1)],
)  # fmt: skip
def test_a_pass_begins_only_while_its_pull_model_and_apply_end_inside_the_hour(
    tmp_path: Path, ends_at: float, steps: dict[str, Any] | None, passes: int
) -> None:
    """The clock is read before each further pass: one whose last recorded pull and apply, with the model run at
    its own wall limit, could end past the hour's bound is never begun; with no usable record, a fixed margin."""
    if steps is not None:
        S.write_json(S.home(tmp_path / "wr") / R.STATE, {"lifetime_usd": 0.0, R.STEP_S: steps})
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


class _Pulls:
    """A seat whose pulls take a moment each, and that counts how many run at once. Per matter: a file that
    comes, one the matter does not hold and one the seat errs on."""

    def __init__(self) -> None:
        self.lock, self.now, self.most, self.matters = threading.Lock(), 0, 0, []

    def __call__(self, op: str, args: dict[str, Any]) -> dict[str, Any]:
        assert op == "pull_files"
        with self.lock:
            self.now += 1
            self.most = max(self.most, self.now)
            self.matters.append(args["matter_id"])
        time.sleep(0.05)
        got, failed = {}, {}
        for fid, name in args["files"].items():
            if fid.endswith("ok"):
                (Path(args["dest"]) / name).write_bytes(fid.encode())
                got[fid] = hashlib.sha256(fid.encode()).hexdigest()
            else:
                failed[fid] = "not_held" if fid.endswith("gone") else "seat_error"
        with self.lock:
            self.now -= 1
        return {"ok": True, "sha256": got, "failed": failed}


def _rows(matters: int) -> list[dict[str, Any]]:
    return [{"id": f"P{m}{end}", "matter_id": f"MX{m}"} for m in range(matters) for end in ("ok", "gone", "busy")]


@pytest.mark.parametrize(("at_once", "matters"), [(2, 7), (3, 7), (4, 2), (2, 1)])
def test_a_pull_side_by_side_counts_each_file_as_one_after_another_does(
    tmp_path: Path, at_once: int, matters: int
) -> None:
    """What came, what the matter does not hold and what the seat erred on are the same at any width, and no more
    than the width run at once."""
    ends: list[tuple[Any, ...]] = []
    for width in (1, at_once):
        seat, refused, errors = _Pulls(), set[str](), set[str]()
        got = F.pull(seat, _rows(matters), tmp_path / f"w{width}", refused, errors, at_once=width)
        assert seat.most <= min(width, matters) and sorted(seat.matters) == [f"MX{m}" for m in range(matters)]
        ends.append(({k: v["sha256"] for k, v in got.items()}, refused, errors))
        assert all((tmp_path / f"w{width}" / f"{k}.docx").read_bytes() == k.encode() for k in got)
    assert ends[0] == ends[1] and len(ends[0][0]) == len(ends[0][1]) == len(ends[0][2]) == matters
    if matters > 1 and at_once > 1:
        seat = _Pulls()
        F.pull(seat, _rows(matters), tmp_path / "again", at_once=at_once)
        assert seat.most > 1  # side by side, not one after another


def test_a_pass_records_its_seconds_per_step_as_numbers_only(world: W.World, monkeypatch: pytest.MonkeyPatch) -> None:
    repo, wr = _caps(world, monkeypatch, {"first_fill_max_usd": 5}), world.root / "wr"
    _papers(world)
    stock, seat = _stock(world, monkeypatch), Seat(world)
    launcher, _seen = _reader(world, stock, {})
    assert R.run(wr, "hermes-x", repo, seat, stock, launcher, running=lambda: False).startswith("STOCKREADER ran ")
    st = R.state(S.home(wr), time.time())
    assert st is not None and set(st[R.STEP_S]) == {"pull", "model", "apply", "keeps"}
    assert all(type(st[R.STEP_S][k]) is float and st[R.STEP_S][k] >= 0 for k in ("pull", "model", "apply"))
    assert type(st[R.STEP_S]["keeps"]) is int and st[R.STEP_S]["keeps"] >= 0
    world.roster = b""  # a pass that stops before it pulls leaves the last pass's seconds as they were
    S.write_json(S.home(wr) / R.STATE, {**st, R.STEP_S: {"pull": 1.5, "model": 2.5, "apply": 3.5}})
    stopped = R.run(wr, "hermes-x", repo, seat, stock, launcher, running=lambda: False)
    assert stopped == "STOCKREADER none roster_unreadable", stopped
    after = R.state(S.home(wr), time.time())
    assert after is not None and after[R.STEP_S] == {"pull": 1.5, "model": 2.5, "apply": 3.5}


def _launch_beside(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, listing: str, lead: bool) -> str:
    """A model run of two seconds, watched every tenth of one, with the given processes beside it."""
    monkeypatch.setattr(R, "WATCH_EVERY_S", 0.1)
    real = R.others_running
    monkeypatch.setattr(R, "others_running", lambda home, mine=None: real(home, ps=lambda: listing, mine=mine))
    if lead:
        pid_file = tmp_path / "state" / "monitor" / "lead-x" / "pid"
        pid_file.parent.mkdir(parents=True)
        pid_file.write_text(str(os.getpid()))
    prompt = tmp_path / "prompt.md"
    prompt.write_text("invented")
    return R.launch([sys.executable, "-c", "import time; time.sleep(2)"], prompt, tmp_path / "run.json", tmp_path)[1]


def test_a_second_reader_invocation_never_makes_a_running_pass_yield(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The next hourly invocation, or one by hand, is listed beside the model run in its own process group: the
    run goes on (it would have been stopped and charged its whole budget)."""
    other = os.getpgrp() + 7
    beside = f"{other} /bin/bash /opt/ops/bin/ops-library-keeper\n{other} python -m document_deliverables.library.keeper.stock_keeper reader /w"
    assert _launch_beside(tmp_path, monkeypatch, beside, lead=False) == ""


@pytest.mark.parametrize("beside", ["{o} claude -p x", "{o} /opt/ops/bin/ops-job /opt/ops/bin/claude -p x", ""])
def test_a_lead_or_any_other_claude_still_makes_it_yield(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, beside: str
) -> None:
    listing = beside.format(o=os.getpgrp() + 7) or f"{os.getpgrp() + 7} sleep 1"
    assert _launch_beside(tmp_path, monkeypatch, listing, lead=not beside) == "yielded"


def test_a_killed_passs_pull_folders_go_when_the_next_pass_holds_its_lock(
    world: W.World, monkeypatch: pytest.MonkeyPatch
) -> None:
    repo, wr = _caps(world, monkeypatch, {"first_fill_max_usd": 5}), world.root / "wr"
    left = S.home(wr) / ".pull-files-abc123"
    (left / "raw").mkdir(parents=True)
    (left / "raw" / "Q1.docx").write_bytes(b"invented paper")
    stock, seat = _stock(world, monkeypatch), Seat(world)
    R.run(wr, "hermes-x", repo, seat, stock, _reader(world, stock, {})[0], running=lambda: True)
    assert not left.exists() and not list(S.home(wr).glob(R.PULL_SPOOL))


class _Stopping(_Pulls):
    """A stop raised while the second matter's pull runs (as SIGTERM is raised in the pass's thread)."""

    def __init__(self) -> None:
        super().__init__()
        self.stopping = lambda: False
        self.told: list[bool] = []

    def __call__(self, op: str, args: dict[str, Any]) -> dict[str, Any]:
        if args["matter_id"] == "MX1":
            raise SystemExit(143)
        told = getattr(self.stopping, "__self__", None)  # the pass's stop (library_find._side_by_side), an Event
        assert isinstance(told, threading.Event) and told.wait(10), "the stop was never told to the seat"
        out = super().__call__(op, args)  # every other call in flight waits for the stop, so none begins after it
        self.told.append(self.stopping())
        return out


def test_a_stop_mid_pull_counts_nothing_as_pulled_and_tells_the_seat(
    world: W.World, monkeypatch: pytest.MonkeyPatch
) -> None:
    repo, wr = _caps(world, monkeypatch, {"first_fill_max_usd": 5}), world.root / "wr"
    stock, seat = _stock(world, monkeypatch), _Stopping()
    picks = [{"id": f"P{m}ok", "matter_id": f"MX{m}"} for m in range(6)]
    with pytest.raises(SystemExit):
        F.pull(seat, picks, S.home(wr) / F.CANDIDATES, set(), set(), at_once=2)
    assert seat.stopping() is False  # the seat's own check is put back
    assert len(seat.matters) < 6  # calls not yet begun at the stop are never begun
    with pytest.raises(SystemExit):
        R.run(wr, "hermes-x", repo, _StopAll(world), stock, _reader(world, stock, {})[0], running=lambda: False)
    st = R.state(S.home(wr), time.time())
    assert st is not None and not st.get("tries") and not st.get("seat_errors") and not st.get("judged")
    assert not (S.home(wr) / F.CANDIDATES).exists() and not list(S.home(wr).glob(R.PULL_SPOOL))


class _StopAll(Seat):
    """The test world's seat, whose second pull call is stopped."""

    def __init__(self, world: W.World) -> None:
        super().__init__(world)
        self.calls = 0

    def __call__(self, op: str, args: dict[str, Any]) -> dict[str, Any]:
        if op == "pull_files":
            self.calls += 1
            if self.calls == 2:
                raise SystemExit(143)
        return super().__call__(op, args)


def test_a_seat_built_without_its_init_still_answers_a_failed_call_with_its_error(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """``stopping`` is the class's own default: a seat made by ``__new__`` alone (as tests and the rehearsal door
    make them) reads it before a retry, waits that retry out, and answers the error, never an AttributeError."""
    from document_deliverables.seat.calls import seat_calls as C

    seat = object.__new__(C.RealSeat)
    seat.log = lambda _m: None
    tries: list[int] = []

    def boom() -> dict[str, Any]:
        tries.append(1)
        raise OSError("invented failure")

    seat.op_boom = boom  # type: ignore[attr-defined]
    pauses = iter([0.0, None])
    monkeypatch.setattr(C, "READS", C.READS | {"boom"})  # a read, so its failure asks the wait below
    monkeypatch.setattr(C.Restart, "pause", lambda *_a: next(pauses))
    out = seat("boom", {})
    assert out["ok"] is False and out["error"] and len(tries) == 2
    seat.stopping = lambda: True  # a stopping caller: the retry is not made
    pauses = iter([0.0, None])
    tries.clear()
    assert seat("boom", {})["ok"] is False and len(tries) == 1
