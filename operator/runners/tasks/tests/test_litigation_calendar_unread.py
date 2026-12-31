"""A whole litigation run whose calendar could not be read, or not all of it:
the list still goes out and every file says so. Invented names."""

from __future__ import annotations

import datetime as dt
import json
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from openpyxl import load_workbook

from tasks.litigation import calread, courtdates, printout, rehearse, upcomingpage
from tasks.litigation.run import LitigationRun
from tasks.litigation.tools import dump
from litigation_testkit import M1, LitSeat, ScriptedLit, make_inputs, make_task, matter_docs

TODAY = dt.date(2026, 10, 7)


class Bad(ScriptedLit):
    """Refuses every calendar entry it is sent, or cannot be reached for one."""

    def __init__(self, how: str) -> None:
        super().__init__()
        self.how = how

    def _create(self, **params: Any) -> Any:
        if "law firm's case calendar" not in json.dumps(params.get("system")):
            return super()._create(**params)
        self.calls.append(params)
        if self.how == "down":
            raise ValueError("invalid_request")
        usage = SimpleNamespace(
            input_tokens=1, output_tokens=1, cache_read_input_tokens=0, cache_creation_input_tokens=0
        )
        return SimpleNamespace(content=[], stop_reason="refusal", usage=usage)


def _asked(client: ScriptedLit) -> int:
    return sum("law firm's case calendar" in json.dumps(p.get("system")) for p in client.calls)


def _entry(words: str) -> dict[str, Any]:
    return {"subject": words, "startTime": "2027-03-01T09:00:00", "allDay": False, "isDeleted": False}


def _run(tmp_path: Path, pricing: Path, client: Any, words: list[str], task: str, cls: Any = LitigationRun, **kw: Any):
    seat = LitSeat({M1: matter_docs()})
    seat.events = {M1: [_entry(w) for w in words]}
    r = cls(
        make_task(tmp_path / task),
        inputs_dir=str(make_inputs(tmp_path / "inputs")),
        pricing=str(pricing),
        state_dir=tmp_path / "state",
        seat_factory=lambda: seat,
        client=client,
        log=lambda _m: None,
        today=lambda: TODAY,
        **kw,
    )
    r.doorway.sleep = lambda _s: None
    return r


def _said(r: Any) -> list[str]:
    """The text of the PDF and of each workbook."""
    out = [" ".join(" ".join(printout.text_of(r._printout_out())).split())]
    for path in (r._out(), r._per_case_out()):
        wb = load_workbook(path)
        out.append(" ".join(str(c) for ws in wb for row in ws.iter_rows(values_only=True) for c in row if c))
    return out


def test_a_refused_calendar_is_said_in_every_file(tmp_path: Path, pricing_path: Path):
    r = _run(tmp_path, pricing_path, Bad("refuse"), ["Trial"], "a", readback_pause=0.0)
    v = r.run()
    assert v.verdict == "delivered", v.reason
    assert all(courtdates.CAL_UNREAD in text for text in _said(r))


def test_a_spend_limit_met_before_any_entry_was_read_does_not_stop_a_list(tmp_path: Path, pricing_path: Path):
    first = _run(tmp_path, pricing_path, ScriptedLit(), ["Trial"], "a", readback_pause=0.0)
    assert first.run().verdict == "delivered"
    (tmp_path / "state" / calread.NAME).unlink()  # as after new instructions: nothing kept counts
    r = _run(tmp_path, pricing_path, ScriptedLit(), ["Trial"], "b", readback_pause=0.0)
    object.__setattr__(r.limits, "cap_usd", 0.0)
    v = r.run()
    assert v.verdict == "delivered", v.reason
    assert all(courtdates.CAL_UNREAD in text for text in _said(r))


@pytest.mark.parametrize("why", ["down", "cap"])
def test_a_new_entry_that_cannot_be_read_does_not_stop_a_list(tmp_path: Path, pricing_path: Path, why: str):
    first = _run(tmp_path, pricing_path, ScriptedLit(), ["Trial"], "a", readback_pause=0.0)
    assert first.run().verdict == "delivered"
    client = Bad("down") if why == "down" else ScriptedLit()
    r = _run(tmp_path, pricing_path, client, ["Trial", "lunch"], "b", readback_pause=0.0)
    if why == "cap":
        object.__setattr__(r.limits, "cap_usd", 0.0)
    v = r.run()
    assert v.verdict == "delivered", v.reason
    pdf, *books = _said(r)
    assert "2027-03-01" in pdf and all(courtdates.CAL_PARTLY in text for text in (pdf, *books))


def test_a_rehearsal_that_reads_nothing_new_sends_no_calendar_entry(tmp_path: Path, pricing_path: Path):
    first = _run(tmp_path, pricing_path, ScriptedLit(), ["Trial"], "a", readback_pause=0.0)
    assert first.run().verdict == "delivered"
    kept = tmp_path / "state" / calread.NAME
    kept.unlink()
    for kw in ({"read_limit": 0}, {"offline": True}):  # the second replays the first one's book
        client = Bad("down")
        r = _run(
            tmp_path, pricing_path, client, ["Trial"], "b", rehearse.RehearsalRun, report_path=tmp_path / "r", **kw
        )
        if r.offline:
            done = r._state()
            dump(r.data / "state.json", {k: v for k, v in done.items() if k != "book"})
        v = r.run()
        assert v.verdict == "held", v.reason
        assert _asked(client) == 0 and not kept.exists() and courtdates.CAL_UNREAD in _said(r)[0]


@pytest.mark.parametrize("read", [
    ({"calendar_read": False, "calendar_partly_read": False}, upcomingpage.DEPO_UNREAD, "Calendar not read"),
    ({"calendar_read": False, "calendar_partly_read": True}, courtdates.CAL_PARTLY, "Calendar partly read"),
])  # fmt: skip
def test_the_depositions_section_never_says_not_in_file_for_an_unread_calendar(read: tuple[dict, str, str]):
    how, line, cell = read
    none = {"date": None, "tag": None, "source": None}
    row = {"deponent": "J. Li", "role": "witness", "date_set": none, "date_taken": none, "transcript_in": none}

    def html(rows: list[dict]) -> str:
        return upcomingpage.depositions_html({"depositions": {**how, "rows": rows}}, str, lambda _h, r: str(r))

    assert line in html([]) and "Not in file" not in html([])
    assert line in html([row]) and str([["J. Li", cell, cell, "Not in file"]]) in html([row])
