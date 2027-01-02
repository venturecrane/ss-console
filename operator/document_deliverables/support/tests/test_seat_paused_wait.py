"""The client pauses the Operator after a run is offered to the firm's workspace: before the seat gives it, or between
its take and its writes. The run's program waits, for as long as the pause lasts, and goes on once after the resume.

The program is the real one (seat_task ``run_task``, the real kinds of work, RealSeat and its answers read as they come);
only the seat's commands are stood in, on a clock that moves when slept. Every value is made up."""

from __future__ import annotations

import fcntl
import json
import subprocess
from contextlib import contextmanager
from pathlib import Path
from typing import Any

import pytest

from document_deliverables.support import litigation_sitting, sitting
from document_deliverables.coordinator import seat_task
from document_deliverables.seat.calls import seat_calls, seat_negotiation, seat_take
from document_deliverables.seat.calls.seat_errors import call_seconds_left, set_call_deadline
from document_deliverables.support.tests.test_negotiation_sitting import ENVELOPE, TASK, PLAN, Readers

REPO = Path(__file__).resolve().parents[4]
PAUSED = {"ok": False, "error": "refused", "why": "the Operator is paused on this seat", "code": "seat_paused"}
#: A weekend, well past the wall of any one run (seat_task ``WALL_S``).
WEEKEND = 60 * 3600.0
DIGESTS = {"digest": "d" * 64, "plan": "p" * 64}


class Clock:
    def __init__(self) -> None:
        self.now, self.at_nap = 0.0, lambda: None

    def monotonic(self) -> float:
        return self.now

    def time(self) -> float:
        return self.now

    def sleep(self, s: float) -> None:
        self.at_nap()
        self.now += s


@pytest.fixture(autouse=True)
def clock(monkeypatch: pytest.MonkeyPatch) -> Clock:
    made = Clock()
    from document_deliverables.seat.wire import seat_bound
    from document_deliverables.seat.calls import seat_errors

    for module in (
        seat_take,
        seat_calls,
        seat_negotiation,
        seat_errors,
        seat_bound,
        litigation_sitting,
        seat_task,
        sitting,
    ):
        monkeypatch.setattr(module, "time", made)
    monkeypatch.setattr(seat_take, "_waited", [0.0])
    monkeypatch.setattr(seat_task, "STARTED", 0.0)
    monkeypatch.setenv(seat_take.OWN_PROGRAM, "a-row negotiation-1")  # the Coordinator started it
    monkeypatch.setenv(seat_bound.CALL_DEADLINE_ENV, "0")
    set_call_deadline(seat_task.WALL_S - seat_task.DELIVER_MARGIN_S)
    return made


class Firm:
    """The seat's own commands: paused over each span of ``paused``, unreachable over each of ``down``."""

    def __init__(self, clock: Clock, *paused: tuple[float, float], down: tuple[tuple[float, float], ...] = ()) -> None:
        self.clock, self.paused, self.down = clock, paused, down
        self.ran: list[str] = []
        self.taken = self.entered = 0
        self.held = False  # whether a record lies on the seat now
        self.took_s = 0.0

    def on(self, spans: Any) -> bool:
        return any(a <= self.clock.now < b for a, b in spans)

    def root(self, argv: list[str], stdin: bytes = b"", timeout_s: int = 0) -> subprocess.CompletedProcess[bytes]:
        self.clock.now += 5
        module, verb = argv[argv.index("-m") + 1], argv[argv.index("-m") + 2]
        what = verb if module.endswith("workspace_task") else module.rsplit(".", 1)[1]
        what += ":confirm" if "--confirm" in argv else ""
        self.ran.append(what)
        if self.on(self.down):
            return subprocess.CompletedProcess(argv, 255, b"", b"the connection was closed")
        code, said = self.answer(what)
        return subprocess.CompletedProcess(argv, code, json.dumps(said).encode(), b"")

    def answer(self, what: str) -> tuple[int, dict[str, Any]]:
        if what == "take":
            if self.on(self.paused):
                return 2, PAUSED
            self.taken += 1
            self.clock.now += self.took_s
            return (0, {"ok": True}) if self.taken == 1 else (4, {"ok": True, "already": True})
        if what == "plan_by_workspace":
            return 0, {**PLAN, "documents": PLAN["documents"][:1]}
        if what == "enter_by_workspace":
            return 0, {"ok": True, **DIGESTS, "outcomes": []}
        if what == "enter_by_workspace:confirm":
            if self.on(self.paused):
                return 3, {"ok": False, "retry": True, "code": "seat_paused", "reason": "paused"}
            self.entered += 1
            return 0, {"ok": True, **({"already": True} if self.entered > 1 else {})}
        return 0, {"ok": True}

    @contextmanager
    def placed(self, path: str, data: bytes) -> Any:
        self.held = True
        yield True
        self.held = False


def real(monkeypatch: pytest.MonkeyPatch, tmp: Path, firm: Firm) -> seat_calls.RealSeat:
    seat = seat_calls.RealSeat("hermes-example", REPO, log=lambda _line: None, scratch=tmp / "rb")
    monkeypatch.setattr(seat, "_root", firm.root)
    monkeypatch.setattr(seat, "_placed", firm.placed)
    monkeypatch.setattr(seat, "_read_file", lambda path: json.dumps(ENVELOPE).encode() if "nego" in path else None)
    return seat


def run(tmp: Path, seat: Any) -> str:
    readers = Readers({1: {}, 2: {}, 3: {}})
    return seat_task.run_task(TASK, home_root=tmp / "home", seat=seat, make_worker=lambda: readers, cap_usd=50.0)


@pytest.mark.parametrize("until", [600.0, WEEKEND])
def test_a_slot_paused_between_its_offer_and_its_take_is_taken_and_entered_once_after(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, clock: Clock, until: float
) -> None:
    """FALSIFIER: read the pause as a refusal, and the program ends ``take_...`` to be started again."""
    firm = Firm(clock, (0.0, until))
    assert run(tmp_path, real(monkeypatch, tmp_path, firm)) == "delivered"
    assert (firm.taken, firm.entered) == (1, 1) and clock.now >= until
    assert set(firm.ran[: firm.ran.index("plan_by_workspace")]) == {"take"}  # nothing read or spent before the resume


@pytest.mark.parametrize("until", [600.0, WEEKEND])
def test_a_slot_paused_between_its_take_and_its_confirm_is_entered_once_after(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, clock: Clock, until: float
) -> None:
    firm = Firm(clock, (12.0, until))  # the take is asked first, before the pause
    lying: list[bool] = []
    clock.at_nap = lambda: lying.append(firm.held)
    assert run(tmp_path, real(monkeypatch, tmp_path, firm)) == "delivered"
    assert (firm.taken, firm.entered) == (1, 1) and clock.now >= until
    assert lying and not any(lying)  # the record never lies on the seat while the program waits
    assert not [w for w in firm.ran if w == "end"]


def test_the_time_waited_is_no_part_of_the_tasks_own_time(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, clock: Clock
) -> None:
    left = call_seconds_left()
    seat = real(monkeypatch, tmp_path, Firm(clock, (0.0, WEEKEND)))
    assert seat("negotiation_take", {"task": TASK})["ok"]
    assert left - 10 <= call_seconds_left() <= left
    assert sitting.pause_time(None) - clock.now >= seat_task.WALL_S - sitting.PAUSE_BEFORE_S - 10


def test_a_seat_that_restarts_or_drops_a_call_during_a_pause_ends_no_wait(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, clock: Clock
) -> None:
    firm = Firm(clock, (0.0, WEEKEND), down=((3600.0, 4500.0), (40_000.0, 41_000.0)))
    assert real(monkeypatch, tmp_path, firm)("negotiation_take", {"task": TASK})["ok"]
    assert firm.taken == 1 and clock.now >= WEEKEND


def test_a_seat_that_never_comes_back_ends_the_wait(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, clock: Clock
) -> None:
    firm = Firm(clock, (0.0, 600.0), down=((600.0, float("inf")),))
    got = real(monkeypatch, tmp_path, firm)("negotiation_take", {"task": TASK})
    assert got == {"ok": False, "error": got["error"]} and got["error"].startswith("seat_unreachable")
    assert clock.now < 6 * 3600


@pytest.mark.parametrize(
    ("said", "error"),
    [((2, {"ok": False, "error": "refused", "why": "held"}), "take_refused"),
     ((2, {**PAUSED, "code": "another_code"}), "take_refused"), ((1, {"ok": False}), "take_exit_1")],
)  # fmt: skip
def test_only_a_pause_is_waited_on(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, clock: Clock, said: Any, error: str
) -> None:
    firm = Firm(clock)
    firm.answer = lambda _what: said  # type: ignore[method-assign]
    assert real(monkeypatch, tmp_path, firm)("negotiation_take", {"task": TASK}) == {"ok": False, "error": error}
    assert firm.ran == ["take"]


def test_a_task_under_a_claims_wall_waits_only_inside_it(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, clock: Clock
) -> None:
    """The wall is the claim's (bin/ops-coordinator-run), which no program can move: it ends itself before it."""
    monkeypatch.delenv(seat_take.OWN_PROGRAM)
    got = real(monkeypatch, tmp_path, Firm(clock, (0.0, WEEKEND)))("chron_take", {"task": TASK})
    assert got["error"] == "take_seat_paused" and 0 < clock.now <= seat_task.WALL_S - seat_task.DELIVER_MARGIN_S


def test_while_a_litigation_run_waits_the_work_kinds_lock_is_free(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, clock: Clock
) -> None:
    """FALSIFIER: wait inside ``alone``, and a list a request asked for cannot be built until the resume."""
    firm, home = Firm(clock, (0.0, WEEKEND)), tmp_path / "home" / TASK
    naps: list[None] = []

    def lock_is_free() -> None:
        with (litigation_sitting.data_root(home) / "lock").open("a") as lock:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        naps.append(None)

    clock.at_nap = lock_is_free
    sat: list[float] = []
    monkeypatch.setattr(litigation_sitting, "_sit", lambda *_a: sat.append(clock.now) or "delivered")
    end = litigation_sitting.run_litigation(
        TASK, home=home, seat=real(monkeypatch, tmp_path, firm), make_worker=lambda: None, cap_usd=1.0, envelope={}  # type: ignore[arg-type,return-value]
    )  # fmt: skip
    assert end == "delivered" and firm.taken == len(sat) == 1 and sat[0] >= WEEKEND and naps
