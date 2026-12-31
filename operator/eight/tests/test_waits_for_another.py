"""A request that needs papers an earlier open one is still making is planned once that one has ended, from the file as it
left it. Every value is invented."""

from __future__ import annotations

from collections.abc import Callable

import pytest

from bin.lib import work_health_workspace_eight as hourly
from eight import coordinator, record
from eight.tests.plumbing.fake_seat import ROW
from eight.tests.stand import Stand
from eight.tests.stand import stand as own

__all__ = ["own"]  # the fixture
LOOK = list[Callable[[], None]]()
EARLIER, LATER = "00" + "Z" * 24, "01" + "Z" * 24


def go(own: Stand, other: str, ends_after: int = 3) -> tuple[str, int]:
    """The request run with ``other`` open beside it until so many waits; how it ended, and how often it waited."""
    task = own.home / "inbox" / f"task-monitor-20260105T090000-{other}.md"
    task.write_text("Another request.\n")
    slept = list[float]()

    def sleep(seconds: float) -> None:
        for seen in LOOK:
            seen()
        slept.append(seconds)
        if len(slept) == ends_after:
            task.rename(task.with_name(f"closed-{other}.md"))

    rec = own.rec
    assert rec.take()
    how = coordinator.Coordinator(rec, own.seat, sleep=sleep).run()
    rec.drop()
    return how, len(slept)


def test_it_is_planned_afresh_once_the_earlier_one_has_ended(own: Stand) -> None:
    own.does["lead"] = lambda: f"It replaces the paper this one starts from.\nLEAD: AFTER {EARLIER}"
    own.does["worker"] = lambda: own.back("answer", "Four.")
    assert go(own, EARLIER) == ("filed", 3)
    assert [step for step, _ in own.ran][:3] == ["lead", "lead after", "worker"]
    assert "LEAD: AFTER" not in own.ran[2][1]  # the Worker is given the plan made after the wait


def test_the_seat_and_the_hourly_check_hear_of_it_while_it_waits(own: Stand, monkeypatch: pytest.MonkeyPatch) -> None:
    """The seat ends a request nobody reads, and the hourly check tells SMD of one that has not moved."""
    own.does["lead"] = lambda: f"LEAD: AFTER {EARLIER}"
    own.does["worker"] = lambda: own.back("answer", "Four.")
    seen = list[tuple[float, int]]()

    def look() -> None:
        reading = hourly.parse("\n".join(record.listed(own.place)))
        assert reading and not hourly.gap(reading)
        seen.append((own.rec.state["at"], len([c for c in own.seat.calls if c.op == "handover_row"])))

    monkeypatch.setitem(globals(), "LOOK", [look])
    assert go(own, EARLIER, 12) == ("filed", 12)
    assert seen[8] == seen[0] and seen[11][0] > seen[8][0] and seen[11][1] > seen[8][1]


def test_one_that_came_later_is_never_waited_for(own: Stand) -> None:
    """FALSIFIER: wait for it too, and two requests can wait for each other for ever."""
    assert EARLIER < ROW < LATER
    own.does["lead"] = lambda: f"LEAD: AFTER {LATER}"
    own.does["worker"] = lambda: own.back("answer", "Four.")
    assert go(own, LATER) == ("filed", 0)


def test_a_lead_that_names_the_same_ended_one_again_is_the_supervisors(own: Stand) -> None:
    own.does["lead"] = own.does["lead after"] = lambda: f"LEAD: AFTER {EARLIER}"
    assert go(own, EARLIER) == ("stopped:waits_for_an_ended_request", 3)
