"""The seat's half of a handed request on a seat whose limit does not allow a save, or whose limit cannot be read: the row
says which, nothing is begun, no email goes, and the same delivery goes once when the limit allows it. A save the seat
refuses after a clean row reaches the workspace under its own name.

``test_handed_seat_pause_lot_b.py`` holds the same for the client's pause. Every value is invented."""

from __future__ import annotations

import json
import subprocess
from pathlib import Path
from typing import Any

import pytest
import yaml
from document_deliverables.seat.door import error_code
from operator_connector_sdk import seat_limit
from smokeball_connector import write_record
from test_handed_seat_pause_lot_b import OWED, broker, deliver, record, stop  # noqa: F401 - broker and stop are fixtures, found by name
from test_seat_limit_holds import limit  # noqa: F401 - limit is a fixture, which pytest finds by name

from tasks import handed_seat
from document_deliverables.seat.wire import workspace_seat
from document_deliverables.seat.wire.workspace_seat import SeatPaused, WorkspaceSeat

HOLDS = [("refused", "seat_not_permitted"), ("confirm", "seat_not_permitted"), ("unreadable", "seat_limit_unread")]
holds = pytest.mark.parametrize(("level", "word"), HOLDS)
WHOLE = {"ok": True, "delivered": True, "already": False, "reply": "sent"}


@holds
def test_the_row_carries_the_word_and_is_still_the_whole_row(level: str, word: str, limit: Any, broker: Any) -> None:
    limit(level)
    got = handed_seat.run(["row", OWED], broker)
    assert got["ok"] is True and got["row"] == {"id": OWED, "matter_id": "m-1", "seat_paused": word}


@holds
def test_a_stage_is_refused_before_the_broker_is_asked(level: str, word: str, limit: Any, broker: Any) -> None:
    limit(level)
    assert handed_seat.run(["stage", OWED, "01A"], broker) == {"ok": False, "error": word}
    assert broker.asked == []


@holds
def test_a_delivery_is_refused_before_anything_is_read_then_goes_once(
    level: str, word: str, limit: Any, broker: Any, tmp_path: Path
) -> None:
    limit(level)
    assert deliver(record(tmp_path), broker) == {"ok": False, "error": word}
    assert broker.asked == [] and not broker.closed
    limit("autonomous")
    assert deliver(record(tmp_path), broker) == WHOLE and broker.sent == [OWED]
    assert deliver(record(tmp_path), broker)["reply"] == "already_sent" and broker.sent == [OWED]


@holds
@pytest.mark.parametrize("during", ["handed_row", "handed_deliver"])
def test_a_limit_lowered_during_the_delivery_stops_its_email(
    during: str, level: str, word: str, limit: Any, broker: Any, tmp_path: Path
) -> None:
    """FALSIFIER: do not ask on the line before the send, and the email goes from a seat that may send nothing."""
    broker.then[during] = lambda: limit(level)
    out = deliver(record(tmp_path), broker)
    assert broker.sent == [] and "task_note_send" not in broker.asked
    assert out == ({**WHOLE, "reply": "failed"} if during == "handed_deliver" else {"ok": False, "error": word})
    limit("autonomous")
    assert deliver(record(tmp_path), broker)["reply"] == "sent" and broker.sent == [OWED]


@holds
@pytest.mark.parametrize("more", [{"form": "nothing_asked"}, {"form": "already_answered", "answered_by": "m-9"}])
def test_an_ending_that_sends_nothing_still_closes_the_row(
    more: dict[str, str], level: str, word: str, limit: Any, broker: Any, tmp_path: Path
) -> None:
    limit(level)
    assert deliver(record(tmp_path, **more), broker)["reply"] == "none"
    assert broker.asked == ["handed_deliver"] and broker.closed


def test_a_pause_is_named_before_the_limit(limit: Any, stop: Any, broker: Any) -> None:
    limit("refused")
    stop("HARD_STOP")
    assert handed_seat.run(["row", OWED], broker)["row"]["seat_paused"] == "seat_paused"
    stop("OK")
    assert handed_seat.run(["row", OWED], broker)["row"]["seat_paused"] == "seat_not_permitted"


# -- a seat as every one is written today -------------------------------------------------------------------------------


@pytest.fixture(params=["root", "the gateway"])
def asker(request: pytest.FixtureRequest, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Root's command has an empty environment; a save's process has the gateway's."""
    whole = {
        "customer_id": "example-seat",
        "personas": [
            {"slug": "retired", "status": "retired", "entitlements": {"exposure": {"internal_write": "refused"}}},
            {
                "slug": "one",
                "status": "active",
                "entitlements": {"exposure": {"internal_write": "autonomous", "external_send": "confirm"}},
            },
        ],
    }
    path = tmp_path / "customer.yaml"
    path.write_text(yaml.safe_dump(whole))
    for name in ("HERMES_ACTIVE_PROFILE", "SMD_ACTIVE_PERSONA", "SMD_CUSTOMER_YAML_PATH", "SMD_CUSTOMER_SLUG"):
        monkeypatch.delenv(name, raising=False)
    if request.param == "root":
        monkeypatch.setattr(seat_limit, "SETTINGS", str(path))
        return
    for name, value in {
        "HERMES_ACTIVE_PROFILE": "one",
        "SMD_CUSTOMER_YAML_PATH": str(path),
        "SMD_CUSTOMER_SLUG": "example-seat",
        write_record.ACTOR_ENV: "workrunner",
    }.items():
        monkeypatch.setenv(name, value)


def test_it_stages_delivers_and_saves_as_before(asker: None, broker: Any, tmp_path: Path) -> None:
    assert "seat_paused" not in handed_seat.run(["row", OWED], broker)["row"]
    assert handed_seat.run(["stage", OWED, "01A"], broker) == {"ok": True}
    assert deliver(record(tmp_path), broker) == WHOLE and broker.sent == [OWED]
    write_record.refuse_paused_write("POST", "/matters/m-1/documents/folders")


# -- a save refused after a clean row ----------------------------------------------------------------------------------


def printing(monkeypatch: pytest.MonkeyPatch, out: str, err: str) -> WorkspaceSeat:
    done = subprocess.CompletedProcess([], 1, out, err)
    monkeypatch.setattr(workspace_seat.subprocess, "run", lambda _argv, **_kw: done)
    return WorkspaceSeat("example-seat", probe=__file__)  # any file that is there: nothing is run


@holds
@pytest.mark.parametrize("answered", [True, False], ids=["the call script's answer", "a program that broke on it"])
def test_a_clean_row_then_a_refused_save_names_the_real_reason(
    answered: bool, level: str, word: str, limit: Any, broker: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    """FALSIFIER: name every refusal ``SeatPaused``, and the workspace waits on a pause nobody made, telling nobody."""
    assert "seat_paused" not in handed_seat.run(["row", OWED], broker)["row"]
    limit(level)
    monkeypatch.setenv(write_record.ACTOR_ENV, "workrunner")
    with pytest.raises(write_record.SeatPaused) as refused:
        write_record.refuse_paused_write("POST", "/matters/m-1/documents/folders")
    why = {"ok": False, "status": None, "error": type(refused.value).__name__, "why": str(refused.value)[:300]}
    out, err = ("@@SEAT@@" + json.dumps(why), "") if answered else ("", f"Traceback\n{refused.value}\n")
    with pytest.raises(SeatPaused) as caught:
        printing(monkeypatch, out, err).create_folder("m-1", "Work")
    assert type(caught.value) is not SeatPaused and error_code(caught.value) == word


@pytest.mark.parametrize("said", ["refused: POST /x", "refused (seat_paused): POST /x", "refused (seat_stop_unread): x",
                                  "refused (a_word_made_later): x", "refused (remote_api_error): x"])  # fmt: skip
def test_a_pause_an_older_seats_refusal_and_an_unknown_word_are_a_pause(
    said: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    with pytest.raises(SeatPaused) as caught:
        printing(monkeypatch, "", f"{workspace_seat.PAUSED_TOKEN} {said}").create_folder("m-1", "Work")
    assert type(caught.value) is SeatPaused and error_code(caught.value) == "seat_paused"


def test_a_word_whose_class_is_made_later_is_raised_as_that_class(monkeypatch: pytest.MonkeyPatch) -> None:
    class SeatClosedForMoving(workspace_seat.SeatLimitUnread):
        pass

    with pytest.raises(SeatClosedForMoving) as caught:
        printing(monkeypatch, "", f"{workspace_seat.PAUSED_TOKEN} refused (seat_closed_for_moving): x").create_folder(
            "m-1", "Work"
        )
    assert error_code(caught.value) == "seat_closed_for_moving"
