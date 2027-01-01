"""A pause between two offers of one negotiation entry, through the connector's own client and layout tools: the second
offer waits, nobody is emailed, and after resume it is entered once. Nothing of the connector's is stood in for but the
wire. Every value is invented."""

from __future__ import annotations

import json
import sqlite3
from pathlib import Path

import httpx
import pytest
from negotiation_ws_kit import both, carrier_email, event
from smokeball_connector import layout_tools, write_record as wr
from smokeball_connector.client import SmokeballClient
from smokeball_connector.layout_config import LayoutConfig
from test_negotiation_give_way import OFFER, Watch, emails

from tasks.negotiation import enter_apply, seat_view
from tasks.workspace_write import DONE, PARTWAY

DESIGN = "0a5b7c11-1111-4222-8333-444455556666"


def level(db: Path, name: str) -> None:
    db.unlink(missing_ok=True)
    con = sqlite3.connect(db)
    con.execute("CREATE TABLE sticky_stop_state (persona TEXT, level TEXT)")
    con.execute("INSERT INTO sticky_stop_state VALUES ('one', ?)", (name,))
    con.commit()
    con.close()


class Tab:
    """The matter's Negotiation Details as the vendor keeps it; the client pauses once ``pause_after`` writes are in."""

    def __init__(self, db: Path) -> None:
        self.db, self.values, self.writes, self.pause_after = db, {}, [], 0
        c = SmokeballClient.__new__(SmokeballClient)
        c.api_host, c._account_id, c._api_key = "https://api.test", None, "k"
        c._token, c._token_deadline = "t", float("inf")
        c._http = httpx.Client(transport=httpx.MockTransport(self._answer))
        self.client = c

    def _answer(self, request: httpx.Request) -> httpx.Response:
        if request.method == "PATCH":
            pairs = {p["key"]: p["value"] for p in json.loads(request.content)["values"]}
            self.values.update(pairs)
            self.writes.append(pairs)
            if len(self.writes) == self.pause_after:
                level(self.db, "HARD_STOP")
            return httpx.Response(200, json={})
        if request.url.path.endswith("/layouts"):
            item = {"id": "neg", "layoutDesignId": f"{DESIGN}_1", "parentId": "Plaintiff", "parentIndex": 0}
            return httpx.Response(200, json={"value": [item]})
        return httpx.Response(200, json={"values": [{"key": k, "value": v} for k, v in self.values.items()]})

    def offers(self) -> list[float]:
        return sorted(float(v) for k, v in self.values.items() if k.endswith("/OfferAmount"))


@pytest.fixture
def seat(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Watch:
    db = tmp_path / "sticky.db"  # the kit's kind of work reads the same file
    monkeypatch.setenv("SMD_STICKY_STOP_DB_PATH", str(db))
    monkeypatch.setenv(wr.ACTOR_ENV, "workrunner")
    for name in (wr.SOCKET_ENV, wr.TASKS_TASK_MARKER_ENV, wr.PROOF_RUN_ENV):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setattr(wr, "DEFAULT_SOCKET", str(tmp_path / "no.sock"))
    made = Watch(tmp_path, monkeypatch)
    made.tab = Tab(db)  # type: ignore[attr-defined]
    monkeypatch.setattr(layout_tools, "_client", lambda: made.tab.client)  # type: ignore[attr-defined]
    monkeypatch.setattr(layout_tools, "load_layout_config", lambda path=None: LayoutConfig(negotiation_design=DESIGN))
    monkeypatch.setattr(layout_tools, "SLEEP", lambda _s: None)
    monkeypatch.setattr(seat_view, "bind_layout", lambda _seat, _design: layout_tools)
    return made


def test_a_pause_between_two_offers_holds_the_second_and_enters_it_once_after_resume(seat, capsys) -> None:
    """FALSIFIER: let the layout tool answer the pause as a refused write, and the second offer is kept as not entered,
    the client is emailed so, and resume never enters it."""
    seat.sb.add_file("f2", "Offer 10-06", carrier_email(OFFER.replace("15,000", "18,500")), "2026-10-06T17:00:00Z")
    task = seat.taken(7)
    reads = both(
        event([("f1", 0)], OFFER, "offer", 15000, "2026-10-05"),
        event([("f2", 0)], OFFER.replace("15,000", "18,500"), "offer", 18500, "2026-10-05"),
    )
    rec = seat.record(task, seat.plan(task, capsys), reads)
    dry = seat.dry(task, rec, capsys)
    seat.tab.pause_after = 2  # the first offer's row, then the summary above it
    code, said = seat.enter(task, rec, capsys, dry=dry)
    assert (code, said["retry"]) == (PARTWAY, True)
    assert len(seat.tab.writes) == 2 and len(seat.tab.offers()) == 1
    assert seat.notices(task) == [] and seat.wakes() == [] and seat.row(task)["state"] == "running"
    kept = seat.work_kind._daemon_state(task)[enter_apply.WRITES]
    assert [e["status"] for g in kept.values() for e in g["entries"]] == ["written"]
    assert seat.enter(task, rec, capsys, dry=dry)[0] == PARTWAY and len(seat.tab.writes) == 2  # still paused
    level(seat.tab.db, "OK")
    assert seat.enter(task, rec, capsys, dry=dry)[0] == DONE
    assert seat.tab.offers() == [15000.0, 18500.0]
    assert len(emails(seat, task)) == 2
    assert not any(bad in n["text"] for n in seat.notices(task) for bad in ("Not entered", "could not be updated"))
    writes = len(seat.tab.writes)
    assert seat.enter(task, rec, capsys, dry=dry)[0] == DONE
    assert len(seat.tab.writes) == writes and len(emails(seat, task)) == 2
