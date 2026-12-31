"""A request in the firm's workspace on a seat whose limit stops allowing saves, or cannot be read: it waits where it
stands, SMD is told once by the seat's own word, and when the limit allows again it is finished, saved once and answered
once. The word is not typed here: each case changes the seat's settings file, and the seat's own reader
(``operator_connector_sdk.seat_limit``) says what the fake seat holds with.

Every value is invented."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest
from operator_connector_sdk import seat_limit

from document_deliverables.tests import test_seat_pause_joint_lot_c as joint
from document_deliverables.tests.plumbing.fake_seat import ALLOWS, ROW, SETTINGS
from document_deliverables.tests.stand import Stand
from document_deliverables.tests.stand import stand as own
from document_deliverables.tests.test_seat_pause_joint_lot_c import Here, ask
from document_deliverables.tests.test_seat_pause_joint_lot_c import here as here
from document_deliverables.tests.test_seat_pause_joint_lot_c import ours as ours
from document_deliverables.tests.test_seat_pause_joint_lot_c import paper as paper
from document_deliverables.tests.test_seat_pause_joint_lot_c import stored as stored
from document_deliverables.tests.test_seat_pause_lot_c import SAVES, Door, Looks, smd_told, two_files

__all__ = ["own"]  # the fixture
REMOVED, GARBLED = SETTINGS.format(exposure="{}"), "personas: ["
#: The settings as they come to stand, and the code SMD is told.
holds = pytest.mark.parametrize(
    ("text", "code"), [(REMOVED, "seat_not_permitted"), (GARBLED, "seat_limit_unread")], ids=["removed", "garbled"]
)


class Limited(Door):
    """The fake seat behind the limit its settings file writes, read afresh at every call as the seat reads it."""

    def __init__(self, own: Stand) -> None:
        super().__init__(own.seat)
        self.settings: Path = own.root / "customer.yaml"
        own.patch.setenv("SMD_CUSTOMER_YAML_PATH", str(self.settings))
        own.patch.setenv("SMD_EXPOSURE_OVERRIDE_DB_PATH", str(own.root / "exposure_override.db"))
        for name in ("HERMES_ACTIVE_PROFILE", "SMD_ACTIVE_PERSONA"):
            own.patch.delenv(name, raising=False)
        self.write(SETTINGS.format(exposure=ALLOWS))

    def write(self, text: str) -> None:
        self.settings.write_text(text)

    def call(self, op: str, **args: Any) -> dict[str, Any]:
        self.before.pop(op, lambda: None)()
        self.why = seat_limit.refused("internal_write")
        return super().call(op, **args)

    def _held(self, op: str, args: dict[str, Any]) -> dict[str, Any] | None:
        return {"ok": False, "error": self.why} if self.why and op in SAVES else super()._held(op, args)


@pytest.fixture
def door(own: Stand) -> Limited:
    own.door = Limited(own)
    return own.door


def allows(door: Limited) -> None:
    door.write(SETTINGS.format(exposure=ALLOWS))


def nothing_yet(own: Stand, code: str) -> None:
    """Open, nothing saved or said, and SMD told of it once, by the code."""
    (told,) = smd_told(own)
    assert f"Ending: {code}\n" in told and own.place.open_rows() == [ROW]
    assert own.sent() == [] and own.replies() == []


def finished(own: Stand, looks: Looks) -> None:
    assert "filed" in [looks.look() for _ in range(2)]
    assert own.replies() == ["It is there."] and own.sent() == ["send_file"] and own.seat.repeated() == []
    assert own.steps() == ["lead", "worker", "checker"] and own.place.open_rows() == []
    assert len(smd_told(own)) == 1 and looks.shown == [] and own.rec.state["restarts"] == 0


def test_the_limit_every_seat_authors_today_is_made_saved_once_and_answered_once(own: Stand, door: Limited) -> None:
    own.makes()
    looks = Looks(own, door)
    assert looks.look() == "filed" and own.steps() == ["lead", "worker", "checker"]
    assert own.sent() == ["send_file"] and own.replies() == ["It is there."] and smd_told(own) == []


@holds
def test_a_limit_lost_while_a_document_is_checked_is_waited_out(
    own: Stand, door: Limited, text: str, code: str
) -> None:
    """FALSIFIER: let the code be one the workspace does not hold on, and the request ends with SMD at the first look."""
    own.makes()
    own.does["checker"] = lambda: door.write(text)
    looks = Looks(own, door)
    for _ in range(5):
        looks.look()
    nothing_yet(own, code)
    allows(door)
    finished(own, looks)


@holds
def test_a_request_that_comes_while_the_limit_refuses_pays_for_no_agent(
    own: Stand, door: Limited, text: str, code: str
) -> None:
    own.makes()
    door.write(text)
    looks = Looks(own, door)
    for _ in range(5):
        looks.look()
    nothing_yet(own, code)
    assert own.steps() == []
    allows(door)
    finished(own, looks)


@holds
def test_a_limit_lost_as_the_save_itself_is_asked(own: Stand, door: Limited, text: str, code: str) -> None:
    """The row was clean at its last read, and the save is what is refused: SMD still hears the seat's own word."""
    own.makes()
    door.before["send_file"] = lambda: door.write(text)
    looks = Looks(own, door)
    for _ in range(5):
        looks.look()
    nothing_yet(own, code)
    allows(door)
    finished(own, looks)


@holds
def test_a_limit_lost_between_the_save_and_the_reply_holds_the_reply(
    own: Stand, door: Limited, text: str, code: str
) -> None:
    own.makes()
    door.before["handover_deliver"] = lambda: door.write(text)
    looks = Looks(own, door)
    for _ in range(5):
        looks.look()
    assert own.sent() == ["send_file"] and own.replies() == [] and len(smd_told(own)) == 1
    allows(door)
    finished(own, looks)


def test_a_limit_lost_after_the_first_of_two_files_leaves_the_second_to_wait(own: Stand, door: Limited) -> None:
    two_files(own)
    door.after["send_file"] = lambda: door.write(REMOVED)
    looks = Looks(own, door)
    for _ in range(4):
        looks.look()
    assert [f["name"] for f in own.seat.files()] == ["One.docx"] and own.replies() == []
    allows(door)
    assert "filed" in [looks.look() for _ in range(2)]
    assert [f["name"] for f in own.seat.files()] == ["One.docx", "Two.docx"] and own.seat.repeated() == []
    assert own.replies() == ["Both are there."] and len(smd_told(own)) == 1


def test_a_limit_lost_between_a_files_record_and_its_bytes_that_file_is_whole(
    here: Here, ours: Any, stored: list[str], paper: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The real connector: its settings go as the client's system answers the new file's record. FALSIFIER: ask the limit
    again before the bytes, and the matter has an empty file."""
    lost = f"""
_was = _answer
def _answer(request):
    if request.method == "POST" and request.url.path.endswith("/documents/files"):
        open({str(here.settings)!r}, "w").write({REMOVED!r})
    return _was(request)
"""
    monkeypatch.setattr(joint, "PRELUDE", joint.PRELUDE + lost)
    assert ask(ours, "send_file", paper)["ok"] is True
    whole = here.writes()
    assert [w.partition(" ")[0] for w in whole] == ["POST"] and len(stored) == 1
    assert ask(ours, "send_file", paper) == {"ok": False, "error": "seat_not_permitted"}
    assert here.writes() == whole and len(stored) == 1
