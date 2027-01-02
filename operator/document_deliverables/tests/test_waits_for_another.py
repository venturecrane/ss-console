"""A request that needs papers an earlier open one is still making is planned once that one has ended, from the file as it
left it. Every value is invented."""

from __future__ import annotations

from collections.abc import Callable

import pytest

from bin.lib import work_health_workspace_eight as hourly
from document_deliverables import record
from document_deliverables.coordinator import coordinator
from document_deliverables.matter_file import files
from document_deliverables.tests.plumbing.fake_seat import MATTER, ROW
from document_deliverables.tests.stand import Stand
from document_deliverables.tests.stand import stand as own
from document_deliverables.tests.test_strip import word

__all__ = ["own"]  # the fixture
LOOK = list[Callable[[], None]]()
EARLIER, LATER = "00" + "Z" * 24, "01" + "Z" * 24


def go(own: Stand, other: str, ends_after: int = 3, how_it_ends: str = "filed") -> tuple[str, int]:
    """The request run with ``other`` open beside it until so many waits; how it ended, and how often it waited."""
    task = own.home / "inbox" / f"task-monitor-20260105T090000-{other}.md"
    task.write_text("Another request.\n")
    slept = list[float]()

    def sleep(seconds: float) -> None:
        for seen in LOOK:
            seen()
        slept.append(seconds)
        if len(slept) == ends_after:
            record.Record(own.place, other).save(ended=how_it_ends)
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


def test_what_was_fetched_before_the_wait_is_not_used_after_it(own: Stand) -> None:
    """FALSIFIER: keep the copies, and the paper is made from the words the earlier request was replacing, or its save is
    refused as begun from an older copy."""
    own.seat.rows[ROW]["matter_id"] = MATTER
    fid = own.seat.add_file("Paper.docx", word("The old words."))

    def looks() -> str:
        own.fetch(fid)
        own.seat.matters[MATTER]["files"][fid].update(data=word("The new words."), version=2)
        return f"LEAD: AFTER {EARLIER}"

    left = list[object]()
    own.does["lead"], own.does["lead after"] = looks, lambda: left.append(files.fetched(own.row_home, fid))
    own.revises("worker", fid)
    assert go(own, EARLIER) == ("filed", 3)
    assert left == [None] and own.steps() == ["lead", "lead after", "worker", "checker"]


def test_one_whose_earlier_request_went_to_smd_goes_there_too(own: Stand) -> None:
    """FALSIFIER: go on, and it is made from papers a person has yet to put right, with nobody told."""
    own.does["lead"] = lambda: f"LEAD: AFTER {EARLIER}"
    assert go(own, EARLIER, how_it_ends="person:still_wrong") == ("person:waits_for_smd", 3)
    assert EARLIER in own.told() and not own.seat.replies


def test_an_email_that_comes_during_the_work_can_make_it_wait(own: Stand) -> None:
    """What is made by then is kept: it is held to the copy it was begun from."""
    own.does["worker"] = lambda: (own.back("answer", "Four."), own.mail("And one more."))[0]
    own.does["lead again"] = lambda: f"LEAD: AFTER {EARLIER}"
    own.does["worker again"] = lambda: own.back("answer", "Five.")
    assert go(own, EARLIER) == ("filed", 3)
    assert own.steps() == [
        "lead",
        "worker",
        "checker",
        "lead again",
        "lead again after",
        "worker again",
        "checker again",
    ]
