"""What the save would refuse of a hand-back is found by the save's own look before the Checker starts, and goes back to
the Worker once. Every value is invented."""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest

from document_deliverables.delivery import attach
from document_deliverables.coordinator import coordinator
from document_deliverables.coordinator.finish import Route
from document_deliverables.tests.plumbing.fake_seat import BEFORE, Killed
from document_deliverables.tests.stand import Stand
from document_deliverables.tests.stand import stand as own

__all__ = ["own"]  # the fixture
ONCE = ["lead", "worker", "worker back", "checker"]


def hands(own: Stand, name: str, **said: Any) -> Callable[[], None]:
    def works() -> None:
        path = Path(own.work()).with_name(name)
        path.write_bytes(b"%PDF- an invented paper")
        own.back("new_document", "It is there.", {"path": str(path), **said})

    return works


@pytest.mark.parametrize("name", ["Hours.csv", "Order of service.pdf", "Plan.png", "Read me"])
@pytest.mark.parametrize("folder", [{}, {"folder_name": ""}, {"folder_name": " / "}], ids=["none", "empty", "slash"])
def test_a_paper_of_any_kind_that_names_no_folder_goes_back_before_the_checker(
    own: Stand, name: str, folder: dict[str, str]
) -> None:
    """FALSIFIER: leave it to the save, and the Checker reads it, then the fix, then the Checker again."""
    own.does["worker"], own.does["worker back"] = hands(own, name, **folder), hands(own, name, folder_name="Work")
    assert own.go() == "filed" and own.steps() == ONCE and own.sent().count("send_file") == 1
    assert f"WRONG: not saved: {name} names no folder: give its folder_name." in own.given("worker back")


def test_it_is_the_saves_own_look_and_the_same_words(own: Stand) -> None:
    """One function: a rule given to the save is a rule before the Checker, with nothing written twice."""
    own.patch.setattr(attach, "readied", lambda _h, _s, _r, _g, wrong: wrong.append("an invented new rule."))
    own.makes()
    assert own.smds() == "not_ready_to_save"
    assert own.steps() == [*ONCE, "fix refused", "confirm refused"], "once here, and once more as before"
    assert "WRONG: not saved: an invented new rule." in own.given("worker back")
    assert "WRONG: not saved: an invented new rule." in own.given("fix refused")


def test_work_that_can_be_saved_goes_straight_to_the_checker(own: Stand) -> None:
    own.makes()
    assert own.go() == "filed" and own.steps() == ["lead", "worker", "checker"] and own.sent().count("send_file") == 1
    assert not list((own.row_home / "staged" / "look").glob("*.json")), "a look keeps no plan"


@pytest.mark.parametrize("again", [False, True], ids=["first", "a later email"])
def test_the_look_waits_for_a_run_that_is_still_writing_the_paper(own: Stand, again: bool) -> None:
    """FALSIFIER: look as soon as the Worker hands back, and it is sent again for a paper the run is just finishing."""
    paper, going = Path(own.work()).with_name("Totals.csv"), list[bool]()

    def early() -> None:
        paper.unlink(missing_ok=True)
        going.extend([True, True])
        own.back("new_document", "It is there.", {"path": str(paper), "folder_name": "Work"})

    def awaited(_home: Path, _settings: dict[str, Any]) -> bool:
        if going and going.pop() and not going:
            paper.write_bytes(b"a,b")  # the run ends
        return bool(going)

    own.patch.setattr(coordinator.ready_made, "awaited", awaited)
    own.does["worker"] = early
    if again:
        own.does["worker again"] = early
        own.does["checker"] = lambda: own.mail("One thing more.", "2026-01-05T12:30:00.000Z")
    assert own.go() == "filed"
    assert not [s for s in own.steps() if s.startswith("worker back")], own.steps()


def test_a_look_that_cannot_be_had_stops_nothing(own: Stand) -> None:
    own.makes()
    look = Route.unfit

    def broken(self: Route) -> str:
        own.seat.fail(BEFORE, "seat_unreachable", "handover_row")
        return look(self)

    own.patch.setattr(Route, "unfit", broken)
    assert own.go() == "filed" and own.steps() == ["lead", "worker", "checker"]


def test_after_the_checker_has_read_it_nothing_goes_back_this_way(own: Stand) -> None:
    """Begun again after a kill, the work is past this look: what the save finds then goes back as it did."""
    own.makes()
    own.does["checker"] = hands(own, "Hours.csv")
    own.does["fix refused"] = hands(own, "Hours.csv", folder_name="Work")
    finish, kills = Route.finish, [Killed()]

    def killed_once(self: Route) -> str:
        if kills:
            raise kills.pop()
        return finish(self)

    own.patch.setattr(Route, "finish", killed_once)
    with pytest.raises(Killed):
        own.go()
    assert own.go() == "filed" and own.steps() == ["lead", "worker", "checker", "fix refused", "confirm refused"]
