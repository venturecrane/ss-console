"""A seat read is seen and goes on: its progress lines reach the workspace's log whether it answered or was
stopped at its bound, and a negotiation plan read that stopped on its own budget is asked again at once while
it keeps more.

The incident (2026-12-14): the negotiation plan read ran past its 870 s bound three tries in a row, each try
from nothing, and the seat's stderr (where the time went) was dropped with the timeout. Each test was seen
failing with its guard switched off. Made-up apps, tasks and words only; the sentinel stands for a client's
words.
"""

from __future__ import annotations

import json
import shlex
import subprocess
from pathlib import Path
from typing import Any

import pytest

from document_deliverables.seat.wire import seat_bound
from tasks.negotiation import plan_budget

from document_deliverables.seat.calls import seat_calls, seat_errors, seat_negotiation

REPO = Path(__file__).resolve().parents[4]
SENTINEL = "ZEBRAQUILL"
STDERR = (
    "progress start budget_s=540 kept_before=0 kept=0 rl_sleeps=0 rl_s=0 s=0\n"
    f"negotiation: a matter could not be looked at ({SENTINEL})\n"
    f"fetched {SENTINEL} Offer letter.pdf\n"
    "progress listing n=25 of=212 skipped=0 kept=25 rl_sleeps=4 rl_s=31.5 s=200.2\n"
    f"progress listing n=50 of=212 title={SENTINEL}\n"
    "progress spent at=2 kept=61 rl_sleeps=9 rl_s=88 s=541\n"
).encode()


def _seat(log: list[str]) -> seat_calls.RealSeat:
    return seat_calls.RealSeat("hermes-example", REPO, log=log.append)


def _remote(argv: list[str]) -> list[str]:
    return shlex.split(argv[argv.index("-C") + 1])


def test_only_progress_lines_are_kept_and_never_a_clients_words() -> None:
    got = seat_errors.progress_lines(STDERR)
    assert got == [
        "progress start budget_s=540 kept_before=0 kept=0 rl_sleeps=0 rl_s=0 s=0",
        "progress listing n=25 of=212 skipped=0 kept=25 rl_sleeps=4 rl_s=31.5 s=200.2",
        "progress spent at=2 kept=61 rl_sleeps=9 rl_s=88 s=541",
    ]
    assert seat_errors.progress_lines(None) == [] and seat_errors.progress_lines(b"") == []


@pytest.mark.parametrize(
    "line",
    [
        "progress smith jones=1",
        "progress listing smith=1",
        "progress listing n=1 jones=2",
        "progress listing n=one",
        f"progress done n=1 {SENTINEL.lower()}=3",
    ],
)
def test_a_line_with_a_word_not_listed_is_dropped(line: str) -> None:
    """Review of #4645: "any lowercase word" passed ``progress smith jones=1``. Only the listed phases and
    fields pass (records_contract/progress_lines.py)."""
    assert seat_errors.progress_lines(line + "\nprogress done n=1\n") == ["progress done n=1"]


def test_the_seats_line_shape_is_the_one_the_workspace_logs() -> None:
    """The seat's ``Pace.line`` and the workspace's filter agree (one shape in two places)."""
    lines: list[str] = []
    pace = plan_budget.Pace(540, kept=lambda: 3, clock=lambda: 12.25, emit=lines.append)
    pace.line("listing", n=25, of=212, skipped=0)
    pace.line("docs", k=3, of=20)
    assert lines and seat_errors.progress_lines("\n".join(lines)) == lines, lines
    assert seat_negotiation.BUDGET_ENV == plan_budget.BUDGET_ENV


@pytest.mark.parametrize("rc", [seat_bound.TIMED_OUT, seat_bound.KILLED, 0])
def test_progress_reaches_the_log_on_an_answer_and_on_a_command_stopped_at_its_bound(monkeypatch: Any, rc: int) -> None:
    monkeypatch.setattr(
        seat_calls.subprocess, "run", lambda argv, **_kw: subprocess.CompletedProcess(argv, rc, b"", STDERR)
    )
    log: list[str] = []
    seat = _seat(log)
    if rc:
        with pytest.raises(subprocess.TimeoutExpired):
            seat._root(["true"])
    else:
        seat._root(["true"])
    shown = [ln for ln in log if ln.startswith("seat progress: ")]
    assert len(shown) == 3 and shown[-1].endswith("progress spent at=2 kept=61 rl_sleeps=9 rl_s=88 s=541")
    assert all(SENTINEL not in ln for ln in log)


def test_progress_reaches_the_log_when_the_local_wait_runs_out(monkeypatch: Any) -> None:
    def run(argv: list[str], **kw: Any) -> subprocess.CompletedProcess[bytes]:
        raise subprocess.TimeoutExpired(argv, kw["timeout"], output=b"", stderr=STDERR)

    monkeypatch.setattr(seat_calls.subprocess, "run", run)
    log: list[str] = []
    with pytest.raises(subprocess.TimeoutExpired):
        _seat(log)._root(["true"])
    assert sum(ln.startswith("seat progress: ") for ln in log) == 3
    assert all(SENTINEL not in ln for ln in log)


def _answers(seq: list[tuple[int, dict[str, Any]]], seen: list[list[str]]):
    it = iter(seq)

    def run(argv: list[str], **_kw: Any) -> subprocess.CompletedProcess[bytes]:
        seen.append(_remote(argv))
        rc, body = next(it)
        return subprocess.CompletedProcess(argv, rc, (json.dumps(body) + "\n").encode(), b"")

    return run


def test_a_plan_read_that_spent_its_budget_is_asked_again_at_once_while_it_keeps_more(monkeypatch: Any) -> None:
    seen: list[list[str]] = []
    resume = {"ok": False, "retry": True, "resume": True, "phase": "listing"}
    seq = [(3, {**resume, "kept": 40}), (3, {**resume, "kept": 90}), (0, {"ok": True, "planned": ["f1"]})]
    monkeypatch.setattr(seat_calls.subprocess, "run", _answers(seq, seen))

    def no_pause(_s: float) -> None:
        raise AssertionError("a read that kept more is asked again at once, never after a pause")

    monkeypatch.setattr(seat_calls.time, "sleep", no_pause)
    log: list[str] = []
    got = _seat(log)("negotiation_plan", {"task": "01JOBEXAMPLE"})
    assert got["ok"] is True and got["planned"] == ["f1"]
    assert len(seen) == 3 and sum("reads kept, resumed" in ln for ln in log) == 2
    budget = seat_negotiation.plan_budget_s(seat_calls.TIMEOUT_S)
    bound = int(seat_bound.timeout_words(seat_calls.TIMEOUT_S)[2])
    assert 0 < budget < bound and budget + min(plan_budget.RESERVE_MAX_S, budget * plan_budget.RESERVE_SHARE) < bound
    for words in seen:
        # The budget is an ``env`` assignment ahead of the read (others, such as the writer's name, may sit beside it).
        i = words.index(f"{seat_negotiation.BUDGET_ENV}={budget}")
        assert "env" in words[1:i] and "-m" in words[i + 1 :]


def test_a_plan_read_that_kept_nothing_more_is_not_asked_again_in_the_loop(monkeypatch: Any) -> None:
    seen: list[list[str]] = []
    resume = {"ok": False, "retry": True, "resume": True, "phase": "docs"}
    seq = [(3, {**resume, "kept": 40}), (3, {**resume, "kept": 40})] * 4
    monkeypatch.setattr(seat_calls.subprocess, "run", _answers(seq, seen))
    monkeypatch.setattr(seat_calls, "READ_PAUSE_S", 0.0)
    monkeypatch.setattr(seat_errors, "RESTART_PAUSES", ())
    got = _seat([])("negotiation_plan", {"task": "01JOBEXAMPLE"})
    assert got["ok"] is False and len(seen) == 2 * seat_errors.READ_TRIES  # two tries a call, as many calls as before


def test_a_hold_and_check_or_dry_read_carries_no_budget() -> None:
    layout = {"TASKS_PYTHON": "/py"}
    for argv in (
        seat_negotiation.plan_argv(layout, "j", held=True),
        seat_negotiation.plan_argv(layout, "j", files=["a"]),
        seat_negotiation.plan_argv(layout, "j", dry=True),
    ):
        assert argv[0] == "/py" and not any(seat_negotiation.BUDGET_ENV in w for w in argv)
