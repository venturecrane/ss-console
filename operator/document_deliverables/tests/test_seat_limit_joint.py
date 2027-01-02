"""Both halves of a limit that refuses together: the real programs the workspace runs on the seat, in a real process,
against a settings file whose limit does not allow a save or cannot be read, and what they really printed read by the
workspace's real seat, down to the one code it acts on. The seat is played as test_seat_pause_joint_lot_c.py plays it.

Every value is invented."""

from __future__ import annotations

import sqlite3
from pathlib import Path

import pytest
from document_deliverables.seat.wire.seat import SeatError
from document_deliverables.seat.wire.workspace_seat import SeatPaused, WorkspaceSeat

from document_deliverables.plumbing import PAUSED
from document_deliverables.seat import door as real
from document_deliverables.coordinator.scripts import PROGRAMS
from document_deliverables.tests.plumbing.fake_seat import ALLOWS, ROW, SETTINGS
from document_deliverables.tests.plumbing.test_seat_takes import Seat as Far
from document_deliverables.tests.plumbing.test_seat_takes import far as far
from document_deliverables.tests.plumbing.test_seat_takes import record
from document_deliverables.tests.plumbing.test_seat_takes import seat as seat
from document_deliverables.tests.test_seat_pause_joint_lot_c import FOLDER, SLUG, M, Here, ask, saves
from document_deliverables.tests.test_seat_pause_joint_lot_c import here as here
from document_deliverables.tests.test_seat_pause_joint_lot_c import ours as ours
from document_deliverables.tests.test_seat_pause_joint_lot_c import paper as paper
from document_deliverables.tests.test_seat_pause_joint_lot_c import stored as stored

REFUSED, UNREAD = "seat_not_permitted", "seat_limit_unread"
#: The settings file as it may stand, and the code the workspace holds a save with.
STANDS = {
    "no limit written": (SETTINGS.format(exposure="{external_send: autonomous}"), REFUSED),
    "it asks first": (SETTINGS.format(exposure="{internal_write: confirm}"), REFUSED),
    "it does not parse": ("personas: [", UNREAD),
    "it names nobody": ("customer_id: example-seat\n", UNREAD),
}
stands = pytest.mark.parametrize(("text", "code"), STANDS.values(), ids=STANDS.keys())


def begins(here: Here) -> dict[str, object]:
    """The real ``begin_send_file`` through ``WorkspaceSeat.connector``."""
    seat = WorkspaceSeat(SLUG, probe=__file__)
    return seat.connector(PROGRAMS["begin_send_file"], M, FOLDER, "Work", "A.pdf", "0" * 64)


@stands
def test_the_real_begin_the_limit_refuses_ends_as_its_own_word(here: Here, text: str, code: str) -> None:
    """FALSIFIER: read every refusal as the client's pause, and SMD is never told: the request waits for a resume nobody
    will press."""
    here.settings.write_text(text)
    with pytest.raises(SeatError) as caught:
        begins(here)
    (done,) = here.done
    assert f"refused ({code})" in done.stdout + done.stderr
    assert isinstance(caught.value, SeatPaused) and real.error_code(caught.value) == code
    assert code in PAUSED and not here.log.exists()  # the client's system was asked for nothing, a read neither


def test_the_same_begin_where_the_limit_allows_it_is_given_its_address(here: Here) -> None:
    here.settings.write_text(SETTINGS.format(exposure=ALLOWS))
    assert begins(here)["ok"] is True and [w.partition(" ")[0] for w in here.writes()] == ["POST"]


@stands
@saves
def test_every_save_the_limit_refuses_is_asked_once_and_sends_nothing(
    here: Here, ours: real.RealSeat, stored: list[str], paper: str, op: str, text: str, code: str
) -> None:
    here.settings.write_text(text)
    assert ask(ours, op, paper) == {"ok": False, "error": code}
    assert here.writes() == stored == [] and len(here.done) == 1


def test_a_limit_the_client_tightened_refuses_and_a_change_to_another_kind_does_not(
    here: Here, ours: real.RealSeat, paper: str
) -> None:
    """The client's own change, in the store the gateway writes."""
    con = sqlite3.connect(here.at / "exposure_override.db")
    con.execute("CREATE TABLE exposure_override (customer TEXT, persona TEXT, action_class TEXT, ceiling TEXT)")
    con.execute("INSERT INTO exposure_override VALUES ('example-seat', 'rowan', 'external_send', 'refused')")
    con.commit()
    assert ask(ours, "send_file", paper)["ok"] is True
    con.execute("INSERT INTO exposure_override VALUES ('example-seat', 'rowan', 'internal_write', 'refused')")
    con.commit()
    con.close()
    assert ask(ours, "send_file", paper) == {"ok": False, "error": REFUSED}


def test_a_clients_pause_is_still_said_as_a_pause_where_the_limit_refuses_too(
    here: Here, ours: real.RealSeat, paper: str
) -> None:
    here.stop("HARD_STOP")
    here.settings.write_text(STANDS["no limit written"][0])
    assert ask(ours, "send_file", paper) == {"ok": False, "error": "seat_paused"}


def test_reads_go_on_where_the_limit_refuses(here: Here) -> None:
    here.settings.write_text(STANDS["no limit written"][0])
    assert WorkspaceSeat(SLUG, probe=__file__).client.get(f"/matters/{M}") == {"id": "made-1", "value": []}


@stands
def test_the_seats_own_command_says_the_word_in_the_row_and_refuses_the_stage_and_the_reply(
    far: Far, seat: real.RealSeat, tmp_path: Path, text: str, code: str
) -> None:
    """The real ``tasks.handed_seat`` over the wire: the row is a good answer that carries the word, so the workspace
    holds before it pays an agent."""
    (tmp_path / "customer.yaml").write_text(text)
    row = seat.call("handover_row", owed_id=ROW)
    assert row["ok"] is True and row["row"]["seat_paused"] == code
    was = len(far.asked)
    assert seat.call("handover_stage", owed_id=ROW, tasks=["task-a"]) == {"ok": False, "error": code}
    assert seat.call("handover_deliver", record=record()) == {"ok": False, "error": code}
    assert len(far.asked) == was  # neither reached the broker


def test_the_seats_own_command_says_no_word_where_the_limit_allows(far: Far, seat: real.RealSeat) -> None:
    assert "seat_paused" not in seat.call("handover_row", owed_id=ROW)["row"]
