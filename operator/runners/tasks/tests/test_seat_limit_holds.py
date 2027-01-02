"""A seat whose limit refuses saves, or whose limit cannot be read, holds the work that names its own writer as a pause
does: a confirm sent from the workspace, the seat's own finish, a litigation run's save. Nobody at the client is told
anything, and the work is done once when the limit allows it again.

Through the connector's own client, layout tools and refusals; only the wire is stood in for. Every value is invented."""

from __future__ import annotations

import json
import subprocess
from collections.abc import Callable
from pathlib import Path
from typing import Any

import httpx
import pytest
import yaml
from smokeball_connector import write_record
from smokeball_connector.layout_sections import DETAILS_KEY
from test_negotiation_give_way import emails, queued
from test_pause_before_summary import run_of, tab  # noqa: F401 - tab is a fixture, found by name
from test_pause_between_offers import seat  # noqa: F401 - the fixture: the real layout tools over a wire double

from document_deliverables.seat.wire import workspace_seat
from tasks.negotiation import enter_apply
from tasks.workspace_write import DONE, FINISHER, PARTWAY

HELD = ["refused", "unreadable"]
WORD = {"refused": "seat_not_permitted", "unreadable": "seat_limit_unread"}


@pytest.fixture
def limit(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Callable[[str], None]:
    path = tmp_path / "seat-settings.yaml"
    monkeypatch.setenv("SMD_CUSTOMER_YAML_PATH", str(path))
    for name in ("HERMES_ACTIVE_PROFILE", "SMD_ACTIVE_PERSONA"):
        monkeypatch.delenv(name, raising=False)

    def put(level: str) -> None:
        persona = {"slug": "one", "status": "active", "entitlements": {"exposure": {"internal_write": level}}}
        whole = yaml.safe_dump({"customer_id": "example-seat", "personas": [persona]})
        path.write_text("personas: [" if level == "unreadable" else whole)

    put("autonomous")
    return put


def lower_after(seat: Any, writes: int, lower: Callable[[], None]) -> None:
    """The limit is lowered once this many of the client's records have been written."""
    answer = seat.tab._answer

    def answered(request: Any) -> Any:
        got = answer(request)
        if request.method == "PATCH" and len(seat.tab.writes) == writes:
            lower()
        return got

    seat.tab.client._http = httpx.Client(transport=httpx.MockTransport(answered))


@pytest.mark.parametrize("how", HELD)
@pytest.mark.parametrize("after", [0, 1, 2, 3], ids=["at once", "the first row", "its summary", "the second row"])
def test_an_entry_the_limit_holds_is_told_to_nobody_and_made_once_when_it_allows(
    tab: Any,
    capsys: Any,
    limit: Any,
    how: str,
    after: int,
) -> None:
    """FALSIFIER: raise a class that is no ``SeatPaused``, and the offer is kept as not entered and the client is
    emailed so."""
    task, rec, dry = run_of(tab, capsys, "15,000", "18,500")
    lower_after(tab, after, lambda: limit(how)) if after else limit(how)
    code, said = tab.enter(task, rec, capsys, dry=dry)
    assert (code, said["retry"], said["code"]) == (PARTWAY, True, WORD[how])
    assert len(tab.tab.writes) == after and tab.notices(task) == [] and tab.row(task)["state"] == "running"
    lower_after(tab, -1, lambda: None)
    limit("autonomous")
    assert tab.enter(task, rec, capsys, dry=dry)[0] == DONE
    assert tab.tab.offers() == [15000.0, 18500.0] and len(emails(tab, task)) == 2
    assert "$18,500" in tab.tab.values[DETAILS_KEY]
    assert not any(bad in n["text"] for n in tab.notices(task) for bad in ("Not entered", "could not be updated"))


@pytest.mark.parametrize("how", HELD)
def test_the_seats_own_finish_is_asked_too_and_keeps_the_entry(
    tab: Any,
    capsys: Any,
    limit: Any,
    monkeypatch: pytest.MonkeyPatch,
    how: str,
) -> None:
    task, rec, dry = run_of(tab, capsys, "15,000", "18,500")
    lower_after(tab, 2, lambda: limit(how))
    assert tab.enter(task, rec, capsys, dry=dry)[0] == PARTWAY
    lower_after(tab, -1, lambda: None)
    rows: list[dict[str, Any]] = []
    monkeypatch.setattr(write_record, "_send", lambda _socket, row: rows.append(row))
    monkeypatch.setenv(write_record.SOCKET_ENV, "/run/example.sock")
    monkeypatch.delenv(write_record.ACTOR_ENV)
    assert tab.fire(8)["accepted"] is False
    for _ in range(3):
        tab.work_kind._later_slot_came()
    assert rows == [] and len(tab.tab.writes) == 2 and tab.notices(task) == [] and queued(tab) == []
    assert tab.row(task)["reason"] == enter_apply.FINISH  # the slot's ask is kept, for the first tick it may be done
    limit("autonomous")
    tab.work_kind._later_slot_came()
    assert len(queued(tab)) == 1  # and that slot is submitted again
    assert {r["actor"] for r in rows} == {FINISHER}
    assert tab.tab.offers() == [15000.0, 18500.0] and len(emails(tab, task)) == 2
    assert not any("Not entered" in n["text"] for n in tab.notices(task))


@pytest.mark.parametrize("how", HELD)
def test_a_limit_lowered_inside_the_seats_own_finish_keeps_the_slots_ask(
    tab: Any, capsys: Any, limit: Any, monkeypatch: pytest.MonkeyPatch, how: str
) -> None:
    task, rec, dry = run_of(tab, capsys, "15,000", "18,500")
    lower_after(tab, 1, lambda: limit(how))
    assert tab.enter(task, rec, capsys, dry=dry)[0] == PARTWAY
    limit("autonomous")
    monkeypatch.delenv(write_record.ACTOR_ENV)
    assert tab.fire(8)["accepted"] is False
    lower_after(tab, 3, lambda: limit(how))  # after the first offer's summary and the second's row
    tab.work_kind._later_slot_came()
    assert tab.row(task)["reason"] == enter_apply.FINISH and tab.notices(task) == []
    assert len(tab.tab.writes) == 3
    limit("autonomous")
    tab.work_kind._later_slot_came()
    assert tab.tab.offers() == [15000.0, 18500.0] and len(emails(tab, task)) == 2 and len(queued(tab)) == 1


@pytest.mark.parametrize("how", HELD)
def test_a_refused_scheduled_entry_reaches_the_workspace_as_not_finished(
    tab: Any, capsys: Any, limit: Any, how: str
) -> None:
    """The workspace waits on ``seat_paused`` alone, so a scheduled run's entry ends its try, never as delivered or
    already delivered, and never as a task the seat turned down (exit 2)."""
    from document_deliverables.seat.calls import seat_negotiation

    task, rec, dry = run_of(tab, capsys, "15,000")
    limit(how)
    code, said = tab.enter(task, rec, capsys, dry=dry)
    done = subprocess.CompletedProcess([], code, json.dumps(said).encode(), b"")
    assert seat_negotiation.entered_answer(done) == {"ok": False, "error": "deliver_exit_3"}
    assert tab.tab.writes == [] and tab.notices(task) == [] and tab.row(task)["state"] == "running"


@pytest.mark.parametrize("how", HELD)
def test_a_save_asked_for_from_the_workspace_reads_the_refusal_as_a_hold(
    limit: Any, monkeypatch: pytest.MonkeyPatch, how: str
) -> None:
    """A litigation run's save and every other from the workspace's door: what the connector really says, as a program
    that broke on it prints it, is ``SeatPaused``, never a passing fault of the seat."""
    monkeypatch.setenv(write_record.ACTOR_ENV, "workrunner")
    limit(how)
    with pytest.raises(write_record.SeatPaused) as caught:
        write_record.refuse_paused_write("POST", "/matters/m-1/documents/folders")
    printed = f"Traceback (most recent call last):\n{type(caught.value).__name__}: {caught.value}\n"

    def run(argv: list[str], **_kw: Any) -> subprocess.CompletedProcess[Any]:
        return (
            subprocess.CompletedProcess(argv, 0, b"", b"")
            if argv[0] == "fly"
            else (subprocess.CompletedProcess(argv, 1, "", printed))
        )

    monkeypatch.setattr(workspace_seat.subprocess, "run", run)
    with pytest.raises(workspace_seat.SeatPaused):
        workspace_seat.WorkspaceSeat("example-seat", probe=__file__).create_folder("m-1", "Work")
