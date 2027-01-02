"""A request its seat holds for the firm's yes to more drafting: no agent, no message, no restart counted and nobody at
SMD told, read again at each look, and begun once the seat no longer holds it. Other work in its conversation goes on.

What the seat decides (the yes, the cycle turning, a yes it does not take) reaches the workspace as one thing alone: the
word ``awaiting_approval`` in the row's ``seat_paused``, there or gone. Every value is invented."""

from __future__ import annotations

from typing import Any

import pytest

from document_deliverables import supervisor
from document_deliverables.coordinator import finish, limit, ready_made
from document_deliverables.plumbing import AWAITING, NOTHING_SENT
from document_deliverables.coordinator.record import Record
from document_deliverables.tests.plumbing.fake_seat import ROW
from document_deliverables.tests.stand import LATER, Stand
from document_deliverables.tests.stand import stand as own
from document_deliverables.tests.test_pause_beside import OTHER, second
from document_deliverables.tests.test_seat_held_word import listed
from document_deliverables.tests.test_seat_pause_lot_c import Door, Looks, asked, door, smd_told

__all__ = ["door", "own"]  # the fixtures


def waits(own: Stand, door: Door, looks: Looks, times: int) -> None:
    """Looks at a held request: each reads its row once, and nothing else happens."""
    for _ in range(times):
        read, started = asked(own, "handover_row"), looks.started
        assert looks.look() == "" and looks.started == started
        assert asked(own, "handover_row") == read + 1
    assert own.steps() == [] and own.replies() == [] and own.sent() == [] and smd_told(own) == []
    assert not (own.row_home / limit.RUNS).exists() and looks.shown == []
    assert own.rec.state["restarts"] == 0 and own.place.open_rows() == [ROW]
    assert listed(own) == f"stopped:{AWAITING}"


@pytest.fixture
def looks(own: Stand, door: Door) -> Looks:
    """Held from its first read, which its Coordinator makes before any agent."""
    own.makes()
    door.pause(AWAITING)
    looks = Looks(own, door)
    assert looks.look() == f"stopped:{AWAITING}" and looks.started == 1
    return looks


def test_a_held_request_starts_no_model_and_sends_nothing(own: Stand, door: Door, looks: Looks) -> None:
    """FALSIFIER: begin it again at each look as another pause is, or tell SMD as of a seat to mend."""
    waits(own, door, looks, 5)
    assert AWAITING in NOTHING_SENT


@pytest.mark.parametrize("by", ["a yes", "the cycle turning"])
def test_once_released_it_is_begun_and_finished_once(own: Stand, door: Door, looks: Looks, by: str) -> None:
    waits(own, door, looks, 2)
    door.resume()
    ends = [looks.look() for _ in range(3)]
    assert ends == ["filed", "", ""] and looks.started == 2 and own.steps() == ["lead", "worker", "checker"]
    assert own.replies() == ["It is there."] and own.sent() == ["send_file"] and own.seat.repeated() == []
    assert own.rec.state["restarts"] == 0 and smd_told(own) == [] and listed(own) == "filed"


def test_a_yes_the_seat_does_not_take_leaves_it_held(own: Stand, door: Door, looks: Looks) -> None:
    """From somebody who may not say it: the row still carries the word, and the right person's yes still frees it."""
    waits(own, door, looks, 1)
    own.mail("Yes, go ahead.")
    waits(own, door, looks, 2)
    door.resume()
    assert looks.look() == "filed"


@pytest.mark.parametrize("word", ["seat_paused", "seat_limit_unread"])
def test_released_under_another_hold_it_waits_for_that_one_too(own: Stand, door: Door, looks: Looks, word: str) -> None:
    door.pause(word)
    waits(own, door, looks, 2)
    door.resume()
    assert looks.look() == "filed"


def test_a_seat_out_of_reach_never_begins_it(own: Stand, door: Door, looks: Looks) -> None:
    """FALSIFIER: begin it on any answer but the hold, and its Coordinator stops on the outage and a model is shown it."""
    own.seat.unreachable(1)
    waits(own, door, looks, 2)


def test_one_that_ended_on_the_seat_while_it_waited_is_closed_here(own: Stand, door: Door, looks: Looks) -> None:
    own.seat.rows[ROW]["taker"] = "smd"
    assert looks.look() == "closed:elsewhere" and own.place.open_rows() == [] and own.steps() == []


class Two:
    """Two requests of one conversation, the first held by its seat, and what each look started."""

    def __init__(self, own: Stand) -> None:
        self.held, self.started, self.seat = {ROW}, list[str](), own.seat
        own.patch.setattr(finish.Route, "open_seat", staticmethod(lambda _rec: self))
        own.patch.setattr(supervisor, "start", lambda _place, row: self.started.append(row))
        own.patch.setattr(supervisor, "running", lambda rec: rec.state["stopped"] != AWAITING)
        own.patch.setattr(supervisor, "orders", lambda _place, _lines: {})

    def call(self, op: str, **args: Any) -> dict[str, Any]:
        got = self.seat.call(op, **{**args, "owed_id": ROW})
        got["row"] |= {"seat_paused": AWAITING} if args["owed_id"] in self.held else {}
        return got


def test_included_work_in_the_same_conversation_starts_and_the_held_one_takes_its_turn(own: Stand) -> None:
    """FALSIFIER: queue behind any older open request, and a records request waits for a yes about drafting."""
    second(own)
    own.rec.save(stopped=AWAITING)
    two = Two(own)
    assert supervisor.look(own.place) and two.started == [OTHER]
    two.held.clear()  # the yes comes while the other is under way: two never work one conversation at once
    assert supervisor.look(own.place) and two.started == [OTHER]
    Record(own.place, OTHER).close("filed")
    assert supervisor.look(own.place) and two.started == [OTHER, ROW] and own.rec.state["stopped"] == ""


def test_released_before_the_other_was_begun_the_older_goes_first(own: Stand) -> None:
    second(own)
    own.rec.save(stopped=AWAITING)
    two = Two(own)
    two.held.clear()
    assert supervisor.look(own.place) and two.started == [ROW]
    assert supervisor.look(own.place) and two.started == [ROW]


# -- what each request cost, told ---------------------------------------------------------------------------------------


def test_every_paid_run_is_written_beside_the_step_it_was_set_aside_in(own: Stand) -> None:
    """A ready-made run too, which an agent's own command sets aside."""

    def works() -> None:
        assert limit.give(own.row_home, "recipe", 0.1)
        own.back("new_document", "It is there.", {"path": own.work(), "folder_name": "Work"})

    own.does["worker"] = works
    assert own.go() == "filed"
    assert own.rec.state["steps"] == {
        "eight-1": "lead",
        "eight-2": "worker",
        "recipe-1": "worker",
        "eight-3": "checker",
    }


def test_a_request_begun_before_steps_were_kept_is_finished_and_never_guessed_at(own: Stand) -> None:
    own.makes()
    own.rec.save(step="lead")
    kept = own.rec
    del kept.state["steps"]
    kept.save()
    assert own.go() == "filed" and "steps" not in own.rec.state


@pytest.mark.parametrize(
    ("said", "kept"),
    [
        ("CHANGE: correction", "correction"),
        ("**CHANGE: New change**", "new change"),
        ("CHANGE: unclear", "unclear"),
        ("CHANGE: a bit of both", "unclear"),
        ("Nothing of ours is changed.", None),
    ],
)
def test_what_the_lead_says_of_a_change_is_kept(own: Stand, said: str, kept: str | None) -> None:
    own.makes()
    own.does["lead"] = lambda: f"1. Do it.\n{said}\nLEAD: PLAN"
    assert own.go() == "filed" and own.rec.state.get("change") == kept


@pytest.mark.parametrize(
    ("again", "kept"),
    [
        ("A thanks.\nCHANGE: unclear\nLEAD: NO CHANGE", "new change"),
        ("1. And put the date right.\nCHANGE: correction\nLEAD: PLAN", "correction"),
    ],
)
def test_a_thanks_while_it_is_made_does_not_undo_what_the_change_was(own: Stand, again: str, kept: str) -> None:
    """FALSIFIER: keep the word of a Lead that says the first plan stands, and a new document is free."""
    own.makes()
    own.does["lead"] = lambda: "1. Do it.\nCHANGE: new change\nLEAD: PLAN"
    own.does["checker"] = lambda: own.mail("Thanks.", LATER) or "Good.\nVERDICT: RIGHT"
    own.does["lead again"] = lambda: again
    own.go()
    assert "lead again" in own.steps() and own.rec.state["change"] == kept


def test_the_report_is_started_by_every_look_and_never_waited_for(own: Stand, monkeypatch: pytest.MonkeyPatch) -> None:
    """FALSIFIER: let anything that keeps it from starting out, and the look fails and SMD is paged."""
    line = ["--seat-app", "hermes-one", "--repo", str(own.repo), "--model", "m"]
    monkeypatch.setattr(supervisor, "look", lambda _place: True)
    ran = own.home / "ran"
    own.settings["report"] = ["{python}", "-c", f"open({str(ran)!r}, 'w').write('{{seat_app}}')"]
    begun = list[Any]()
    popen = ready_made.subprocess.Popen
    monkeypatch.setattr(ready_made.subprocess, "Popen", lambda *a, **k: begun.append(popen(*a, **k)))
    assert supervisor.main(line) == 0 and begun.pop().wait(30) == 0 and ran.read_text() == "hermes-one"
    for wrong in (["{python"], ["{nothing}"], ["/no/such/program"], None):
        own.settings["report"] = wrong
        assert supervisor.main(line) == 0
    del own.settings["report"]
    begun.clear()
    assert supervisor.main(line) == 0 and begun == []


def test_the_coordinator_reports_at_its_end_whatever_that_was(own: Stand, monkeypatch: pytest.MonkeyPatch) -> None:
    told = list[tuple[Any, ...]]()
    monkeypatch.setattr(ready_made, "report", lambda *a: told.append(a))
    monkeypatch.setattr(finish.Route, "open_seat", staticmethod(lambda _rec: own.seat))
    line = [ROW, "--seat-app", "hermes-one", "--repo", str(own.repo), "--model", "m"]
    from document_deliverables.coordinator import coordinator

    own.makes()
    assert coordinator.main(line) == 0 and told == [(own.repo, "hermes-one", own.home)]
    (own.home / "inbox" / f"task-monitor-20260105T100000-{ROW}.md").write_text("A request.\n")
    monkeypatch.setattr(coordinator.Coordinator, "run", lambda _self: 1 / 0)
    with pytest.raises(ZeroDivisionError):
        coordinator.main(line)
    assert len(told) == 2


def test_a_closed_request_with_a_broken_record_is_off(own: Stand, capsys: pytest.CaptureFixture[str]) -> None:
    """Whether it is open is asked first. FALSIFIER: read its record before that, and it ends in a traceback."""
    from document_deliverables.coordinator import coordinator

    for task in (own.home / "inbox").glob("task-monitor-*.md"):
        task.unlink()
    own.rec.save()
    (own.rec.dir / "state.json").write_text("half a", encoding="utf-8")
    line = [ROW, "--seat-app", "hermes-one", "--repo", str(own.repo), "--model", "m"]
    assert coordinator.main(line) == 0 and capsys.readouterr().out.strip() == f"EIGHT {ROW} off"
