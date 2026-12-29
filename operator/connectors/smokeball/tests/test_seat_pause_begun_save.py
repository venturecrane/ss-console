"""A pause that lands inside a save, and who a pause is asked of: cases the check at the save's first request was not
built from. The vendor's own retries of a request already begun, a folder made just before its file, a revision of a
file made while the pause came down, and the words a caller tells the two holds apart by.

Every value is invented."""

from __future__ import annotations

import json
import sqlite3
import subprocess
import sys
from collections.abc import Callable
from pathlib import Path

import httpx
import pytest

from smokeball_connector import client as client_module
from smokeball_connector import layout_tools
from smokeball_connector import write_record as wr
from smokeball_connector.client import SmokeballClient
from smokeball_connector.layout_config import LayoutConfig

M = "5b1f0c1e-7c55-4f0e-9d53-0c6f3c1f2a77"
DOCS = f"/matters/{M}/documents"


def put(db: Path, level: str) -> None:
    con = sqlite3.connect(db)
    con.execute("CREATE TABLE IF NOT EXISTS sticky_stop_state (customer TEXT, persona TEXT, level TEXT)")
    con.execute("INSERT INTO sticky_stop_state VALUES ('example-seat', 'one', ?)", (level,))
    con.commit()
    con.close()


@pytest.fixture
def db(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    path = tmp_path / "stop.db"
    monkeypatch.setenv("SMD_STICKY_STOP_DB_PATH", str(path))
    monkeypatch.setenv(wr.ACTOR_ENV, "someone@example")
    for name in (wr.SOCKET_ENV, wr.TASKS_TASK_MARKER_ENV, wr.PROOF_RUN_ENV):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setattr(wr, "DEFAULT_SOCKET", str(tmp_path / "no.sock"))
    monkeypatch.setattr(wr, "_proc_cmdline", lambda _pid: "python")
    return path


def firm(answer: Callable[[str], httpx.Response]) -> tuple[SmokeballClient, list[str]]:
    asked: list[str] = []

    def reply(request: httpx.Request) -> httpx.Response:
        asked.append(f"{request.method} {request.url.path}")
        return answer(asked[-1])

    c = SmokeballClient.__new__(SmokeballClient)
    c.api_host, c._account_id, c._api_key = "https://api.test", None, "k"
    c._token, c._token_deadline = "t", float("inf")
    c._http = httpx.Client(transport=httpx.MockTransport(reply))
    return c, asked


@pytest.mark.parametrize("busy", [429, 401])
def test_a_pause_while_the_vendor_makes_a_begun_write_wait_does_not_cut_it(
    busy: int, db: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The first try went out before the pause. FALSIFIER: ask on each try, and a write that has begun ends as "Nothing
    was sent"."""
    tries = 0

    def answer(_line: str) -> httpx.Response:
        nonlocal tries
        tries += 1
        if tries == 1:
            put(db, "HARD_STOP")
            return httpx.Response(busy)
        return httpx.Response(200, json={"id": "fo-9"})

    monkeypatch.setattr(client_module.time, "sleep", lambda _s: None)
    monkeypatch.setattr(SmokeballClient, "_bearer", lambda _self: "t")
    c, asked = firm(answer)
    assert c.create_folder(M, "Letters") == {"id": "fo-9"}
    assert asked == [f"POST {DOCS}/folders"] * 2


def test_a_pause_between_a_folder_and_its_file_keeps_the_file_back_whole(db: Path) -> None:
    """Two saves, not one: the folder stands, and the file has no record at all, so nothing is left empty but it."""

    def answer(_line: str) -> httpx.Response:
        put(db, "HARD_STOP")
        return httpx.Response(200, json={"id": "fo-9"})

    c, asked = firm(answer)
    folder = c.create_folder(M, "Letters")["id"]
    with pytest.raises(wr.SeatPaused):
        c.add_file(M, "a.docx", b"x", folder_id=folder)
    assert asked == [f"POST {DOCS}/folders"]


def test_the_same_save_goes_once_the_pause_is_lifted(db: Path) -> None:
    put(db, "HARD_STOP")
    c, asked = firm(lambda _line: httpx.Response(200, json={"id": "fo-9"}))
    with pytest.raises(wr.SeatPaused):
        c.create_folder(M, "Letters")
    db.unlink()
    put(db, "OK")
    c.create_folder(M, "Letters")
    assert asked == [f"POST {DOCS}/folders"]


def test_the_two_holds_are_told_apart_and_survive_a_cut_message(db: Path) -> None:
    """A caller sees only the process's output, cut at 300 characters."""
    long = f"/matters/{M}/" + "x" * 400
    put(db, "HARD_STOP")
    with pytest.raises(wr.SeatPaused) as paused:
        wr.refuse_paused_write("POST", long)
    db.write_bytes(b"no database at all" * 40)
    with pytest.raises(wr.SeatPaused) as unread:
        wr.refuse_paused_write("POST", long)
    said, lost = str(paused.value)[:300], str(unread.value)[:300]
    assert said.startswith(wr.SEAT_PAUSED_TOKEN) and "seat_paused" in said and "seat_stop_unread" not in said
    assert lost.startswith(wr.SEAT_PAUSED_TOKEN) and "seat_stop_unread" in lost
    assert said.endswith("Nothing was sent.") and lost.endswith("Nothing was sent.")


def test_the_operator_is_not_asked_even_where_a_writer_is_named(db: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    put(db, "HARD_STOP")
    monkeypatch.setattr(wr, "_proc_cmdline", lambda _pid: "hermes gateway run")
    wr.refuse_paused_write("POST", "/tasks")


def test_a_person_running_as_the_tasks_user_by_hand_is_asked(db: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Only the daemon's own child is let by, and only by the daemon's mark."""
    put(db, "HARD_STOP")
    monkeypatch.setattr(wr, "_user", lambda: wr.EXEMPT_USER)
    with pytest.raises(wr.SeatPaused):
        wr.refuse_paused_write("POST", "/tasks")


def test_the_client_loads_no_server_to_know_how_to_ask() -> None:
    """Every small read on a seat starts this client afresh; the SDK's package loads a whole MCP server with it."""
    code = "import sys, smokeball_connector.client; sys.exit('operator_connector_sdk' in sys.modules)"
    done = subprocess.run([sys.executable, "-c", code], check=False)  # noqa: S603 - this interpreter, a fixed line of our own
    assert done.returncode == 0


# -- what a tool makes of the refusal ----------------------------------------------------------------------------------

DESIGN = "0a5b7c11-1111-4222-8333-444455556666"
ROW = "Matter/Plaintiffs/SettlementNegotiations/SettlementNegotiationsDetails"
OURS = "Entered 10/9/31 from the offer letters and emails saved in this file. Latest: $1,000 (10/1/31)."


@pytest.fixture
def tab(db: Path, monkeypatch: pytest.MonkeyPatch) -> tuple[dict[str, object], list[str]]:
    """One matter's negotiation tab behind the real client: its values, and every request made."""
    values: dict[str, object] = {}

    def reply(request: httpx.Request) -> httpx.Response:
        if request.method == "PATCH":
            values.update({pair["key"]: pair["value"] for pair in json.loads(request.content)["values"]})
            return httpx.Response(200, json={})
        if request.url.path.endswith("/layouts"):
            item = {"id": "neg", "layoutDesignId": f"{DESIGN}_1", "parentId": "Plaintiff", "parentIndex": 0}
            return httpx.Response(200, json={"value": [item]})
        return httpx.Response(200, json={"id": "neg", "values": [{"key": k, "value": v} for k, v in values.items()]})

    c, asked = firm(lambda _line: httpx.Response(500))
    c._http = httpx.Client(
        transport=httpx.MockTransport(lambda r: (asked.append(f"{r.method} {r.url.path}"), reply(r))[1])
    )
    monkeypatch.setattr(layout_tools, "_client", lambda: c)
    monkeypatch.setattr(layout_tools, "load_layout_config", lambda path=None: LayoutConfig(negotiation_design=DESIGN))
    monkeypatch.setattr(layout_tools, "SLEEP", lambda _s: None)
    return values, asked


def test_an_offer_held_by_a_pause_is_never_answered_as_refused(db: Path, tab: tuple) -> None:
    """FALSIFIER: let the write's own broad except take it, and the caller is told the offer was refused for good."""
    values, asked = tab
    first = [{"row": 0, "offer_amount": "15000", "offer_date": "2031-10-05"}]
    second = [{"row": 1, "offer_amount": "18500", "offer_date": "2031-10-06"}]
    assert layout_tools.add_negotiation_rows(M, first)["status"] == "written"
    put(db, "HARD_STOP")
    held = dict(values)
    with pytest.raises(wr.SeatPaused):
        layout_tools.add_negotiation_rows(M, second)
    assert values == held and sum(a.startswith("PATCH") for a in asked) == 1
    db.unlink()
    assert layout_tools.add_negotiation_rows(M, second)["status"] == "written"
    assert sum(a.startswith("PATCH") for a in asked) == 2


def test_a_summary_held_by_a_pause_is_never_answered_as_refused(db: Path, tab: tuple) -> None:
    values, asked = tab
    values[f"{ROW}/Details"] = OURS
    put(db, "HARD_STOP")
    with pytest.raises(wr.SeatPaused):
        layout_tools.refresh_operator_details(M, OURS.replace("$1,000", "$2,000"), OURS)
    assert values[f"{ROW}/Details"] == OURS and not any(a.startswith("PATCH") for a in asked)
