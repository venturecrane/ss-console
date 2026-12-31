"""What the save would refuse of a hand-back is found by the save's own look before the Checker starts, and goes back to
the Worker once. Every value is invented."""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest

from eight import attach
from eight.finish import Route
from eight.tests.plumbing.fake_seat import BEFORE, Killed
from eight.tests.stand import Stand
from eight.tests.stand import stand as own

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
