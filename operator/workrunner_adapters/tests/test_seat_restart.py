"""A seat call made while a release restarts the seat (2026-12-14): a scheduled slot claimed in the minute the
seat restarted read its plan three times over 80 s, could not end its row either, and was held for a person
with nothing filed. Every release restarts the seat, so the class is any call any kind makes in that window.

Held here, on a clock stood in (no real sleep): a read, or one of the take's own writes (a repeat is "already
so" on the seat), that never reached the seat is asked again through a restart and the job goes on; past the
wait it fails with an unreachable code, and no sooner. A timeout, a refusal or a crash on the seat is never
waited on that way, and any other write is never repeated. Every fixture is made up."""

from __future__ import annotations

import subprocess
from pathlib import Path
from typing import Any

import pytest

from workrunner_adapters import seat_calls, seat_job
from workrunner_adapters.seat_errors import SeatUnreachable, unreachable
from workrunner_adapters.sitting_end import read_ending

REPO = Path(__file__).resolve().parents[3]
JOB = "01HZZZZZZZZZZZZZZZZZZRESTRT"


class Clock:
    """``time`` for seat_calls: monotonic seconds that move only when slept, or when a try takes ``per_try``."""

    def __init__(self) -> None:
        self.now = 0.0
        self.slept: list[float] = []

    def monotonic(self) -> float:
        return self.now

    def sleep(self, s: float) -> None:
        self.slept.append(s)
        self.now += s


def _seat(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> tuple[seat_calls.RealSeat, Clock]:
    clock = Clock()
    monkeypatch.setattr(seat_calls, "time", clock)
    return seat_calls.RealSeat("hermes-example", REPO, log=lambda _line: None, scratch=tmp_path / "rb"), clock


def _down_until(clock: Clock, up_at: float, answer: dict[str, Any], per_try: float = 0.0) -> Any:
    """An op whose seat is restarting until ``up_at`` seconds: no answer comes back before then."""
    tries: list[float] = []

    def op(**_: Any) -> dict[str, Any]:
        tries.append(clock.now)
        clock.now += per_try
        if clock.now < up_at:
            raise SeatUnreachable("no negotiation plan from the seat now")
        return answer

    op.tries = tries  # type: ignore[attr-defined]
    return op


def test_a_plan_read_while_the_seat_restarts_for_two_minutes_waits_and_the_slot_goes_on(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """The 12-14 case: the seat down two minutes from the claim. Before: three tries 10 s apart, then held."""
    seat, clock = _seat(monkeypatch, tmp_path)
    plan = _down_until(clock, 120, {"ok": True, "documents": []}, per_try=5)
    monkeypatch.setattr(seat, "op_negotiation_plan", plan)
    assert seat("negotiation_plan", {"job": JOB}) == {"ok": True, "documents": []}
    assert len(plan.tries) > seat_calls.READ_TRIES and clock.now < seat_calls.RESTART_WAIT_S


@pytest.mark.parametrize("per_try", [0.0, 40.0])
def test_a_seat_down_past_the_wait_fails_unreachable_and_never_waits_longer(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, per_try: float
) -> None:
    """Bounded: never past RESTART_WAIT_S from the call's start, whether each try fails at once or slowly."""
    seat, clock = _seat(monkeypatch, tmp_path)
    plan = _down_until(clock, 10_000, {"ok": True}, per_try=per_try)
    monkeypatch.setattr(seat, "op_negotiation_plan", plan)
    got = seat("negotiation_plan", {"job": JOB})
    assert unreachable(got["error"]) and got["ok"] is False
    assert len(plan.tries) <= 1 + len(seat_calls.RESTART_PAUSES)
    assert max(plan.tries) < seat_calls.RESTART_WAIT_S  # no try starts after the wait is spent
    assert sum(seat_calls.RESTART_PAUSES) * seat_calls.READ_PAUSE_S >= 180  # a 1-2 minute restart is inside it


def _rooted(answers: list[tuple[int, bytes, bytes]]) -> tuple[Any, list[list[str]]]:
    ran: list[list[str]] = []

    def root(argv: list[str], stdin: bytes = b"") -> subprocess.CompletedProcess[bytes]:
        ran.append(argv)
        code, out, err = answers.pop(0) if answers else (0, b'{"ok": true}\n', b"")
        return subprocess.CompletedProcess(argv, code, out, err)

    return root, ran


@pytest.mark.parametrize("op", ["negotiation_end", "chron_release", "demand_take"])
def test_a_take_write_that_never_reached_the_seat_is_sent_again_through_the_restart(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, op: str
) -> None:
    """The slot's own end write failed the same minute on 12-14 (``could_not_end``). The take's writes are
    "already so" when repeated, so one with no answer at all (the ssh connection failing) is sent again;
    chron and demand are lanes the fix was not built from."""
    seat, _clock = _seat(monkeypatch, tmp_path)
    root, ran = _rooted([(1, b"", b"Error: machine is starting\n")] * 3)
    monkeypatch.setattr(seat, "_root", root)
    args = {"job": JOB, "code": "plan_x", "cents": 0} if op.endswith("_end") else {"job": JOB}
    assert seat(op, args)["ok"] and len(ran) == 4


@pytest.mark.parametrize(
    ("code", "out", "err", "error"),
    [
        (2, b'{"ok": false, "refused": "only a waiting job"}\n', b"", "end_refused"),  # the seat saying no
        (1, b"", b"Traceback (most recent call last):\n  ...\n", "end_exit_1"),  # the command crashed there
        (4, b"", b"", None),  # already so: ok
    ],
)
def test_a_seat_that_answered_is_never_waited_on_as_a_restart(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, code: int, out: bytes, err: bytes, error: str | None
) -> None:
    seat, clock = _seat(monkeypatch, tmp_path)
    root, ran = _rooted([(code, out, err)])
    monkeypatch.setattr(seat, "_root", root)
    got = seat("negotiation_end", {"job": JOB, "code": "plan_x", "cents": 0})
    assert got.get("error") == error and len(ran) == 1 and clock.slept == []
    assert not unreachable(got.get("error"))


def test_any_other_write_is_never_repeated_even_when_it_never_reached_the_seat(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """The writer's confirm may have entered rows and emailed the firm: asked once, as before."""
    seat, clock = _seat(monkeypatch, tmp_path)
    tries: list[int] = []

    def enter(**_: Any) -> dict[str, Any]:
        tries.append(1)
        raise SeatUnreachable("no answer from the seat")

    monkeypatch.setattr(seat, "op_negotiation_enter", enter)
    got = seat("negotiation_enter", {"job": JOB, "record": {}, "confirm": "d" * 64, "plan": "p" * 64})
    assert unreachable(got["error"]) and tries == [1] and clock.slept == []


def test_a_timed_out_read_keeps_its_three_tries_and_is_not_a_restart(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    seat, clock = _seat(monkeypatch, tmp_path)
    tries: list[int] = []

    def slow(**_: Any) -> dict[str, Any]:
        tries.append(1)
        raise subprocess.TimeoutExpired("fly", 900)

    monkeypatch.setattr(seat, "op_negotiation_plan", slow)
    assert seat("negotiation_plan", {"job": JOB}) == {"ok": False, "error": "timeout_expired"}
    assert len(tries) == seat_calls.READ_TRIES and not unreachable("timeout_expired")


TIMEOUT = subprocess.TimeoutExpired("fly", 900)
UNREACHED = SeatUnreachable("no answer from the seat")


def _scripted(clock: Clock, steps: list[tuple[float, BaseException | None]]) -> Any:
    """An op whose tries go as ``steps`` say, in turn: each takes its seconds, then raises its failure or
    answers ok (None). Past the script it answers ok."""
    tries: list[float] = []

    def op(**_: Any) -> dict[str, Any]:
        tries.append(clock.now)
        took, failure = steps[len(tries) - 1] if len(tries) <= len(steps) else (0.0, None)
        clock.now += took
        if failure is not None:
            raise failure
        return {"ok": True}

    op.tries = tries  # type: ignore[attr-defined]
    return op


@pytest.mark.parametrize(("op", "method"), [("negotiation_plan", "op_negotiation_plan"),
                                            ("demand_inputs", "op_demand_inputs"),
                                            ("pull_matter", "op_pull_matter")])  # fmt: skip
def test_a_read_in_flight_when_the_seat_restarts_times_out_and_is_read_again_once_the_seat_is_back(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, op: str, method: str
) -> None:
    """2026-12-14, live: a plan read in flight when the seat restarted for a release timed out, the next try met
    the seat restarting, and a timeout then (the seat coming up) ended the call: the slot was lost. A timeout
    that follows a try that reached nothing joins the restart wait; the read answers once the seat is back.
    A demand's inputs and a drafting job's matter pull are the variations."""
    seat, _clock = _seat(monkeypatch, tmp_path)
    script = _scripted(_clock, [(900, TIMEOUT), (5, UNREACHED), (40, TIMEOUT), (5, UNREACHED)])
    monkeypatch.setattr(seat, method, script)
    assert seat(op, {"job": JOB}) == {"ok": True} and len(script.tries) == 5


def test_the_live_sequence_two_timeouts_then_the_seat_restarting_is_waited_out(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """The exact order seen: timed out, timed out, unreachable. Before: given up on the third try."""
    seat, clock = _seat(monkeypatch, tmp_path)
    script = _scripted(clock, [(900, TIMEOUT), (900, TIMEOUT), (5, UNREACHED), (5, UNREACHED), (5, UNREACHED)])
    monkeypatch.setattr(seat, "op_negotiation_plan", script)
    assert seat("negotiation_plan", {"job": JOB}) == {"ok": True} and len(script.tries) == 6


def test_a_timeout_joining_the_restart_wait_is_still_bounded_by_it(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    seat, clock = _seat(monkeypatch, tmp_path)
    script = _scripted(clock, [(5, UNREACHED)] + [(900, TIMEOUT)] * 9)
    monkeypatch.setattr(seat, "op_negotiation_plan", script)
    assert seat("negotiation_plan", {"job": JOB}) == {"ok": False, "error": "timeout_expired"}
    assert len(script.tries) == seat_calls.READ_TRIES  # the wait spent: only the tries a read always had


def test_a_take_write_that_timed_out_after_the_seat_restarted_is_never_sent_again(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """Reads only: a write that timed out may have run on the seat, restart or not."""
    seat, clock = _seat(monkeypatch, tmp_path)
    script = _scripted(clock, [(5, UNREACHED), (40, TIMEOUT)])
    monkeypatch.setattr(seat, "op_negotiation_end", script)
    assert seat("negotiation_end", {"job": JOB}) == {"ok": False, "error": "timeout_expired"}
    assert len(script.tries) == 2


class DraftingSeat:
    """A drafting job's seat, stood in: the attorney read answers ``attorney``; every op kept."""

    def __init__(self, attorney: dict[str, Any]) -> None:
        self.attorney, self.ops = attorney, []  # type: ignore[var-annotated]

    def __call__(self, op: str, args: dict[str, Any]) -> dict[str, Any]:
        self.ops.append(op)
        return self.attorney if op == "matter_attorney" else {"ok": True}


@pytest.mark.parametrize(
    ("attorney", "error"),
    [
        ({"ok": False, "error": "seat_unreachable:no_answer_from_the_seat"}, "continue:inputs_seat_unreachable_no_answer_from_the_seat"),
        ({"ok": False, "error": "connection_refused_error"}, "continue:inputs_connection_refused_error"),
        ({"ok": False, "error": "refused"}, "inputs_not_pulled"),  # the seat saying no: unchanged, held
    ],
)  # fmt: skip
def test_a_drafting_job_whose_inputs_could_not_reach_the_seat_waits_and_is_never_held(
    tmp_path: Path, attorney: dict[str, Any], error: str
) -> None:
    """The variation: a document kind (drafting), not the negotiation slot the fix was built from. A read
    that could not reach the seat after the restart wait ends ``continue:`` (offered again, nothing mailed,
    held only on the third time running), as a timed-out read already did; any other failure is held."""
    seat = DraftingSeat(attorney)
    job = {"job_id": JOB, "matter_id": "m-1", "document_class": "memo", "request_text": "A memo."}
    laid = seat_job.lay_out(seat, job, tmp_path / "inputs")
    assert laid["ok"] is False and laid["error"] == error and seat.ops == ["matter_attorney"]


def test_read_ending_waits_only_on_a_seat_out_of_reach() -> None:
    assert read_ending("plan", "seat_unreachable:no_plan") == "continue:plan_seat_unreachable_no_plan"
    assert read_ending("plan", "seat_error:list_returned_no_payload").startswith("continue:")
    assert read_ending("plan", "refused:no_envelope") == "plan_refused:no_envelope"
    assert read_ending("plan", "dry_read_unknown") == "plan_dry_read_unknown"
