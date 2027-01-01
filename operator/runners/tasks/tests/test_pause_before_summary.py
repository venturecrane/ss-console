"""A pause between an offer's row and the summary above it, through the connector's own client and layout tools: after
resume the summary says what the tab holds and the firm's email does not call it out of date. Every value is invented."""

from __future__ import annotations

from typing import Any

import httpx
import pytest
from negotiation_ws_kit import both, carrier_email, event
from smokeball_connector import write_record
from smokeball_connector.layout_sections import DETAILS_KEY
from test_negotiation_give_way import OFFER, emails
from test_pause_between_offers import level, seat  # noqa: F401 - the fixture: the real layout tools over a wire double

from tasks import workspace_write
from tasks.negotiation import enter_apply
from tasks.workspace_write import DONE, PARTWAY

ROW = "Matter/Plaintiffs/SettlementNegotiations/SettlementNegotiationsDetails"
OPENING = "Entered 9/1/26 from the offer letters and emails saved in this file."
BEFORE = f"{OPENING} Latest: our $90,000 demand of 8/1/26 has no response in the file."
COULD_NOT = "could not be updated"


@pytest.fixture
def tab(seat: Any) -> Any:
    seat.tab.values.update({DETAILS_KEY: BEFORE, f"{ROW}/DemandAmount": "90000", f"{ROW}/DemandDate": "2026-08-01"})
    return seat


def run_of(seat: Any, capsys: Any, *amounts: str) -> tuple[str, dict[str, Any], dict[str, Any]]:
    """One taken run with an offer for each amount, its record and its dry run."""
    events = []
    for n, amount in enumerate(amounts, 1):
        words = OFFER.replace("15,000", amount)
        if n > 1:
            seat.sb.add_file(f"f{n}", f"Offer {n}", carrier_email(words), f"2026-10-0{n + 4}T17:00:00Z")
        events.append(event([(f"f{n}", 0)], words, "offer", int(amount.replace(",", "")), "2026-10-05"))
    task = seat.taken(7)
    rec = seat.record(task, seat.plan(task, capsys), both(*events))
    return task, rec, seat.dry(task, rec, capsys)


def summaries(seat: Any) -> list[str]:
    return [w[DETAILS_KEY] for w in seat.tab.writes if DETAILS_KEY in w]


def test_not_paused_the_row_and_the_summary_go_in_together(tab, capsys) -> None:
    task, rec, dry = run_of(tab, capsys, "15,000")
    assert tab.enter(task, rec, capsys, dry=dry)[0] == DONE
    assert len(tab.tab.writes) == 2 and "$15,000" in tab.tab.values[DETAILS_KEY]
    assert not any(COULD_NOT in n["text"] for n in tab.notices(task))


@pytest.mark.parametrize("held", ["HARD_STOP", "unreadable"])
def test_a_pause_after_the_row_leaves_the_summary_to_be_written_after_resume(tab, capsys, monkeypatch, held) -> None:
    """FALSIFIERS: keep the file as done with its summary stale, and the client is told to check it; raise, but look for
    a summary only beside a row still to write, and it stays wrong with nobody told."""
    task, rec, dry = run_of(tab, capsys, "15,000")
    tab.tab.pause_after = 1
    if held == "unreadable":
        monkeypatch.setattr("test_pause_between_offers.level", lambda db, _name: db.write_bytes(b"not a database" * 99))
    code, said = tab.enter(task, rec, capsys, dry=dry)
    assert (code, said["retry"], said["code"]) == (PARTWAY, True, "seat_paused")
    assert tab.tab.offers() == [15000.0] and tab.tab.values[DETAILS_KEY] == BEFORE
    assert tab.notices(task) == [] and not tab.work_kind._daemon_state(task).get(enter_apply.WRITES)
    level(tab.tab.db, "OK")
    assert tab.enter(task, rec, capsys, dry=dry)[0] == DONE
    (said_now,) = summaries(tab)
    assert said_now.startswith(OPENING) and "$15,000" in said_now and "no response" not in said_now
    assert tab.tab.offers() == [15000.0] and len(emails(tab, task)) == 1
    (notice,) = tab.notices(task)
    assert notice["text"].count("Entered in Negotiation Details") == 1 and COULD_NOT not in notice["text"]


def test_a_pause_before_the_second_offers_summary_repeats_nothing_of_the_first(tab, capsys) -> None:
    task, rec, dry = run_of(tab, capsys, "15,000", "18,500")
    tab.tab.pause_after = 3  # the first offer's row and summary, then the second's row
    assert tab.enter(task, rec, capsys, dry=dry)[0] == PARTWAY
    level(tab.tab.db, "OK")
    assert tab.enter(task, rec, capsys, dry=dry)[0] == DONE
    assert len(tab.tab.writes) == 4 and tab.tab.offers() == [15000.0, 18500.0]
    assert ["$15,000" in summaries(tab)[0], "$18,500" in summaries(tab)[1]] == [True, True]
    assert len(emails(tab, task)) == 2 and not any(COULD_NOT in n["text"] for n in tab.notices(task))


def test_a_summary_the_firm_wrote_is_left_alone_after_a_pause(tab, capsys) -> None:
    tab.tab.values[DETAILS_KEY] = "Waiting on the adjuster."
    task, rec, dry = run_of(tab, capsys, "15,000")
    tab.tab.pause_after = 1
    assert tab.enter(task, rec, capsys, dry=dry)[0] == DONE  # the one write is in, and no summary of ours is owed
    assert summaries(tab) == [] and tab.tab.values[DETAILS_KEY] == "Waiting on the adjuster."


def test_a_summary_the_client_system_refuses_is_still_told_to_the_firm(tab, capsys, monkeypatch) -> None:
    task, rec, dry = run_of(tab, capsys, "15,000")
    answer = tab.tab._answer

    def refuses(request: httpx.Request) -> httpx.Response:
        if request.method == "PATCH" and DETAILS_KEY in request.content.decode():
            return httpx.Response(400, json={"message": "no"})
        return answer(request)

    tab.tab.client._http = httpx.Client(transport=httpx.MockTransport(refuses))
    assert tab.enter(task, rec, capsys, dry=dry)[0] == DONE
    assert [COULD_NOT in n["text"] for n in tab.notices(task)] == [True]


def test_the_seats_own_finish_is_recorded_under_its_name_and_enters_the_offer(tab, capsys, monkeypatch) -> None:
    """The tasks daemon names no writer. FALSIFIER: finish without a name, and the connector's own record refuses the
    write, the offer is given up and the firm is emailed "Not entered"."""
    task, rec, dry = run_of(tab, capsys, "15,000", "18,500")
    tab.tab.pause_after = 2  # the first offer's row and summary
    assert tab.enter(task, rec, capsys, dry=dry)[0] == PARTWAY
    level(tab.tab.db, "OK")
    rows: list[dict[str, Any]] = []
    monkeypatch.setattr(write_record, "_send", lambda _socket, row: rows.append(row))
    monkeypatch.setenv(write_record.SOCKET_ENV, "/run/example.sock")
    monkeypatch.delenv(write_record.ACTOR_ENV)
    assert tab.fire(8)["accepted"] is False
    tab.work_kind._later_slot_came()
    assert {r["actor"] for r in rows} == {workspace_write.FINISHER}
    assert tab.tab.offers() == [15000.0, 18500.0] and len(emails(tab, task)) == 2
    assert not any("Not entered" in n["text"] for n in tab.notices(task))
